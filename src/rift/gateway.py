"""Admission before parsing application data, with the same policy on every replica."""

import asyncio
import hashlib
import hmac
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings

LIMIT_SCRIPT = """
local used = redis.call('INCR', KEYS[1])
if used == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return {used, redis.call('TTL', KEYS[1])}
"""


def error(status: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"status": status, "message": message}}, status_code=status, headers=headers
    )


def matches(value: str, key: str) -> bool:
    return hmac.compare_digest(value.encode(), ("Bearer " + key).encode())


class BodyLimit:
    """Buffer at most one bounded request including streams without Content-Length."""

    def __init__(self, app: ASGIApp, limit: int, timeout: float) -> None:
        self.app, self.limit, self.timeout = app, limit, timeout

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in {"/health", "/ready"}:
            await self.app(scope, receive, send)
            return
        payload = bytearray()
        try:
            async with asyncio.timeout(self.timeout):
                while True:
                    event = await receive()
                    if event["type"] == "http.disconnect":
                        return
                    part = event.get("body", b"")
                    if len(payload) + len(part) > self.limit:
                        await error(413, "Payload too large")(scope, receive, send)
                        return
                    payload.extend(part)
                    if not event.get("more_body", False):
                        break
        except TimeoutError:
            await error(408, "Request body timed out")(scope, receive, send)
            return
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(payload), "more_body": False}

        await self.app(scope, replay, send)


class Admission:
    def __init__(self, cfg: Settings) -> None:
        self.cfg = cfg
        self.slots = asyncio.Semaphore(cfg.max_inflight)

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        cfg = self.cfg
        path = request.scope["path"]
        auth = request.headers.get("authorization", "")
        if path.rstrip("/") in ("/health", "/ready"):
            return await call_next(request)
        if path.rstrip("/") == "/metrics":
            if cfg.metrics_key and not matches(auth, cfg.metrics_key.get_secret_value()):
                return error(401, "Metrics credentials required", {"WWW-Authenticate": "Bearer"})
            if cfg.production and not cfg.metrics_key:
                return error(404, "Not found")
        ns = None
        if path.startswith("/v1/"):
            ns = path.split("/", 3)[2]
            if cfg.namespace_keys or cfg.api_key:
                key = cfg.namespace_keys.get(ns) if cfg.namespace_keys else cfg.api_key
                if not key or not matches(auth, key.get_secret_value()):
                    return error(401, "Invalid credentials", {"WWW-Authenticate": "Bearer"})
        size = request.headers.get("content-length", "0")
        if not size.isdecimal() or len(size) > 15:
            return error(400, "Invalid length")
        if int(size) > cfg.max_body_bytes:
            return error(413, "Payload too large")
        if self.slots.locked():
            return error(503, "Request capacity reached", {"Retry-After": "1"})
        async with self.slots:
            if ns and cfg.production:
                redis: Any = request.app.state.cache.redis
                identifier = hashlib.sha256(ns.encode()).hexdigest()
                try:
                    used, ttl = await redis.eval(LIMIT_SCRIPT, 1, "rift:limit:" + identifier)
                except Exception:
                    return error(503, "Admission service unavailable", {"Retry-After": "3"})
                if int(used) > cfg.requests_per_minute:
                    return error(
                        429,
                        "Namespace request limit reached",
                        {"Retry-After": str(max(1, int(ttl)))},
                    )
            return await call_next(request)
