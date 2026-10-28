"""Outbox delivery bookkeeping.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-28

  max_attempts        attempts allowed before the row is marked failed (a manual retry raises it)
  locked_until        lease held by the worker that claimed the row; an expired lease means the
                      worker died mid-delivery and the row may be claimed again
  delivered_at        when the external system confirmed receipt
  external_reference  the external system's id for what we sent (e.g. the SIS plan reference)
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE integration.outbox "
               "ADD COLUMN max_attempts integer NOT NULL DEFAULT 6 CHECK (max_attempts >= 1), "
               "ADD COLUMN locked_until timestamptz, "
               "ADD COLUMN delivered_at timestamptz, "
               "ADD COLUMN external_reference text")
    op.execute("CREATE INDEX ix_outbox_lease ON integration.outbox (locked_until) WHERE status = 'in_flight'")
    op.execute("CREATE INDEX ix_outbox_aggregate ON integration.outbox (aggregate_type, aggregate_id)")
    op.execute("CREATE INDEX ix_events_outbox ON integration.events (outbox_id) WHERE outbox_id IS NOT NULL")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS integration.ix_events_outbox")
    op.execute("DROP INDEX IF EXISTS integration.ix_outbox_aggregate")
    op.execute("DROP INDEX IF EXISTS integration.ix_outbox_lease")
    op.execute("ALTER TABLE integration.outbox DROP COLUMN external_reference, DROP COLUMN delivered_at, "
               "DROP COLUMN locked_until, DROP COLUMN max_attempts")
