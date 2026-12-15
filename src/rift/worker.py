import asyncio
import logging
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from .contracts import Document, Fault, Job
from .db import lock_space, uid
from .ingest import ingest
from .schema_v1 import jobs
from .vectors import Encoder


async def enqueue(engine: AsyncEngine, ns: str, d: Document, quota: int = 100) -> Job:
    key = uid()
    async with engine.begin() as c:
        await lock_space(c, ns)
        waiting = await c.scalar(
            select(func.count())
            .select_from(jobs)
            .where(jobs.c.ns == ns, jobs.c.status.in_(["queued", "running"]))
        )
        if waiting is not None and waiting >= quota:
            raise Fault(429, "Pending ingestion quota reached")
        await c.execute(
            jobs.insert().values(
                id=key,
                ns=ns,
                status="queued",
                created=time.time(),
                attempts=0,
                payload=d.model_dump(),
            )
        )
    return Job(id=key, status="queued", attempts=0)


async def status(c: AsyncConnection, ns: str, key: str) -> Job:
    row = (await c.execute(select(jobs).where(jobs.c.id == key, jobs.c.ns == ns))).first()
    if not row:
        raise Fault(404, "Unknown job")
    return Job(
        id=row.id, status=row.status, attempts=row.attempts, result=row.result, error=row.error
    )


def marker() -> Path:
    return Path(tempfile.gettempdir()) / "rift-worker.heartbeat"


def healthy() -> bool:
    try:
        return time.time() - marker().stat().st_mtime < 90
    except OSError:
        return False


async def renew(engine: AsyncEngine, item: Any) -> None:
    while True:
        await asyncio.sleep(30)
        try:
            async with engine.begin() as c:
                key = await c.scalar(
                    update(jobs)
                    .where(
                        jobs.c.id == item.id,
                        jobs.c.attempts == item.attempts,
                        jobs.c.status == "running",
                    )
                    .values(lease=time.time() + 300)
                    .returning(jobs.c.id)
                )
            if not key:
                return
            await asyncio.to_thread(marker().touch)
        except Exception as exc:
            logging.error("Lease renewal failed (%s)", type(exc).__name__)


async def tick(engine: AsyncEngine, enc: Encoder) -> bool:
    available = or_(
        jobs.c.status == "queued", and_(jobs.c.status == "running", jobs.c.lease < time.time())
    )
    async with engine.begin() as c:
        next_job = (
            select(jobs.c.id)
            .where(available)
            .order_by(jobs.c.created)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        stmt = (
            update(jobs)
            .where(jobs.c.id == next_job.scalar_subquery(), available)
            .values(status="running", attempts=jobs.c.attempts + 1, lease=time.time() + 300)
            .returning(jobs)
        )
        item = (await c.execute(stmt)).first()
    if not item:
        return False
    completion = update(jobs).where(
        jobs.c.id == item.id, jobs.c.attempts == item.attempts, jobs.c.status == "running"
    )
    renewal = asyncio.create_task(renew(engine, item))
    try:
        if item.attempts > 3:
            raise Fault(409, "Worker lease expired repeatedly")
        await ingest(
            engine, item.ns, Document.model_validate(item.payload), enc, (item.id, item.attempts)
        )
        return True
    except Fault as e:
        completion = completion.values(status="failed", error=e.message, payload=None)
    except Exception as exc:
        logging.error("Index job %s failed (%s)", item.id, type(exc).__name__)
        completion = completion.values(
            status="queued" if item.attempts < 3 else "failed",
            error="Indexing failed",
            payload=item.payload if item.attempts < 3 else None,
        )
    finally:
        renewal.cancel()
        with suppress(asyncio.CancelledError):
            await renewal
    async with engine.begin() as c:
        await c.execute(completion)
    return True


async def loop(engine: AsyncEngine, enc: Encoder, stop: asyncio.Event) -> None:
    next_update = 0.0
    while not stop.is_set():
        try:
            processed = await tick(engine, enc)
            if not enc.cfg.inline_worker and time.monotonic() >= next_update:
                await asyncio.to_thread(marker().touch)
                next_update = time.monotonic() + 10
            if processed:
                continue
        except Exception as exc:
            logging.error("Worker poll failed (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), 0.5)
        except TimeoutError:
            pass
