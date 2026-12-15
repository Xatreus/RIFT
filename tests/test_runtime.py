import pytest
from sqlalchemy import update

from rift.contracts import Document, Fault
from rift.db import lifespan_db
from rift.inference import Cache
from rift.ingest import history, ingest
from rift.schema_v1 import jobs
from rift.vectors import Encoder
from rift.worker import enqueue, status, tick


async def test_expired_claim_and_recovery(config):
    d = Document(source="log", content="Orion runs on Delta.")
    enc = Encoder(config)
    async with lifespan_db(config) as engine:
        job = await enqueue(engine, "demo", d)
        async with engine.begin() as c:
            await c.execute(
                update(jobs)
                .where(jobs.c.id == job.id)
                .values(status="running", lease=1, attempts=2)
            )
        with pytest.raises(Fault, match="Lease lost"):
            await ingest(engine, "demo", d, enc, (job.id, 1))
        async with engine.connect() as c:
            assert await history(c, "demo") == []
        assert await tick(engine, enc)
        async with engine.connect() as c:
            s = await status(c, "demo", job.id)
            assert s.status == "done" and s.attempts == 3 and s.result.version == 1
        repeated = await enqueue(engine, "demo", d)
        assert await tick(engine, enc)
        async with engine.connect() as c:
            assert (await status(c, "demo", repeated.id)).result.duplicate
            assert len(await history(c, "demo", d.source)) == 1


async def test_invalid_job_terminates(config):
    async with lifespan_db(config) as engine:
        job = await enqueue(
            engine, "test", Document(source="broken.json", format="json", content="{")
        )
        assert await tick(engine, Encoder(config))
        async with engine.connect() as c:
            result = await status(c, "test", job.id)
            assert result.status == "failed" and result.error == "Invalid json content"
        assert not await tick(engine, Encoder(config))


async def test_approximate_cache_requires_matching_scope(config):
    cache = Cache(config)
    await cache.put("exact", "v1", [1.0, 0.0], "answer")
    assert await cache.get("reworded", "v1", [1.0, 0.0]) is None
    config.cache_threshold = 0.97
    assert await cache.get("reworded", "v1", [0.99, 0.14]) == "answer"
    assert await cache.get("reworded", "v2", [0.99, 0.14]) is None
    assert await cache.get("unrelated", "v1", [0.0, 1.0]) is None


def test_revision_change_requires_reindex(config):
    from fastapi.testclient import TestClient

    from rift.api import create_app

    body = dict(source="v", content="Orion uses Delta.")
    with TestClient(create_app(config)) as c:
        assert c.post("/v1/demo/documents", json=body).is_success
    config.embedding_revision = "v2"
    with TestClient(create_app(config)) as c:
        assert c.post("/v1/demo/search", json={"query": "Delta"}).status_code == 409
        assert c.post("/v1/demo/documents", json=body).json()["version"] == 2
        assert c.post("/v1/demo/search", json={"query": "Delta"}).is_success
