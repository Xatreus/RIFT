import asyncio
import math
import re
import time
from collections import Counter, defaultdict

import numpy as np
from sqlalchemy import Float, func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from .contracts import Fault, GraphQuery, Hit, Results, Search
from .graph import active, graph
from .schema_v1 import chunks, docs, postings
from .vectors import Encoder, words


def ranks(scores: dict[str, float], limit: int) -> dict[str, int]:
    return {key: i for i, key in enumerate(sorted(scores, key=lambda k: -scores[k])[:limit], 1)}


def fuse(
    sparse: dict[str, float], dense: dict[str, float], q: Search, limit: int
) -> dict[str, float]:
    if q.mode == "bm25":
        return sparse
    if q.mode == "dense":
        return dense
    sr, dr = ranks(sparse, limit), ranks(dense, limit)
    peak = max(sparse.values(), default=1)

    def score(key: str) -> float:
        w = q.dense_weight
        if q.fusion == "weighted":
            return (1 - w) * sparse.get(key, 0) / peak + w * dense.get(key, 0)
        return ((1 - w) * 61 / (60 + sr[key]) if key in sr else 0) + (
            w * 61 / (60 + dr[key]) if key in dr else 0
        )

    return {k: score(k) for k in dict.fromkeys([*sr, *dr]) if score(k) > 0}


async def candidates(c: AsyncConnection, ns: str, q: Search, query: str, enc: Encoder) -> list[Hit]:
    cfg = enc.cfg
    tokens = set(words(query))
    limit = min(
        500, max(q.k * 3, q.rerank_k if q.mode in ("adaptive", "rerank") else 10, len(tokens) * 5)
    )
    corpus = chunks.join(docs, chunks.c.doc == docs.c.id)
    cond = active(ns, q.filters)
    sparse: dict[str, float] = {}
    contributions: dict[str, dict[str, float]] = defaultdict(dict)
    dense: dict[str, float] = {}
    if q.mode != "dense" and tokens:
        total, avg = (
            await c.execute(
                select(func.count(), func.avg(chunks.c.length)).select_from(corpus).where(*cond)
            )
        ).one()
        matches = (
            await c.execute(
                select(postings, chunks.c.length)
                .select_from(corpus.join(postings, postings.c.chunk == chunks.c.id))
                .where(*cond, postings.c.term.in_(tokens))
                .order_by(docs.c.source, chunks.c.position, postings.c.term)
            )
        ).all()
        df = Counter(r.term for r in matches)
        for row in matches:
            idf = math.log1p((total - df[row.term] + 0.5) / (df[row.term] + 0.5))
            norm = 1 - cfg.b + cfg.b * row.length / float(avg)
            contributions[row.chunk][row.term] = (
                idf * row.tf * (cfg.k1 + 1) / (row.tf + cfg.k1 * norm)
            )
        sparse = {k: sum(v.values()) for k, v in contributions.items()}
    if q.mode != "bm25":
        if await c.scalar(select(docs.c.id).where(*cond, docs.c.embedding != cfg.version).limit(1)):
            raise Fault(409, "Embedding version changed. Reingest active sources")
        vec = (await asyncio.to_thread(enc.batch, [query]))[0]
        if c.dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector

            distance = chunks.c.vec.op("<=>", return_type=Float)(
                literal(vec, type_=Vector(cfg.dimensions))
            )
            await c.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            stmt = (
                select(chunks.c.id, distance)
                .select_from(corpus)
                .where(*cond)
                .order_by(distance)
                .limit(limit)
            )
            dense = {key: 1 - float(d) for key, d in await c.execute(stmt) if d < 0.93}
        else:
            rows = (
                await c.execute(
                    select(chunks.c.id, chunks.c.vec)
                    .select_from(corpus)
                    .where(*cond)
                    .order_by(docs.c.source, chunks.c.position)
                )
            ).all()
            if rows:
                similarities = np.asarray([r.vec for r in rows], dtype=np.float32) @ np.asarray(
                    vec, dtype=np.float32
                )
                dense = {
                    r.id: float(v) for r, v in zip(rows, similarities, strict=True) if v > 0.07
                }
    scores = fuse(sparse, dense, q, limit)
    paths: dict[str, list[str]] = {}
    if q.mode == "graph":
        g = await graph(c, ns, GraphQuery(mode="traverse", query=query, filters=q.filters))
        by_id = {n.id: n.path for n in g.nodes}
        for edge in g.edges:
            if edge.chunk not in paths:
                path = max((by_id[edge.start], by_id[edge.end]), key=len)
                paths[edge.chunk] = path
                scores[edge.chunk] = scores.get(edge.chunk, 0) + 0.6 / len(path)
    ids = list(ranks(scores, limit))
    stmt = (
        select(
            chunks.c.id,
            chunks.c.parent,
            chunks.c.position,
            chunks.c.body,
            docs.c.tags,
            docs.c.source,
            docs.c.version,
        )
        .select_from(corpus)
        .where(*cond, chunks.c.id.in_(ids))
    )
    data = {r.id: r for r in await c.execute(stmt)}
    return [
        Hit(
            id=k,
            source=data[k].source,
            version=data[k].version,
            parent=data[k].parent,
            position=data[k].position,
            text=data[k].body,
            metadata=data[k].tags,
            score=scores[k],
            bm25=sparse.get(k, 0),
            terms=contributions[k],
            cosine=dense.get(k, 0),
            path=paths.get(k, []),
        )
        for k in ids
    ]


