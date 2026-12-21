import asyncio
import hashlib
import json
import re
import time
from collections import OrderedDict
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncEngine

from . import conversations
from .config import Settings
from .context import assemble, counter
from .contracts import Answer, Context, GraphQuery, Piece, Recall, Run, Search
from .db import revision, snapshot
from .graph import graph
from .memory import recall
from .registry import route
from .retrieval import search
from .vectors import Encoder, dot, words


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


def extractive(q: Run, ctx: Context, fusion: bool) -> str:
    """Select whole, cited sentences. In fusion mode prefer new terms and sources."""
    count = counter(q.tokenizer)
    wanted = set(words(q.query))
    # Identical graph statements should yield to a versioned document citation.
    unique: dict[str, tuple[float, str, str, set[str]]] = {}
    for item in ctx.selected:
        if item.reason == "truncated" or item.category in ("history", "system", "user"):
            continue
        for fragment in re.split(r"(?<=[.!?])\s+|\n+", item.text):
            sentence = fragment.strip()
            terms = set(words(sentence))
            overlap = wanted & terms
            if not overlap:
                continue
            label = item.source or item.category
            line = f"{sentence} [{label}]"
            if count(line) > q.reserve:
                continue
            key = " ".join(sentence.casefold().rstrip(".?!").split())
            score = len(overlap) / len(wanted) + 0.08 * item.score
            if item.category == "evidence":
                score += 0.12
            if key not in unique or score > unique[key][0]:
                unique[key] = score, line, re.sub(r"@\d+#\d+$", "", label), terms

    # Bound pairwise work on large contexts and tokenize only complete output lines.
    pool = sorted(unique.values(), key=lambda row: -row[0])[:100]
    lines: list[str] = []
    sources: set[str] = set()
    selected: list[set[str]] = []
    covered: set[str] = set()
    while pool and len(lines) < (3 if fusion else 1):

        def value(row: tuple[float, str, str, set[str]]) -> float:
            score, _, origin, terms = row
            similarity = max((len(terms & s) / len(terms | s) for s in selected), default=0.0)
            novelty = len((terms & wanted) - covered) / len(wanted)
            return score + 0.45 * novelty - 0.5 * similarity - 0.20 * (origin in sources)

        best = max(pool, key=value)
        if value(best) <= 0:
            break
        pool.remove(best)
        _, line, origin, terms = best
        if count("\n".join([*lines, line])) <= q.reserve:
            sources.add(origin)
            selected.append(terms)
            covered.update(terms)
            lines.append(line)
    if lines:
        return "\n".join(lines)
    return next((s for s in ("Insufficient evidence.", "N/A", "?") if count(s) <= q.reserve), "")


async def run(engine: AsyncEngine, ns: str, q: Run, enc: Encoder, cache: Cache) -> Answer:
    then = time.perf_counter()
    cfg = enc.cfg
    async with snapshot(engine) as c:
        rev = await revision(c, ns)
        chat = await conversations.read(c, ns, q)
        expiry = chat.expires
        query = chat.query(q.query)
        results = await search(
            c, ns, Search(query=query, mode="adaptive", filters=q.filters, k=q.k), enc
        )
        references = {"source:" + h.source for h in results.hits}
        items = [*q.items, *chat.pieces()]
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
                c, ns, GraphQuery(mode="traverse", query=query, filters=q.filters, limit=24)
            )
            for edge in g.edges[:10]:
                references.add("source:" + edge.source)
                items.append(
                    Piece(
                        category="graph",
                        source=edge.source,
                        text=f"{edge.start} {edge.relation} {edge.end}",
                    )
                )
        if q.memory:
            for m in await recall(c, ns, Recall(query=query, k=8), enc):
                references.add("fact:" + m.id)
                if m.expires is not None:
                    expiry = min(expiry, m.expires) if expiry is not None else m.expires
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
        fusion = q.route == "fusion" or (q.route == "auto" and await route(c, q.query))
    ctx = await asyncio.to_thread(assemble, q.model_copy(update={"items": items}))
    strategy: Literal["fusion", "extractive"] = "fusion" if fusion else "extractive"
    model = "sentence-selection-v2"
    # Never reuse answers after context, policy, namespace or model changes.
    basis = [
        ns,
        rev,
        q.conversation_id,
        chat.version,
        query if chat.turns else None,
        strategy,
        model,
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
        answer = await asyncio.to_thread(
            extractive, q.model_copy(update={"query": query}), ctx, fusion
        )
        await cache.put(key, scope, vec, answer)
    conversation_id = q.conversation_id
    if (conversation_id or q.remember) and answer not in {"Insufficient evidence.", "N/A", "?", ""}:
        conversation_id = await conversations.append(
            engine, ns, rev, cfg, q, chat, answer, expiry, references
        )
    return Answer(
        conversation_id=conversation_id,
        answer=answer,
        strategy=strategy,
        model=model,
        cached=cached,
        context=ctx,
        retrieval=results,
        latency_ms=(time.perf_counter() - then) * 1000,
    )
