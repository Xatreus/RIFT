from fastapi.testclient import TestClient

from rift.api import create_app


def test_history_is_opt_in_scoped_durable_and_grounded(config):
    url = "/v1/a/infer"
    body = {"query": "Who owns Atlas?", "route": "extractive", "filters": {"team": "blue"}}
    with TestClient(create_app(config)) as client:
        document = {
            "source": "alpha",
            "content": "Meridian owns Atlas.",
            "metadata": body["filters"],
        }
        did = client.post("/v1/a/documents", json=document).json()["id"]
        assert client.post(url, json=body).json()["conversation_id"] is None
        first = client.post(url, json=body | {"remember": True}).json()
        key = first["conversation_id"]
        assert key and "Meridian" in first["answer"]
    with TestClient(create_app(config)) as client:
        follow = body | {"query": "Who owns it?", "route": "fusion", "conversation_id": key}
        assert client.post("/v1/b/infer", json=follow).status_code == 404
        for change in [{"filters": {}}, {"system": "Changed policy"}, {"memory": False}]:
            assert client.post(url, json=follow | change).status_code == 404
        result = client.post(url, json=follow).json()
        assert result["conversation_id"] == key and not result["cached"]
        assert "Meridian" in result["answer"] and "alpha@1" in result["answer"]
        assert result["context"]["usage"]["history"] > 0
        assert result["context"]["prompt"].endswith("[user]\nWho owns it?\n\n")
        assert client.delete("/v1/a/documents/" + did).status_code == 204
        assert client.post(url, json=follow).status_code == 404


def test_turn_budget_and_forget(api):
    url = "/v1/a/infer"
    body = {
        "query": "Atlas",
        "items": [{"category": "evidence", "text": "Atlas runs on Orion."}],
        "remember": True,
    }
    first = api.post(url, json=body).json()
    key = first["conversation_id"]
    follow = body | {"conversation_id": key}
    for index in range(7):
        data = api.post(url, json=follow | {"query": f"Atlas {index}"}).json()
        assert data["context"]["consumed"] <= 3584
    history = [p for p in data["context"]["selected"] if p["category"] == "history"]
    assert len(history) == 4 and "Atlas 2" in history[0]["text"]
    missing = api.post(url, json=follow | {"items": [], "query": "Where is it?"}).json()
    assert missing["answer"] == "Insufficient evidence."
    assert api.post("/v1/b/conversations/forget", json={"conversation_id": key}).status_code == 404
    assert api.post("/v1/a/conversations/forget", json={"conversation_id": key}).status_code == 204
    assert api.post(url, json=follow).status_code == 404


async def test_stale_write_and_expiry(config):
    import pytest
    from sqlalchemy import update

    from rift import conversations
    from rift.contracts import Fault, Run
    from rift.db import lifespan_db
    from rift.schema_v2 import chats

    async with lifespan_db(config) as engine:
        q = Run(query="Atlas", remember=True)
        previous = conversations.Conversation()
        key = await conversations.append(engine, "x", 0, config, q, previous, "First", None, set())
        q.conversation_id = key
        async with engine.connect() as conn:
            prior = await conversations.read(conn, "x", q)
        await conversations.append(engine, "x", 0, config, q, prior, "Second", prior.expires, set())
        with pytest.raises(Fault, match="changed"):
            await conversations.append(
                engine, "x", 0, config, q, prior, "Stale", prior.expires, set()
            )
        async with engine.begin() as conn:
            await conn.execute(update(chats).values(expires=0))
            with pytest.raises(Fault, match="not found"):
                await conversations.read(conn, "x", q)
