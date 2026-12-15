"""Frozen baseline. Subsequent schema changes belong in new Alembic revisions."""

import sqlalchemy as sa
from sqlalchemy import Column as C

schema = sa.MetaData()
vector: sa.types.TypeEngine[object] = sa.JSON()
try:
    from pgvector.sqlalchemy import Vector

    vector = vector.with_variant(Vector(384), "postgresql")
except ImportError:
    pass


def identity() -> list[sa.Column[str]]:
    return [
        C("id", sa.String(32), primary_key=True),
        C("ns", sa.String(64), nullable=False, index=True),
    ]


spaces = sa.Table(
    "spaces",
    schema,
    C("ns", sa.String(64), primary_key=True),
    C("revision", sa.Integer, nullable=False),
)
docs = sa.Table(
    "documents",
    schema,
    *identity(),
    C("source", sa.String(512), nullable=False),
    C("version", sa.Integer, nullable=False),
    C("sha256", sa.String(64), nullable=False),
    C("fingerprint", sa.String(64), nullable=False),
    C("embedding", sa.Text, nullable=False),
    C("tags", sa.JSON, nullable=False),
    C("count", sa.Integer, nullable=False),
    C("revision", sa.Integer, nullable=False),
    C("active", sa.Boolean, nullable=False),
    sa.UniqueConstraint("ns", "source", "version"),
)
chunks = sa.Table(
    "chunks",
    schema,
    *identity(),
    C("doc", sa.ForeignKey("documents.id"), index=True),
    C("parent", sa.String(32)),
    C("position", sa.Integer),
    C("body", sa.Text),
    C("length", sa.Integer),
    C("vec", vector),
)
postings = sa.Table(
    "postings",
    schema,
    C("term", sa.String(128), primary_key=True),
    C("chunk", sa.ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True, index=True),
    C("tf", sa.Integer),
)
edges = sa.Table(
    "edges",
    schema,
    *identity(),
    C("chunk", sa.ForeignKey("chunks.id", ondelete="CASCADE"), index=True),
    C("start", sa.Text),
    C("end", sa.Text),
    C("relation", sa.String(128)),
    C("evidence", sa.Text),
)
mem = sa.Table(
    "memory",
    schema,
    *identity(),
    C("key", sa.String(160), nullable=False),
    C("tier", sa.String(16)),
    C("data", sa.JSON),
    C("digest", sa.String(64)),
    C("version", sa.Integer),
    C("created", sa.Float),
    C("updated", sa.Float),
    C("expires", sa.Float, index=True),
    C("vec", vector),
    C("embedding", sa.Text),
    sa.UniqueConstraint("ns", "tier", "key"),
)
jobs = sa.Table(
    "jobs",
    schema,
    *identity(),
    C("status", sa.String(16), index=True),
    C("payload", sa.JSON),
    C("created", sa.Float),
    C("lease", sa.Float),
    C("attempts", sa.Integer),
    C("result", sa.JSON),
    C("error", sa.Text),
)
models = sa.Table(
    "models",
    schema,
    C("digest", sa.String(64), primary_key=True),
    C("data", sa.JSON),
    C("created", sa.Float),
    C("state", sa.String(16)),
)
