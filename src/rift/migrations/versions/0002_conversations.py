from alembic import op

from rift.schema_v2 import chats

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    chats.create(op.get_bind())


def downgrade() -> None:
    chats.drop(op.get_bind())
