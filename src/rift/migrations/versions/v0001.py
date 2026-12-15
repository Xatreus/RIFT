from alembic import op

from rift.schema_v1 import schema

revision = "0001"
down_revision = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    schema.create_all(bind)
    if bind.dialect.name == "postgresql":
        op.execute("CREATE INDEX chunk_cosine ON chunks USING hnsw (vec vector_cosine_ops)")


def downgrade() -> None:
    schema.drop_all(op.get_bind())
