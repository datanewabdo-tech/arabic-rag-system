"""Table structural quality (merged headers, year order, fused values).

A table whose text was extracted is not automatically a correct table: merged
header cells, out-of-order years and collapsed rows survive extraction. These
columns let the SQL path exclude structurally unreliable tables instead of
aggregating misaligned values.

Revision ID: 5d2c9a7b41e0
Revises: ec50184cca23
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "5d2c9a7b41e0"
down_revision = "ec50184cca23"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the structure score and flags to the table registry."""
    op.add_column("tables", sa.Column("structure_score", sa.Float(), nullable=True))
    op.add_column(
        "tables",
        sa.Column("structure_flags", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Drop the structure score and flags."""
    op.drop_column("tables", "structure_flags")
    op.drop_column("tables", "structure_score")
