"""add processing_sticker_file_id to chat_settings

Revision ID: 0002_processing_sticker
Revises: 0001_initial
Create Date: 2026-12-30 18:05:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_processing_sticker"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "chat_settings",
        sa.Column("processing_sticker_file_id", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chat_settings", "processing_sticker_file_id")
