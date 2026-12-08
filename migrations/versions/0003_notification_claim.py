"""Persist Telegram notification claims before the external send."""

import sqlalchemy as sa
from alembic import op

revision = "0003_notification_claim"
down_revision = "0002_reloadly_supplier"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Revision 0001 bootstraps fresh databases using current model metadata.
    existing = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("supplier_orders")
    }
    for name in ("notification_claimed_at", "notification_retry_at"):
        if name not in existing:
            op.add_column("supplier_orders", sa.Column(name, sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("supplier_orders", "notification_retry_at")
    op.drop_column("supplier_orders", "notification_claimed_at")
