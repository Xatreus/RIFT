"""Small reproducible classifier for routing between single and multi-source extraction."""

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from .contracts import Contract, Fault
from .db import lock_space
from .schema_v1 import models
from .vectors import words


class Sample(Contract):
    query: str
    fusion: bool


def features(query: str) -> list[float]:
    terms = words(query)
    return [
        1.0,
        min(1, len(terms) / 24),
        float(
            bool(
                set(terms)
                & {"compare", "explain", "summarize", "design", "synthesize", "contrast", "discuss"}
            )
        ),
        float(" and " in query.casefold()),
    ]


def train(path: Path, tracking: bool = False) -> dict[str, Any]:
    data = path.read_bytes()
    rows = [Sample.model_validate_json(s) for s in data.splitlines() if s.strip()]
    if len({r.fusion for r in rows}) != 2:
        raise Fault(422, "Both routing labels are required")
    x = np.array([features(r.query) for r in rows])
    y = np.array([r.fusion for r in rows], dtype=float)
    w = np.zeros(4)
    for _ in range(600):
        p = 1 / (1 + np.exp(-(x @ w)))
        w -= 0.4 * (x.T @ (p - y) / len(y) + 0.003 * w)
    result = {
        "dataset": hashlib.sha256(data).hexdigest(),
        "weights": w.tolist(),
        "mean": x.mean(axis=0).tolist(),
        "std": x.std(axis=0).tolist(),
        "examples": len(rows),
        "algorithm": "local-logistic-v2",
        "training_accuracy": float(np.mean(((x @ w) >= 0) == y)),
    }
    if tracking:
        import mlflow

        with mlflow.start_run():
            mlflow.log_param("dataset", result["dataset"])
            mlflow.log_metric("training_accuracy", result["training_accuracy"])
            mlflow.log_dict(result, "router.json")
    return result


async def register(engine: AsyncEngine, data: dict[str, Any]) -> str:
    key = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    async with engine.begin() as c:
        await lock_space(c, ".registry")
        if not await c.scalar(select(models.c.digest).where(models.c.digest == key)):
            await c.execute(
                models.insert().values(
                    digest=key, data=data, state="candidate", created=time.time()
                )
            )
    return key


async def activate(engine: AsyncEngine, key: str | None) -> str:
    async with engine.begin() as c:
        await lock_space(c, ".registry")
        cond = models.c.digest == key if key else models.c.state == "previous"
        choice = await c.scalar(select(models.c.digest).where(cond))
        if not choice:
            raise Fault(404, "Model or previous version unavailable")
        if choice == await c.scalar(select(models.c.digest).where(models.c.state == "active")):
            return str(choice)
        for src, dst in [("previous", "archived"), ("active", "previous")]:
            await c.execute(update(models).where(models.c.state == src).values(state=dst))
        await c.execute(update(models).where(models.c.digest == choice).values(state="active"))
        return str(choice)


async def route(c: AsyncConnection, query: str) -> bool:
    data = await c.scalar(select(models.c.data).where(models.c.state == "active"))
    if data is None or data.get("algorithm") != "local-logistic-v2":
        return any(features(query)[2:])
    return bool(np.dot(features(query), data["weights"]) >= 0)


async def report(engine: AsyncEngine, samples: Path | None) -> list[dict[str, Any]]:
    async with engine.connect() as c:
        rows = [dict(r._mapping) for r in await c.execute(select(models))]
    if samples:
        x = np.array(
            [
                features(Sample.model_validate_json(s).query)
                for s in (await asyncio.to_thread(samples.read_bytes)).splitlines()
                if s.strip()
            ]
        )
        if not len(x):
            raise Fault(422, "No samples")
        for r in rows:
            data = r["data"]
            r["mean_shift_sigma"] = (
                np.abs(x.mean(axis=0) - data["mean"]) / np.maximum(data["std"], 0.05)
            ).tolist()
    return rows
