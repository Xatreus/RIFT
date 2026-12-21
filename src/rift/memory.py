import asyncio
import hashlib
import time
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from .contracts import Consolidate, Fact, Fault, Memory, Recall
from .conversations import invalidate
from .db import bump, lock_space, snapshot, uid
from .schema_v1 import mem
from .vectors import Encoder, dot


def live(ns: str, now: float) -> list[Any]:
    return [mem.c.ns == ns, or_(mem.c.expires.is_(None), mem.c.expires > now)]


def view(r: Any) -> Memory:
    return Memory(
        **r.data,
        id=r.id,
        version=r.version,
        created=r.created,
        updated=r.updated,
        expires=r.expires,
    )


async def read(c: AsyncConnection, ns: str, key: str) -> Memory:
    row = (await c.execute(select(mem).where(*live(ns, time.time()), mem.c.id == key))).first()
    if not row:
        raise Fault(404, "Memory not found")
    return view(row)


async def save(
    engine: AsyncEngine,
    ns: str,
    f: Fact,
    enc: Encoder,
    key: str | None = None,
    expected: int | None = None,
) -> Memory:
    vector = (await asyncio.to_thread(enc.batch, [f.text]))[0]
    cfg = enc.cfg
    digest = hashlib.sha256(" ".join(f.text.casefold().split()).encode()).hexdigest()
    async with engine.begin() as c:
        await lock_space(c, ns)
        now = time.time()
        await c.execute(delete(mem).where(mem.c.ns == ns, mem.c.expires <= now))
        rows = (await c.execute(select(mem).where(mem.c.ns == ns))).all()
        previous = next((r for r in rows if r.id == key), None)
        if key:
            if not previous:
                raise Fault(404, "Memory not found")
            if previous.version != expected:
                raise Fault(409, "Memory has changed")
        others = [r for r in rows if r.id != key]
        for row in others:
            if row.tier != f.tier:
                continue
            if row.key == f.key or row.digest == digest:
                if not key and row.data == f.model_dump() and row.embedding == cfg.version:
                    return view(row)
                raise Fault(409, "Duplicate content or conflicting fact. Use versioned update")
        if len(others) >= cfg.memory_quota:
            raise Fault(409, "Memory quota reached")
        if f.tier == "working":
            used = sum(len(r.data["text"].encode()) for r in others if r.tier == "working")
            if used + len(f.text.encode()) > cfg.working_budget:
                raise Fault(409, "Working token budget reached")
        ttl = f.ttl or (cfg.working_ttl if f.tier == "working" else None)
        identifier = key or uid()
        values = dict(
            ns=ns,
            tier=f.tier,
            key=f.key,
            data=f.model_dump(),
            digest=digest,
            updated=now,
            expires=now + ttl if ttl else None,
            vec=vector,
            embedding=cfg.version,
        )
        if previous:
            await c.execute(
                update(mem)
                .where(mem.c.id == identifier, mem.c.ns == ns)
                .values(**values, version=previous.version + 1)
            )
        else:
            await c.execute(mem.insert().values(**values, id=identifier, created=now, version=1))
        await bump(c, ns)
        return await read(c, ns, identifier)


async def forget(engine: AsyncEngine, ns: str, key: str, version: int) -> None:
    async with engine.begin() as c:
        await lock_space(c, ns)
        current = await read(c, ns, key)
        if current.version != version:
            raise Fault(409, "Memory has changed")
        await c.execute(delete(mem).where(mem.c.id == key, mem.c.ns == ns))
        # Saved answers can quote removed content. Purge derivative history.
        await invalidate(c, ns, "fact:" + key)
        await bump(c, ns)


async def recall(c: AsyncConnection, ns: str, q: Recall, enc: Encoder) -> list[Memory]:
    now = time.time()
    stmt = select(mem).where(*live(ns, now), mem.c.updated >= q.after)
    if q.before is not None:
        stmt = stmt.where(mem.c.updated <= q.before)
    if q.tier:
        stmt = stmt.where(mem.c.tier == q.tier)
    query = (await asyncio.to_thread(enc.batch, [q.query]))[0] if q.query else None
    out: list[Memory] = []
    for r in await c.execute(stmt):
        fact = view(r)
        if query and r.embedding != enc.cfg.version:
            raise Fault(409, "Update memory embeddings before recall")
        sim = max(0.0, dot(query, r.vec)) if query else 0.0
        decay = 2 ** (-max(0.0, now - fact.updated) / (86400 * enc.cfg.half_life_days))
        fact.score = 0.6 * sim + 0.25 * fact.importance + 0.15 * decay
        out.append(fact)
    return sorted(out, key=lambda x: (-x.score, -x.updated))[: q.k]


async def consolidate(engine: AsyncEngine, ns: str, q: Consolidate, enc: Encoder) -> Memory:
    async with snapshot(engine) as c:
        events = sorted(
            [await read(c, ns, i) for i in dict.fromkeys(q.ids)], key=lambda m: m.updated
        )
    notes = list(dict.fromkeys(m.text.split(". ")[0][:300] for m in events))
    if q.outcome:
        notes.append("Outcome — " + q.outcome)
    return await save(
        engine,
        ns,
        Fact(
            key=q.key,
            text="\n".join(notes),
            tier="episodic",
            importance=max(m.importance for m in events),
            attributes={
                "events": str(len(events)),
                "start": str(events[0].updated),
                "end": str(events[-1].updated),
            },
        ),
        enc,
    )