def certainty(query: str, hits: list[Hit]) -> float:
    if not hits:
        return 0
    req = set(words(query))
    first = hits[0]
    fraction = len(req & set(words(first.text))) / max(1, len(req))
    return min(1.0, 0.6 * fraction + 0.4 * max(0, first.cosine))


def proximity(query: str, body: str) -> float:
    needs = set(words(query))
    loc = [i for i, t in enumerate(words(body)) if t in needs]
    coverage = len(needs & set(words(body))) / max(1, len(needs))
    return coverage * (0.7 + 0.3 * len(loc) / (loc[-1] - loc[0] + 1)) if loc else 0.0


async def search(c: AsyncConnection, ns: str, q: Search, enc: Encoder) -> Results:
    start = time.perf_counter()

    def elapsed() -> float:
        return 1000 * (time.perf_counter() - start)

    queries = [q.query]
    hits = await candidates(c, ns, q, q.query, enc)
    if q.mode == "adaptive":
        clauses = [
            s.strip()
            for s in re.split(r"\s+(?:and|versus|vs|then)\s+|[;?]", q.query, flags=re.I)
            if s.strip()
        ]
        alternatives = [s for s in clauses if len(clauses) > 1]
        simplified = " ".join(words(q.query))
        if certainty(q.query, hits) < q.threshold:
            extra = Counter(
                x for h in hits[:2] for x in words(h.text) if x not in simplified.split()
            )
            alternatives.extend(
                [simplified, " ".join([simplified, *[x for x, _ in extra.most_common(3)]])]
            )
        combined = {h.id: h for h in hits}
        for query in dict.fromkeys(alternatives):
            if len(queries) > q.retries or elapsed() >= q.latency_ms:
                break
            if not query or query in queries:
                continue
            queries.append(query)
            for h in await candidates(c, ns, q, query, enc):
                if h.id in combined:
                    combined[h.id].score += 0.15 * h.score
                else:
                    h.score *= 0.85
                    combined[h.id] = h
        hits = sorted(combined.values(), key=lambda h: -h.score)
    unique: dict[str, Hit] = {}
    for h in hits:
        unique.setdefault(" ".join(h.text.casefold().split()), h)
    hits = list(unique.values())
    reranker = None
    if hits and q.mode in ("rerank", "adaptive") and elapsed() < q.latency_ms:
        subset = hits[: q.rerank_k]
        if enc.cfg.cross_encoder:
            reranker = enc.cfg.cross_encoder
            raw = await asyncio.to_thread(enc.rerank, q.query, [h.text for h in subset])
            low, high = min(raw), max(raw)
            values = [(x - low) / (high - low) if high > low else 0.5 for x in raw]
        else:
            reranker = "token-proximity"
            values = [proximity(q.query, h.text) for h in subset]
        for h, value in zip(subset, values, strict=True):
            h.rerank = value
            h.score = 0.35 * h.score + 0.65 * value
        hits = sorted(subset, key=lambda h: -h.score) + hits[q.rerank_k :]
    conf = certainty(q.query, hits)
    return Results(
        hits=hits[: q.k],
        queries=queries,
        confidence=conf,
        insufficient=not hits or conf < q.threshold,
        reranker=reranker,
        embedding=enc.cfg.version,
        latency_ms=elapsed(),
    )
