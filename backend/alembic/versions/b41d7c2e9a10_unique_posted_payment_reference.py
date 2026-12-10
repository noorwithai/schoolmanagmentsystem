"""unique posted payment reference

A bank / wallet / cheque transaction reference may back only one posted payment per
campus. Enforced by a partial unique index so concurrent submissions cannot both succeed.
Reversed payments and cash are excluded. Additive only: no data is modified.

Revision ID: b41d7c2e9a10
Revises: 9828e16ebfdc
Create Date: 2026-12-09
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b41d7c2e9a10"
down_revision = "9828e16ebfdc"
branch_labels = None
depends_on = None

WHERE = "status = 'posted' AND reference IS NOT NULL AND method <> 'cash'"


def upgrade() -> None:
    conn = op.get_bind()
    dupes = conn.execute(sa.text(
        f"SELECT campus_id, method, reference FROM fee_payments WHERE {WHERE} "
        "GROUP BY campus_id, method, reference HAVING COUNT(*) > 1")).fetchall()
    if dupes:
        raise RuntimeError(
            "Cannot add the unique payment-reference rule: these references are posted more "
            f"than once and must be reviewed (reverse the wrong receipt) first: {dupes[:20]}")
    op.create_index("uq_fee_payments_posted_reference", "fee_payments",
                    ["campus_id", "method", "reference"], unique=True,
                    postgresql_where=sa.text(WHERE), sqlite_where=sa.text(WHERE))


def downgrade() -> None:
    op.drop_index("uq_fee_payments_posted_reference", table_name="fee_payments")
