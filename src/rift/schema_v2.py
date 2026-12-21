"""Conversation storage is separate from searchable namespace facts."""

import sqlalchemy as sa

chats = sa.Table(
    "conversations",
    sa.MetaData(),
    sa.Column("ns", sa.String(64), primary_key=True),
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("scope", sa.String(64), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("expires", sa.Float, nullable=False),
    sa.Column("turns", sa.JSON, nullable=False),
    sa.Column("references", sa.JSON, nullable=False),
)
