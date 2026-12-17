import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from rift import registry, worker
from rift.api import create_app
from rift.contracts import Assemble, Change, Document, Fact, GraphQuery, Recall, Run, Search
from rift.db import lifespan_db
from rift.sdk import Client
from rift.vectors import Encoder

root = "/v1/test/"


def test_service(api):
    assert api.get("/health").status_code == api.get("/ready").status_code == 200
    assert "rift_request_seconds" in api.get("/metrics").text
    invalid = api.post(root + "search", json={"query": "x", "extra": 0})
    assert invalid.json()["error"]["status"] == 422 and invalid.headers["x-request-id"]
    assert "/v1/{ns}/infer" in api.get("/openapi.json").json()["paths"]
    assert (
        api.post(root + "context", json={"query": "q", "window": 40, "reserve": 10}).status_code
        == 422
    )


def test_auth(config):
    config = type(config)(namespace_keys={"alpha": "a" * 20})
    with TestClient(create_app(config)) as api:
        headers = {"authorization": "Bearer " + "a" * 20}
        assert api.get("/v1/alpha/documents", headers=headers).is_success
        assert api.get("/v1/beta/documents", headers=headers).status_code == 401
        assert api.get("/v1/alpha/documents").status_code == 401


def test_document_graph_and_scoring(api):
    d = {
        "source": "map",
        "content": "Atlas uses Orion. Orion runs on Delta. Delta hosts River.",
        "metadata": {"team": "west"},
    }
    assert api.post(root + "documents", json=d).json()["version"] == 1
    assert api.post(root + "documents", json=d).json()["duplicate"]
    assert api.post("/v1/other/graph", json={}).json()["nodes"] == []
    result = api.post(root + "graph", json={"mode": "traverse", "query": "Atlas", "hops": 2}).json()
    nodes = {n["label"]: n for n in result["nodes"]}
    assert "River" not in nodes and nodes["Delta"]["path"] == ["atlas", "orion", "delta"]
    assert result["summaries"]
    for mode in ("bm25", "hybrid", "graph", "adaptive", "rerank", "dense"):
        q = {"query": "Atlas and Delta", "mode": mode}
        r = api.post(root + "search", json=q).json()
        assert r["hits"][0]["source"] == "map" and not r["insufficient"]
        assert len(r["queries"]) <= 2
        if mode == "bm25":
            assert sum(r["hits"][0]["terms"].values()) == r["hits"][0]["score"]
        assert not api.post(root + "search", json={**q, "filters": {"team": "east"}}).json()["hits"]
    assert (
        api.post(root + "documents", json={**d, "content": "Saturn owns Vega."}).json()["version"]
        == 2
    )
    assert api.post(root + "search", json={"query": "Atlas", "mode": "bm25"}).json()["insufficient"]
    assert len(api.get(root + "documents?source=map").json()) == 2
    past = api.post(root + "graph", json={"revision": 1}).json()
    assert past["revision"] == 1 and any(n["label"] == "Atlas" for n in past["nodes"])
    assert all(n["label"] != "Atlas" for n in api.post(root + "graph", json={}).json()["nodes"])


def test_concurrent_duplicate(api):
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(
                lambda _: api.post(
                    root + "documents", json={"source": "note", "content": "long old text"}
                ).json(),
                range(6),
            )
        )
    assert sum(not r["duplicate"] for r in results) == 1


def test_restart_and_namespaces(config):
    fact = dict(key="time", text="Planning at noon", tier="semantic", approved=True)
    with TestClient(create_app(config)) as api:
        r = api.post(root + "memory", json=fact).json()
        assert api.post(root + "memory", json=fact).json()["id"] == r["id"]
        assert api.post(root + "memory", json=dict(fact, text="ten")).status_code == 409
        assert api.post(root + "memory", json=dict(fact, approved=False)).status_code == 422
    with TestClient(create_app(config)) as api:
        url = root + "memory/" + r["id"]
        assert api.get(url).json()["text"] == fact["text"]
        assert api.get("/v1/other/memory/" + r["id"]).status_code == 404
        assert api.post("/v1/other/memory/search", json={}).json() == []
        change = dict(fact, text="Planning at ten", expected_version=1)
        assert api.put(url, json=change).json()["version"] == 2
        assert api.put(url, json=change).status_code == 409
        event = api.post(
            root + "memory/consolidate",
            json={"ids": [r["id"]], "key": "session", "outcome": "booked"},
        ).json()
        assert event["tier"] == "episodic"
        assert api.delete(url + "?version=1").status_code == 409
        assert api.delete(url + "?version=2").status_code == 204
        assert api.get(url).status_code == 404


def test_policy(config):
    config.memory_quota = 1
    config.working_budget = 6
    with TestClient(create_app(config)) as c:
        assert c.post(root + "memory", json=dict(key="a", text="abcdefgh")).status_code == 409
        item = c.post(root + "memory", json=dict(key="b", text="short", ttl=1)).json()
        assert c.post(root + "memory", json=dict(key="c", text="tiny")).status_code == 409
        time.sleep(1.05)
        assert c.get(root + "memory/" + item["id"]).status_code == 404
        assert c.post(root + "memory", json=dict(key="c", text="tiny")).is_success


def test_sdk_cache(api):
    def forward(r):
        return api.request(r.method, str(r.url), content=r.content, headers=r.headers)

    with Client(transport=httpx.MockTransport(forward), url="http://testserver") as sdk:
        sdk.ingest(Document(source="a", content="Gemini uses Mercury."))
        assert sdk.documents()[0].version == 1
        assert sdk.graph(GraphQuery()).nodes
        assert sdk.search(Search(query="Mercury")).hits
        assert sdk.assemble(Assemble(query="Now")).remaining > 0
        q = Run(query="What uses Mercury?")
        assert "Gemini" in sdk.infer(q).answer
        assert sdk.infer(q).cached
        fact = sdk.remember(Fact(key="related", text="Atlas uses Mercury."))
        assert not sdk.infer(q).cached
        assert sdk.read(fact.id).key == sdk.recall(Recall(query="Atlas"))[0].key
        updated = sdk.update(fact.id, Change(key=fact.key, expected_version=1, text="Delta"))
        sdk.delete(updated.id, 2)
        sdk.remove_source(sdk.documents()[0].id)
        assert not sdk.documents()


async def test_durable_queue(config):
    async with lifespan_db(config) as e:
        job = await worker.enqueue(e, "test", Document(source="a", content="Atlas uses Vega."))
    async with lifespan_db(config) as e:
        assert await worker.tick(e, Encoder(config))
        async with e.connect() as c:
            assert (await worker.status(c, "test", job.id)).status == "done"
        assert not await worker.tick(e, Encoder(config))


async def test_registry(config):
    data = registry.train(Path("ml/routing.jsonl"))
    async with lifespan_db(config) as e:
        a = await registry.register(e, data)
        b = await registry.register(e, dict(data, examples=42))
        assert await registry.activate(e, a) == a
        async with e.connect() as c:
            assert await registry.route(c, "Compare networks and deployments")
            assert not await registry.route(c, "Who manages Orion?")
        assert await registry.activate(e, b) == b
        assert await registry.activate(e, None) == a
        report = await registry.report(e, Path("ml/routing.jsonl"))
        assert report[0]["mean_shift_sigma"] == [0] * 4
