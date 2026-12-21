from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import event, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from .config import Settings
from .schema_v1 import spaces


def uid() -> str:
    return uuid4().hex


def migrate() -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    command.upgrade(cfg, "head")


def database(cfg: Settings) -> AsyncEngine:
    if cfg.database_url.startswith("postgresql"):
        try:
            import pgvector.sqlalchemy  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("Install the cluster extra") from exc
    engine = create_async_engine(
        cfg.database_url,
        pool_pre_ping=True,
        hide_parameters=True,
        **(
            {
                "connect_args": {"command_timeout": cfg.request_timeout, "timeout": 10},
                "pool_timeout": 10,
            }
            if cfg.database_url.startswith("postgresql")
            else {}
        ),
    )
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def setup(conn: Any, _: Any) -> None:
            conn.isolation_level = None
            for stmt in (
                "PRAGMA busy_timeout=15000",
                "PRAGMA foreign_keys=ON",
                "PRAGMA journal_mode=WAL",
            ):
                conn.execute(stmt)

        @event.listens_for(engine.sync_engine, "begin")
        def begin(conn: Any) -> None:
            conn.exec_driver_sql("BEGIN")

    return engine


@asynccontextmanager
async def lifespan_db(cfg: Settings) -> AsyncIterator[AsyncEngine]:
    engine = database(cfg)
    try:
        async with engine.connect() as conn:
            if await conn.scalar(text("SELECT version_num FROM alembic_version")) != "0002":
                raise RuntimeError("Run rift migrate before starting")
        yield engine
    finally:
        await engine.dispose()


async def revision(c: AsyncConnection, ns: str) -> int:
    return int(await c.scalar(select(spaces.c.revision).where(spaces.c.ns == ns)) or 0)


async def lock_space(c: AsyncConnection, ns: str) -> int:
    # Serialize writers even when the namespace does not exist yet.
    insert = pg_insert if c.dialect.name == "postgresql" else sqlite_insert
    await c.execute(insert(spaces).values(ns=ns, revision=0).on_conflict_do_nothing())
    return int(
        await c.scalar(select(spaces.c.revision).where(spaces.c.ns == ns).with_for_update()) or 0
    )


async def bump(c: AsyncConnection, ns: str) -> int:
    return int(
        (
            await c.execute(
                update(spaces)
                .where(spaces.c.ns == ns)
                .values(revision=spaces.c.revision + 1)
                .returning(spaces.c.revision)
            )
        ).scalar_one()
    )


@asynccontextmanager
async def snapshot(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    async with engine.connect() as c:
        if c.dialect.name == "postgresql":
            await c.execution_options(isolation_level="REPEATABLE READ")
        async with c.begin():
            yield c
