"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-30 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type() -> sa.JSON:
    return postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("quote_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("chat_id"),
    )

    op.create_table(
        "senders",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("first_name", sa.Text(), nullable=False),
        sa.Column("last_name", sa.Text(), nullable=True),
        sa.Column("username", sa.Text(), nullable=True),
        sa.Column("is_bot", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("opted_out", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("profile_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "chat_settings",
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("theme", sa.Text(), nullable=False, server_default="dark"),
        sa.Column("font", sa.Text(), nullable=False, server_default="Roboto"),
        sa.Column("output_mode", sa.Text(), nullable=False, server_default="sticker"),
        sa.Column("reply_chain_depth", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("media_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("quote_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["chat_id"], ["chats.chat_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("chat_id"),
    )

    op.create_table(
        "sender_profiles",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("avatar_file_id", sa.Text(), nullable=True),
        sa.Column("avatar_unique_id", sa.Text(), nullable=True),
        sa.Column("cached_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["senders.user_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "messages",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("sender_id", sa.BigInteger(), nullable=True),
        sa.Column("sender_name_override", sa.Text(), nullable=True),
        sa.Column("date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("entities", _json_type(), nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("media", _json_type(), nullable=True),
        sa.Column("reply_to_message_id", sa.BigInteger(), nullable=True),
        sa.Column("thread_id", sa.BigInteger(), nullable=True),
        sa.Column("is_command", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("seen_via_reply", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["chat_id"], ["chats.chat_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_id"], ["senders.user_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chat_id", "message_id", name="uq_messages_chat_msg"),
    )
    op.create_index("ix_messages_chat_window", "messages", ["chat_id", "date", "message_id"])
    op.create_index("ix_messages_reply_lookup", "messages", ["chat_id", "reply_to_message_id"])
    op.create_index("ix_messages_date", "messages", ["date"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.create_index(
            "ix_messages_entities_gin",
            "messages",
            ["entities"],
            postgresql_using="gin",
        )

    op.create_table(
        "quote_renders",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("anchor_message_id", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("webp", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_quote_renders_lookup",
        "quote_renders",
        ["chat_id", "anchor_message_id", "content_hash", "kind"],
    )
    op.create_index("ix_quote_renders_created", "quote_renders", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_quote_renders_created", table_name="quote_renders")
    op.drop_index("ix_quote_renders_lookup", table_name="quote_renders")
    op.drop_table("quote_renders")

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_index("ix_messages_entities_gin", table_name="messages")

    op.drop_index("ix_messages_date", table_name="messages")
    op.drop_index("ix_messages_reply_lookup", table_name="messages")
    op.drop_index("ix_messages_chat_window", table_name="messages")
    op.drop_table("messages")
    op.drop_table("sender_profiles")
    op.drop_table("chat_settings")
    op.drop_table("senders")
    op.drop_table("chats")
