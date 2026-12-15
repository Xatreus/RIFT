"""Run against a migrated disposable PostgreSQL and Redis pair."""

from uuid import uuid4

from fastapi.testclient import TestClient

from rift.api import create_app


def test_cluster():
    ns = uuid4().hex
    url = f"/v1/{ns}/"
    with TestClient(create_app()) as api:
        assert api.get("/ready").status_code == 200
        assert api.post(
            url + "documents",
            json={"source": "note", "content": "Atlas uses Delta.", "metadata": {"group": "alpha"}},
        ).is_success
        q = {"query": "Atlas", "filters": {"group": "alpha"}}
        r = api.post(url + "search", json={**q, "mode": "dense"})
        assert r.json()["hits"][0]["source"] == "note"
        assert not api.post(url + "infer", json=q).json()["cached"]
    with TestClient(create_app()) as api:
        assert api.post(url + "infer", json=q).json()["cached"]
