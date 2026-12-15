import secrets
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import Response

from rift.api import create_app
from rift.config import Settings
from rift.contracts import Document, Fault
from rift.db import lifespan_db
from rift.gateway import Admission
from rift.worker import enqueue


def production(**changes):
    values = dict(
        production=True,
        database_url="postgresql+asyncpg://db/test",
        redis_url="redis://cache",
        namespace_keys={"team": secrets.token_hex(20)},
        inline_worker=False,
    )
    return Settings(_env_file=None, **(values | changes))


@pytest.mark.parametrize(
    "invalid",
    [
        {"namespace_keys": {}},
        {"api_key": secrets.token_hex(20)},
        {"namespace_keys": {"a": "short"}},
        {"namespace_keys": {"a": "a" * 32, "b": "a" * 32}},
        {"redis_url": None},
        {"database_url": "sqlite+aiosqlite:///test.db"},
        {"provider": "compatible", "provider_url": "http://models.example.com"},
        {"inline_worker": True},
    ],
)
def test_production_validation(invalid):
    with pytest.raises(ValidationError):
        production(**invalid)


def test_stream_limit_and_early_auth(config):
    cfg = config.model_copy(
        update={"max_body_bytes": 128, "namespace_keys": production().namespace_keys}
    )
    with TestClient(create_app(cfg)) as c:
        url = "/v1/team/documents"
        r = c.post(url, content="x" * 400)
        assert r.status_code == 401 and r.headers["x-request-id"]
        key = cfg.namespace_keys["team"].get_secret_value()
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        r = c.post(url, headers=headers, content=iter([b"x" * 80, b"y" * 80]))
        assert r.status_code == 413
        assert r.headers["cache-control"] == "no-store"
        assert c.post(url, json={"source": "a", "content": "New"}, headers=headers).is_success


async def test_capacity_and_redis_failure():
    cfg = production(max_inflight=1, requests_per_minute=1)
    limit = Admission(cfg)
    key = cfg.namespace_keys["team"].get_secret_value()

    class Counter:
        count = 0

        async def eval(self, *args):
            self.count += 1
            if self.count > 2:
                raise ConnectionError
            return self.count, 42

    request = Request(
        {
            "type": "http",
            "path": "/v1/team/documents",
            "headers": [(b"authorization", ("Bearer " + key).encode())],
            "app": SimpleNamespace(state=SimpleNamespace(cache=SimpleNamespace(redis=Counter()))),
        }
    )

    async def ok(_):
        return Response()

    async with limit.slots:
        assert (await limit.dispatch(request, ok)).status_code == 503
    assert (await limit.dispatch(request, ok)).status_code == 200
    limited = await limit.dispatch(request, ok)
    assert limited.status_code == 429 and limited.headers["retry-after"] == "42"
    assert (await limit.dispatch(request, ok)).status_code == 503


async def test_quota_per_namespace(config):
    doc = Document(source="log", content="Atlas")
    async with lifespan_db(config) as db:
        await enqueue(db, "team", doc, 1)
        with pytest.raises(Fault) as error:
            await enqueue(db, "team", doc, 1)
        assert error.value.status == 429
        assert (await enqueue(db, "other", doc, 1)).status == "queued"
