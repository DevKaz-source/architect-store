"""Persist Telegram notification claims before the external send."""

import sqlalchemy as sa
from alembic import op

revision = "0003_notification_claim"
down_revision = "0002_reloadly_supplier"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "supplier_orders", sa.Column("notification_claimed_at", sa.DateTime(timezone=True))
    )
    op.add_column("supplier_orders", sa.Column("notification_retry_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("supplier_orders", "notification_retry_at")
    op.drop_column("supplier_orders", "notification_claimed_at")
