import asyncio
import hmac
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Histogram, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from starlette.exceptions import HTTPException

from . import conversations, inference, memory, worker
from .config import Settings
from .context import assemble
from .contracts import (
    Answer,
    Assemble,
    Change,
    Consolidate,
    Context,
    Document,
    Fact,
    Fault,
    ForgetConversation,
    Graph,
    GraphQuery,
    Indexed,
    Job,
    Memory,
    Recall,
    Results,
    Run,
    Search,
    Space,
)
from .db import lifespan_db, snapshot, uid
from .gateway import Admission, BodyLimit, error
from .graph import graph
from .ingest import history, ingest, remove_source
from .retrieval import search
from .vectors import Encoder

log = logging.getLogger("rift")
duration = Histogram("rift_request_seconds", "API latency", ["route", "method", "status"])


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    enc = Encoder(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with lifespan_db(cfg) as engine:
            app.state.db = engine
            redis = None
            if cfg.redis_url:
                from redis.asyncio import Redis

                redis = Redis.from_url(cfg.redis_url, decode_responses=True, socket_timeout=3)
            app.state.cache = inference.Cache(cfg, redis)
            stop = asyncio.Event()
            task = (
                asyncio.create_task(worker.loop(engine, enc, stop)) if cfg.inline_worker else None
            )
            try:
                yield
            finally:
                stop.set()
                if task:
                    await task
                if redis:
                    await redis.aclose()
                if tracer:
                    await asyncio.to_thread(tracer.shutdown)

    tracer = None
    if cfg.otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        tracer = TracerProvider()
        tracer.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=cfg.otlp_endpoint)))
    app = FastAPI(
        title="RIFT",
        version="0.4.0",
        lifespan=lifespan,
        openapi_url=None if cfg.production else "/openapi.json",
    )
    app.add_middleware(BodyLimit, limit=cfg.max_body_bytes, timeout=cfg.read_timeout)
    admission = Admission(cfg)

    @app.exception_handler(Fault)
    async def fault(_: Request, e: Fault) -> Response:
        return error(e.status, e.message)

    @app.exception_handler(HTTPException)
    async def status_error(_: Request, e: HTTPException) -> Response:
        return error(e.status_code, str(e.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> Response:
        issue = e.errors()[0]
        return error(422, ".".join(map(str, issue["loc"])) + " — " + issue["msg"])

    @app.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = uid()
        start = time.perf_counter()
        span = tracer.get_tracer("rift").start_span("http") if tracer else None
        try:
            resp: Response = await admission.dispatch(request, call_next)
        except Exception as exc:
            log.error(json.dumps({"id": request_id, "exception": type(exc).__name__}))
            resp = error(500, "Internal error")
        route = getattr(request.scope.get("route"), "path", "unknown")
        elapsed = time.perf_counter() - start
        method = (
            request.method
            if request.method in {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}
            else "OTHER"
        )
        duration.labels(route, method, str(resp.status_code)).observe(elapsed)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Frame-Options"] = "DENY"
        if span:
            span.update_name(route)
            span.set_attribute("http.response.status_code", resp.status_code)
            span.set_attribute("request.id", request_id)
            span.end()
        resp.headers["X-Request-ID"] = request_id
        log.info(
            json.dumps(
                dict(
                    id=request_id,
                    route=route,
                    method=request.method,
                    status=resp.status_code,
                    ms=round(elapsed * 1000, 2),
                )
            )
        )
        return resp

    async def authorize(ns: Space, authorization: str | None = Header(None)) -> None:
        key = cfg.namespace_keys.get(ns) if cfg.namespace_keys else cfg.api_key
        if key is None and not cfg.namespace_keys:
            return
        if key is None or not hmac.compare_digest(
            (authorization or "").encode(), ("Bearer " + key.get_secret_value()).encode()
        ):
            raise Fault(401, "Invalid credentials")

    async def connection() -> AsyncIterator[AsyncConnection]:
        async with snapshot(app.state.db) as c:
            yield c

    router = APIRouter(prefix="/v1/{ns}", dependencies=[Depends(authorize)])

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> dict[str, str]:
        try:
            async with asyncio.timeout(4):
                async with app.state.db.connect() as c:
                    await c.execute(text("SELECT 1 FROM spaces LIMIT 1"))
                if app.state.cache.redis:
                    await app.state.cache.redis.ping()
        except Exception as exc:
            raise Fault(503, "Dependency unavailable") from exc
        if cfg.production:
            return {"status": "ready"}
        return {"status": "ready", "embedding": cfg.version, "inference": "local"}

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @router.post("/documents")
    async def index(ns: Space, body: Document) -> Indexed:
        return await ingest(app.state.db, ns, body, enc)

    @router.get("/documents")
    async def sources(
        ns: Space, source: str | None = None, c: AsyncConnection = Depends(connection)
    ) -> list[Indexed]:
        return await history(c, ns, source)

    @router.delete("/documents/{document_id}", status_code=204)
    async def remove(ns: Space, document_id: str) -> Response:
        await remove_source(app.state.db, ns, document_id)
        return Response(status_code=204)

    @router.post("/jobs", status_code=202)
    async def submit(ns: Space, body: Document) -> Job:
        return await worker.enqueue(app.state.db, ns, body, cfg.max_pending_jobs)

    @router.get("/jobs/{key}")
    async def status(ns: Space, key: str, c: AsyncConnection = Depends(connection)) -> Job:
        return await worker.status(c, ns, key)

    @router.post("/search")
    async def retrieve(
        ns: Space, body: Search, c: AsyncConnection = Depends(connection)
    ) -> Results:
        return await search(c, ns, body, enc)

    @router.post("/graph")
    async def network(
        ns: Space, body: GraphQuery, c: AsyncConnection = Depends(connection)
    ) -> Graph:
        seeds = None
        if body.mode == "hybrid" and body.query:
            results = await search(
                c, ns, Search(query=body.query, k=3, mode="dense", filters=body.filters), enc
            )
            seeds = {h.id for h in results.hits}
        return await graph(c, ns, body, seeds)

    @router.post("/context")
    async def context(ns: Space, body: Assemble) -> Context:
        return await asyncio.to_thread(assemble, body)

    @router.post("/infer")
    async def infer(ns: Space, body: Run) -> Answer:
        return await inference.run(app.state.db, ns, body, enc, app.state.cache)

    @router.post("/conversations/forget", status_code=204)
    async def forget_conversation(ns: Space, body: ForgetConversation) -> None:
        await conversations.forget(app.state.db, ns, body.conversation_id)

    @router.post("/memory")
    async def remember(ns: Space, body: Fact) -> Memory:
        return await memory.save(app.state.db, ns, body, enc)

    @router.post("/memory/search")
    async def recall(
        ns: Space, body: Recall, c: AsyncConnection = Depends(connection)
    ) -> list[Memory]:
        return await memory.recall(c, ns, body, enc)

    @router.post("/memory/consolidate")
    async def summarize(ns: Space, body: Consolidate) -> Memory:
        return await memory.consolidate(app.state.db, ns, body, enc)

    @router.get("/memory/{key}")
    async def read(ns: Space, key: str, c: AsyncConnection = Depends(connection)) -> Memory:
        return await memory.read(c, ns, key)

    @router.put("/memory/{key}")
    async def update(ns: Space, key: str, body: Change) -> Memory:
        return await memory.save(
            app.state.db,
            ns,
            Fact.model_validate(body.model_dump(exclude={"expected_version"})),
            enc,
            key,
            body.expected_version,
        )

    @router.delete("/memory/{key}", status_code=204)
    async def delete(ns: Space, key: str, version: int) -> Response:
        await memory.forget(app.state.db, ns, key, version)
        return Response(status_code=204)

    app.include_router(router)
    return app
