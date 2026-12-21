import asyncio
import base64
import csv
import hashlib
import io
import json
import re
from collections import Counter
from typing import Any

from bs4 import BeautifulSoup
from pypdf import PdfReader
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from .contracts import Document, Fault, Indexed
from .conversations import invalidate
from .db import bump, lock_space, uid
from .graph import extract
from .schema_v1 import chunks, docs, edges, jobs, postings
from .vectors import Encoder, dot, words


def decode(d: Document) -> tuple[str, dict[str, str]]:
    value = d.content
    tags: dict[str, str] = {"format": d.format}
    try:
        if d.format == "pdf":
            pdf = PdfReader(io.BytesIO(base64.b64decode(value, validate=True)))
            if len(pdf.pages) > 500:
                raise Fault(413, "PDF exceeds 500 pages")
            tags["pages"] = str(len(pdf.pages))
            if pdf.metadata and pdf.metadata.title:
                tags["title"] = str(pdf.metadata.title)[:512]
            value = "\n\n".join(p.extract_text() or "" for p in pdf.pages)
        elif d.format == "html":
            tree = BeautifulSoup(value, "html.parser")
            for t in tree(["script", "style", "noscript"]):
                t.decompose()
            if tree.title:
                tags["title"] = tree.title.get_text(strip=True)[:512]
            value = tree.get_text("\n", strip=True)
        elif d.format == "csv":
            rows = csv.DictReader(io.StringIO(value), strict=True)
            tags["columns"] = ", ".join(rows.fieldnames or [])[:512]
            value = "\n".join(" | ".join(f"{k} = {v}" for k, v in row.items()) for row in rows)
        elif d.format == "json":
            value = json.dumps(json.loads(value), ensure_ascii=False, indent=2, allow_nan=False)
        elif d.format == "md":
            title = re.search(r"^#\s+(.+)", value, re.M)
            if title:
                tags["title"] = title[1][:512]
            value = re.sub(r"(?m)^#{1,6}\s+|[*\x60]", "", value)
    except Fault:
        raise
    except Exception as e:
        raise Fault(422, f"Invalid {d.format} content") from e
    value = value.replace("\x00", "").strip()
    if not value:
        raise Fault(422, "No readable text")
    if len(value) > 4_000_000:
        raise Fault(413, "Decoded text exceeds limit")
    return value, {**d.metadata, **tags}


