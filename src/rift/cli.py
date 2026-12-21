import argparse
import asyncio
import base64
import json
import logging
import os
import signal
from pathlib import Path
from typing import Any

import uvicorn

from . import registry, worker
from .config import Settings
from .contracts import Document, Fault, GraphQuery, Run, Search
from .db import lifespan_db, migrate
from .sdk import Client
from .vectors import Encoder


async def local(args: argparse.Namespace) -> Any:
    cfg = Settings()
    async with lifespan_db(cfg) as engine:
        match args.command:
            case "worker":
                stop = asyncio.Event()
                loop = asyncio.get_running_loop()

                def shutdown(*_: object) -> None:
                    loop.call_soon_threadsafe(stop.set)

                previous = {
                    sig: signal.signal(sig, shutdown) for sig in (signal.SIGINT, signal.SIGTERM)
                }
                try:
                    await worker.loop(engine, Encoder(cfg), stop)
                finally:
                    for sig, handler in previous.items():
                        if handler is not None:
                            signal.signal(sig, handler)
                return None
            case "train":
                return await registry.register(engine, registry.train(args.path, args.mlflow))
            case "promote":
                return await registry.activate(engine, args.digest)
            case "rollback":
                return await registry.activate(engine, None)
            case "models":
                return await registry.report(engine, args.samples)


def main() -> None:
    parser = argparse.ArgumentParser(prog="rift")
    parser.add_argument("--namespace", default=os.getenv("RIFT_NAMESPACE", "default"))
    parser.add_argument("--url", default=os.getenv("RIFT_URL", "http://127.0.0.1:8000"))
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=8000, type=int)
    for name in ("migrate", "worker", "worker-health", "rollback"):
        sub.add_parser(name)
    train = sub.add_parser("train")
    train.add_argument("path", type=Path)
    train.add_argument("--mlflow", action="store_true")
    sub.add_parser("promote").add_argument("digest")
    sub.add_parser("models").add_argument("--samples", type=Path)
    add = sub.add_parser("ingest")
    add.add_argument("path", type=Path)
    add.add_argument("--queue", action="store_true")
    for name in ("search", "graph", "infer"):
        p = sub.add_parser(name)
        p.add_argument("query")
        if name == "search":
            p.add_argument("--mode", default="hybrid")
        if name == "infer":
            p.add_argument("--remember", action="store_true")
            p.add_argument("--conversation-id")
            p.add_argument("--route", choices=("auto", "extractive", "fusion"), default="auto")
    sub.add_parser("forget-conversation").add_argument("conversation_id")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.command == "worker-health":
        raise SystemExit(0 if worker.healthy() else 1)
    if args.command == "serve":
        uvicorn.run(
            "rift.api:create_app", factory=True, host=args.host, port=args.port, access_log=False
        )
    elif args.command == "migrate":
        migrate()
    elif args.command in ("train", "models", "promote", "rollback", "worker"):
        try:
            result = asyncio.run(local(args))
            if result is not None:
                print(json.dumps(result, indent=2))
        except Fault as e:
            parser.error(e.message)
    else:
        with Client(args.url, args.namespace, os.getenv("RIFT_API_KEY")) as c:
            match args.command:
                case "ingest":
                    ext = args.path.suffix.lower().lstrip(".")
                    content = (
                        base64.b64encode(args.path.read_bytes()).decode()
                        if ext == "pdf"
                        else args.path.read_text(encoding="utf-8-sig")
                    )
                    doc = Document.model_validate(
                        dict(source=args.path.name, format=ext, content=content)
                    )
                    result = c.enqueue(doc) if args.queue else c.ingest(doc)
                case "search":
                    result = c.search(Search(query=args.query, mode=args.mode))
                case "graph":
                    result = c.graph(GraphQuery(query=args.query, mode="traverse"))
                case "infer":
                    result = c.infer(
                        Run(
                            query=args.query,
                            route=args.route,
                            remember=args.remember,
                            conversation_id=args.conversation_id,
                        )
                    )
                case "forget-conversation":
                    c.forget_conversation(args.conversation_id)
                    return
            print(result.model_dump_json(indent=2))
