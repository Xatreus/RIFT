import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from rift.config import Settings
from rift.db import database


def apply(connection: Connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run() -> None:
    engine = database(Settings())
    try:
        async with engine.connect() as conn:
            await conn.run_sync(apply)
    finally:
        await engine.dispose()


asyncio.run(run())
