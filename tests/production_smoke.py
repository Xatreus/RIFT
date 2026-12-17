"""Authenticated black-box checks on a disposable Compose deployment only."""

import json
import os
import time
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values


def test_production_stack():
    config = dotenv_values(Path(os.environ.get("RIFT_TEST_ENV", ".env.production")))
    keys = json.loads(config["RIFT_NAMESPACE_KEYS"])
    headers = {"Authorization": "Bearer " + keys["demo"]}
    root = f"http://127.0.0.1:{config['RIFT_PORT']}"
    web = f"http://127.0.0.1:{config['RIFT_WEB_PORT']}"
    unique = "test" + uuid4().hex
    with httpx.Client(base_url=root, timeout=15) as c:
        assert c.get("/ready").json() == {"status": "ready"}
        assert c.get("/openapi.json").status_code == 404
        assert c.get("/metrics").status_code == 401
        assert c.get(
            "/metrics", headers={"Authorization": "Bearer " + config["RIFT_METRICS_KEY"]}
        ).is_success
        assert c.get("/v1/demo/documents").status_code == 401
        assert c.get("/v1/other/documents", headers=headers).status_code == 401
        job = c.post(
            "/v1/demo/jobs",
            headers=headers,
            json={
                "source": unique,
                "content": "Atlas uses Orion. Orion runs on Delta.",
                "metadata": {"test": unique},
            },
        )
        assert job.status_code == 202
        for _ in range(100):
            status = c.get("/v1/demo/jobs/" + job.json()["id"], headers=headers).json()
            if status["status"] != "queued" and status["status"] != "running":
                break
            time.sleep(0.2)
        assert status["status"] == "done"
        query = {"query": "Atlas", "filters": {"test": unique}}
        for mode in ("bm25", "dense", "hybrid", "adaptive", "rerank", "graph"):
            response = c.post("/v1/demo/search", headers=headers, json={**query, "mode": mode})
            assert response.json()["hits"][0]["source"] == unique
        assert c.post(
            "/v1/demo/graph",
            headers=headers,
            json={"query": "Atlas", "mode": "traverse", "filters": query["filters"]},
        ).json()["nodes"]
        for strategy in ("extractive", "fusion"):
            result = c.post(
                "/v1/demo/infer", headers=headers, json={**query, "route": strategy}
            ).json()
            assert "Atlas" in result["answer"] and unique + "@1#0" in result["answer"]
            assert result["strategy"] == strategy
        for _ in range(30):
            try:
                if c.get(web + "/api/ready").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(1)
        assert c.get(web + "/api/v1/demo/documents", headers=headers).is_success
        assert c.get(web + "/api/v1/demo/documents").status_code == 401
        source = "/v1/demo/documents/" + status["result"]["id"]
        assert c.delete(source).status_code == 401
        assert c.delete(web + "/api" + source, headers=headers).status_code == 204
        assert not c.post("/v1/demo/search", headers=headers, json=query).json()["hits"]
