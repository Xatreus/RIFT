import asyncio
import hashlib
import json
import re
import time
from collections import OrderedDict
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from .config import Settings
from .context import assemble, counter
from .contracts import Answer, Context, Fault, GraphQuery, Piece, Recall, Run, Search
from .db import revision, snapshot
from .graph import graph
from .memory import recall
from .registry import route
from .retrieval import proximity, search
from .vectors import Encoder, dot


class Cache:
    """Small bounded LRU. Redis shares exact entries across replicas."""

    def __init__(self, cfg: Settings, redis: Any = None):
        self.cfg = cfg
        self.redis = redis
        self.items: OrderedDict[str, tuple[float, str, list[float], str]] = OrderedDict()

    async def get(self, key: str, scope: str, vec: list[float]) -> str | None:
        if not self.cfg.cache_seconds:
            return None
        if self.redis:
            found = await self.redis.get("rift:" + key)
            if found is not None:
                return str(found)
        for k, (expires, s, v, a) in reversed(self.items.copy().items()):
            if expires < time.time():
                del self.items[k]
            elif k == key or (
                self.cfg.cache_threshold < 1
                and s == scope
                and dot(vec, v) >= self.cfg.cache_threshold
            ):
                self.items.move_to_end(k)
                return a
        return None

    async def put(self, key: str, scope: str, vec: list[float], answer: str) -> None:
        ttl = self.cfg.cache_seconds
        if not ttl:
            return
        if self.redis:
            await self.redis.setex("rift:" + key, ttl, answer)
        self.items[key] = (time.time() + ttl, scope, vec, answer)
        if len(self.items) > 256:
            self.items.popitem(last=False)


def extractive(q: Run, ctx: Context, insufficient: bool) -> str:
    snippets = []
    for item in ctx.selected:
        if item.category not in ("evidence", "graph", "semantic", "episodic", "working", "tool"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", item.text):
            strength = proximity(q.query, sentence)
            if strength or (item.category == "evidence" and not insufficient):
                snippets.append(
                    (strength + item.score * 0.1, f"{sentence} [{item.source or item.category}]")
                )
    distinct: dict[str, str] = {}
    for _, snippet in sorted(snippets, key=lambda t: -t[0]):
        normalized = " ".join(snippet.rsplit(" [", 1)[0].casefold().rstrip(".?!").split())
        distinct.setdefault(normalized, snippet)
    ordered = distinct.values()
    content = "\n".join(list(ordered)[:3]) or "Insufficient evidence."
    count = counter(q.tokenizer)
    while count(content) > q.reserve:
        content = content[: max(0, int(len(content) * q.reserve / count(content)))]
    return content


async def generate(client: httpx.AsyncClient, cfg: Settings, q: Run, ctx: Context) -> str:
    base = cfg.provider_url.rstrip("/")
    headers = (
        {"Authorization": "Bearer " + cfg.provider_key.get_secret_value()}
        if cfg.provider_key
        else {}
    )
    body: dict[str, Any] = {"model": cfg.model, "prompt": ctx.prompt, "stream": False}
    if cfg.provider == "ollama":
        url = base + "/api/generate"
        body.update(
            raw=True, options={"num_predict": q.reserve, "num_ctx": q.window, "temperature": 0}
        )
    else:
        url = base + "/completions"
        body.update(max_tokens=q.reserve, temperature=0)
    try:
        async with asyncio.timeout(cfg.request_timeout):
            resp = await client.post(url, json=body, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        answer = data["response"] if cfg.provider == "ollama" else data["choices"][0]["text"]
        if not isinstance(answer, str):
            raise TypeError
        return answer
    except (TimeoutError, httpx.HTTPError, KeyError, ValueError, IndexError, TypeError) as exc:
        raise Fault(
            502, "Inference provider unavailable or returned an invalid completion"
        ) from exc


async def run(
    engine: AsyncEngine, ns: str, q: Run, enc: Encoder, client: httpx.AsyncClient, cache: Cache
) -> Answer:
    then = time.perf_counter()
    cfg = enc.cfg
    async with snapshot(engine) as c:
        rev = await revision(c, ns)
        results = await search(
            c, ns, Search(query=q.query, mode="adaptive", filters=q.filters, k=q.k), enc
        )
        items = q.items.copy()
        for h in results.hits:
            items.append(
                Piece(
                    category="evidence",
                    source=f"{h.source}@{h.version}#{h.position}",
                    text=h.text[:32000],
                    relevance=min(1.0, h.score),
                )
            )
        if q.graph:
            g = await graph(
                c, ns, GraphQuery(mode="traverse", query=q.query, filters=q.filters, limit=24)
            )
            for edge in g.edges[:10]:
                items.append(
                    Piece(
                        category="graph",
                        source=edge.source,
                        text=f"{edge.start} {edge.relation} {edge.end}",
                    )
                )
        if q.memory:
            for m in await recall(c, ns, Recall(query=q.query, k=8), enc):
                items.append(
                    Piece(
                        category=m.tier,
                        source=m.key,
                        text=m.text,
                        importance=m.importance,
                        relevance=m.score,
                        age_hours=max(0, (time.time() - m.updated) / 3600),
                    )
                )
        provider = cfg.provider
        if q.route == "model" and provider == "extractive":
            raise Fault(409, "No generative model configured")
        if q.route == "extractive" or (q.route == "auto" and not await route(c, q.query)):
            provider = "extractive"
    ctx = await asyncio.to_thread(assemble, q.model_copy(update={"items": items}))
    model = cfg.model if provider != "extractive" else "sentence-selection-v1"
    # Never reuse answers after context, policy, namespace or model changes.
    basis = [
        ns,
        rev,
        provider,
        model,
        cfg.provider_url,
        cfg.version,
        q.tokenizer,
        q.reserve,
        q.window,
        results.insufficient,
        [(p.category, p.source, p.text) for p in ctx.selected if p.category != "user"],
    ]
    scope = hashlib.sha256(json.dumps(basis).encode()).hexdigest()
    key = hashlib.sha256((scope + q.query).encode()).hexdigest()
    vec = (await asyncio.to_thread(enc.batch, [q.query]))[0] if cfg.cache_threshold < 1 else []
    answer = await cache.get(key, scope, vec)
    cached = answer is not None
    if answer is None:
        if provider == "extractive":
            answer = await asyncio.to_thread(extractive, q, ctx, results.insufficient)
        else:
            answer = await generate(client, cfg, q, ctx)
        await cache.put(key, scope, vec, answer)
    return Answer(
        answer=answer,
        provider=provider,
        model=model,
        cached=cached,
        context=ctx,
        retrieval=results,
        latency_ms=(time.perf_counter() - then) * 1000,
    )
