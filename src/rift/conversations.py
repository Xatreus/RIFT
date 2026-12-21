"""Versioned, opt-in inference history. Never index a chat as a namespace fact."""

import hashlib
import json
import re
import time
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from .config import Settings
from .contracts import Fault, Piece, Run
from .db import lock_space, uid
from .schema_v2 import chats


@dataclass(frozen=True)
class Conversation:
    version: int = 0
    turns: tuple[tuple[str, str], ...] = ()
    expires: float | None = None
    references: tuple[list[str], ...] = ()

    def query(self, question: str) -> str:
        follow_up = re.compile(
            r"(?i)\b(it|its|they|their|them|this|these|those|that|same|previous|above)\b"
            r"|^(and |what about |how about |tell me more|why\b|elaborate\b)",
        )
        if self.turns and follow_up.search(question):
            # Keep the original subject through several short follow-ups.
            topic = next(
                (q for q, _ in reversed(self.turns) if not follow_up.search(q)),
                self.turns[-1][0],
            )
            return (question + " " + topic[:300])[:2000].strip()
        return question

    def pieces(self) -> list[Piece]:
        return [
            Piece(
                category="history",
                source="prior exchange",
                text=json.dumps({"question": question, "answer": answer}, ensure_ascii=False),
                importance=0.2 + 0.2 * i,
            )
            for i, (question, answer) in enumerate(self.turns)
        ]


def scope(q: Run) -> str:
    policy = [q.filters, q.system, q.graph, q.memory]
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


async def read(c: AsyncConnection, ns: str, q: Run) -> Conversation:
    if not q.conversation_id:
        return Conversation()
    row = (
        await c.execute(
            select(chats).where(
                chats.c.ns == ns,
                chats.c.id == q.conversation_id,
                chats.c.scope == scope(q),
                chats.c.expires > time.time(),
            )
        )
    ).first()
    if not row:
        raise Fault(404, "Conversation not found")
    return Conversation(
        row.version, tuple((a, b) for a, b in row.turns), row.expires, tuple(row.references)
    )


async def append(
    engine: AsyncEngine,
    ns: str,
    rev: int,
    cfg: Settings,
    q: Run,
    chat: Conversation,
    answer: str,
    expiry: float | None,
    references: set[str],
) -> str:
    key = q.conversation_id or uid()
    dependencies = (*chat.references[-3:], sorted(references))
    turns = (*chat.turns[-3:], (q.query[:600], answer[:900]))
    async with engine.begin() as c:
        if await lock_space(c, ns) != rev:
            raise Fault(409, "Sources changed during inference. Retry the question.")
        now = time.time()
        await c.execute(delete(chats).where(chats.c.ns == ns, chats.c.expires <= now))
        if expiry is not None and expiry <= now:
            raise Fault(409, "Memory expired during inference")
        if q.conversation_id:
            # The expiry is absolute so a later turn cannot extend a recalled fact's lifetime.
            stmt = (
                update(chats)
                .where(
                    chats.c.ns == ns,
                    chats.c.id == key,
                    chats.c.version == chat.version,
                )
                .values(turns=turns, references=dependencies, version=chat.version + 1)
            )
            if expiry is not None:
                stmt = stmt.values(expires=expiry)
            if not await c.scalar(stmt.returning(chats.c.id)):
                raise Fault(409, "Conversation changed during inference")
        else:
            count = await c.scalar(select(func.count()).select_from(chats).where(chats.c.ns == ns))
            if (count or 0) >= cfg.memory_quota:
                raise Fault(409, "Conversation quota reached")
            await c.execute(
                chats.insert().values(
                    ns=ns,
                    id=key,
                    scope=scope(q),
                    turns=turns,
                    references=dependencies,
                    version=1,
                    expires=min(now + cfg.working_ttl, expiry)
                    if expiry is not None
                    else now + cfg.working_ttl,
                )
            )
    return key


async def forget(engine: AsyncEngine, ns: str, key: str) -> None:
    async with engine.begin() as c:
        await lock_space(c, ns)
        removed = delete(chats).where(chats.c.ns == ns, chats.c.id == key)
        if not await c.scalar(removed.returning(chats.c.id)):
            raise Fault(404, "Conversation not found")


async def invalidate(c: AsyncConnection, ns: str, reference: str) -> None:
    """Called under the namespace writer lock, within the source deletion transaction."""
    rows = await c.execute(select(chats.c.id, chats.c.references).where(chats.c.ns == ns))
    affected = [row.id for row in rows if any(reference in refs for refs in row.references)]
    if affected:
        await c.execute(delete(chats).where(chats.c.ns == ns, chats.c.id.in_(affected)))