def split(text: str, d: Document, encoder: Encoder) -> list[tuple[str, str]]:
    parts = re.findall(r"\S{1,512}\s*", text)
    if len(parts) > 150_000:
        raise Fault(413, "Split the document before ingesting")
    out: list[tuple[str, str]] = []
    bounds: set[int] = set()
    if d.strategy == "semantic":
        sentences = [i for i, v in enumerate(parts, 1) if re.search(r"[.!?]\s*$|\n", v)]
        if len(sentences) > 6000:
            raise Fault(413, "Too many sentences")
        if len(sentences) > 1:
            reps = encoder.batch(
                ["".join(parts[a:b]) for a, b in zip([0, *sentences], sentences, strict=False)]
            )
            bounds = {
                sentences[i] for i in range(len(reps) - 1) if dot(reps[i], reps[i + 1]) < 0.28
            }

    def boundary(lo: int, hi: int, level: int = 4) -> int:
        """Prefer semantic changes, then paragraphs, sentences and hard word limits."""
        if level == 1:
            return hi
        for i in range(hi, lo - 1, -1):
            if level == 4 and i in bounds:
                return i
            if level == 3 and "\n\n" in parts[i - 1]:
                return i
            if level == 2 and re.search(r"[.!?]\s*$|\n", parts[i - 1]):
                return i
        return boundary(lo, hi, level - 1)

    for start in range(0, len(parts), d.chunk_size * 4):
        parent = uid()
        end = min(len(parts), start + 4 * d.chunk_size)
        pos = start
        while pos < end:
            hi = min(end, pos + d.chunk_size)
            if hi < end:
                lo = pos + max(d.overlap + 1, d.chunk_size // 2)
                hi = boundary(lo, hi)
            out.append((parent, "".join(parts[pos:hi]).strip()))
            if len(out) > 2400:
                raise Fault(413, "Too many chunks. Reduce overlap or increase chunk size")
            if hi == end:
                break
            pos = hi - d.overlap
    return out


def indexed(row: Any, duplicate: bool) -> Indexed:
    return Indexed(
        id=row.id,
        source=row.source,
        sha256=row.sha256,
        version=row.version,
        chunks=row._mapping["count"],
        embedding=row.embedding,
        metadata=row.tags,
        revision=row.revision,
        duplicate=duplicate,
    )


async def history(c: AsyncConnection, ns: str, source: str | None = None) -> list[Indexed]:
    stmt = select(docs).where(docs.c.ns == ns)
    stmt = stmt.where(docs.c.source == source) if source else stmt.where(docs.c.active.is_(True))
    return [indexed(row, False) for row in await c.execute(stmt.order_by(docs.c.revision.desc()))]


async def remove_source(engine: AsyncEngine, ns: str, document_id: str) -> None:
    """Require the current revision ID so a stale client cannot delete a re-indexed source."""
    async with engine.begin() as c:
        await lock_space(c, ns)
        source = await c.scalar(
            select(docs.c.source).where(
                docs.c.ns == ns, docs.c.id == document_id, docs.c.active.is_(True)
            )
        )
        if not source:
            raise Fault(404, "Active document not found. Refresh the source list.")
        target = (docs.c.ns == ns) & (docs.c.source == source)
        versions = select(docs.c.id).where(target)
        # Foreign keys cascade from chunks to postings and graph edges.
        await c.execute(chunks.delete().where(chunks.c.ns == ns, chunks.c.doc.in_(versions)))
        await c.execute(docs.delete().where(target))
        # Saved answers can quote removed content. Purge derivative history.
        await invalidate(c, ns, "source:" + source)
        await bump(c, ns)


def prepare(
    d: Document, enc: Encoder
) -> tuple[
    dict[str, str],
    str,
    list[tuple[str, str]],
    list[list[float]],
    list[list[tuple[str, str, str, str]]],
]:
    text, tags = decode(d)
    digest = hashlib.sha256(text.encode()).hexdigest()
    units = split(text, d, enc)
    vectors = enc.batch([s for _, s in units])
    return tags, digest, units, vectors, [extract(s) for _, s in units]


async def ingest(
    engine: AsyncEngine, ns: str, d: Document, enc: Encoder, claim: tuple[str, int] | None = None
) -> Indexed:
    fingerprint = hashlib.sha256(
        (json.dumps(d.model_dump(), sort_keys=True) + enc.cfg.version).encode()
    ).hexdigest()
    latest = select(docs).where(docs.c.ns == ns, docs.c.source == d.source, docs.c.active.is_(True))

    async def finish(c: AsyncConnection, value: Indexed) -> Indexed:
        # The last lease holder publishes the index and acknowledgement together.
        if claim:
            ack = (
                update(jobs)
                .where(
                    jobs.c.ns == ns,
                    jobs.c.id == claim[0],
                    jobs.c.attempts == claim[1],
                    jobs.c.status == "running",
                )
                .values(status="done", payload=None, error=None, result=value.model_dump())
                .returning(jobs.c.id)
            )
            if not await c.scalar(ack):
                raise Fault(409, "Lease lost")
        return value

    if claim is None:
        async with engine.connect() as c:
            current = (await c.execute(latest)).first()
            if current and current.fingerprint == fingerprint:
                return indexed(current, True)
    tags, digest, units, vecs, triples = await asyncio.to_thread(prepare, d, enc)
    async with engine.begin() as c:
        await lock_space(c, ns)
        if claim and not await c.scalar(
            select(jobs.c.id)
            .where(jobs.c.id == claim[0], jobs.c.attempts == claim[1], jobs.c.status == "running")
            .with_for_update()
        ):
            raise Fault(409, "Lease lost")
        current = (await c.execute(latest)).first()
        if current and current.fingerprint == fingerprint:
            return await finish(c, indexed(current, True))
        version = 1
        if current:
            version = current.version + 1
            await c.execute(update(docs).where(docs.c.id == current.id).values(active=False))
        rev = await bump(c, ns)
        doc = uid()
        await c.execute(
            docs.insert().values(
                id=doc,
                ns=ns,
                source=d.source,
                version=version,
                active=True,
                sha256=digest,
                fingerprint=fingerprint,
                embedding=enc.cfg.version,
                tags=tags,
                count=len(units),
                revision=rev,
            )
        )
        for i, ((parent, body), vec, relations) in enumerate(
            zip(units, vecs, triples, strict=True)
        ):
            key = uid()
            counts = Counter(words(body))
            await c.execute(
                chunks.insert().values(
                    id=key,
                    doc=doc,
                    ns=ns,
                    parent=parent,
                    position=i,
                    body=body,
                    length=sum(counts.values()),
                    vec=vec,
                )
            )
            if counts:
                await c.execute(
                    postings.insert(), [dict(chunk=key, term=t, tf=n) for t, n in counts.items()]
                )
            if relations:
                await c.execute(
                    edges.insert(),
                    [
                        dict(id=uid(), ns=ns, chunk=key, start=a, end=b, relation=r, evidence=s)
                        for a, r, b, s in relations
                    ],
                )
        return await finish(c, indexed((await c.execute(latest)).one(), False))
