"""Inbound sync of student activity from the LMS.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-29

  core.student_activity
    source        'dataset' (the workbook) or 'lms' (pulled by app.integration.lms_sync)
    external_id   the LMS's event id; unique per source, so a re-delivered page inserts nothing
    received_at   when the sync stored the row
    LMS rows take ids from core.lms_activity_id_seq, which starts at 1,000,000,000. The workbook's
    ids are validated to stay below that, so a reload can never overwrite a synced event.
  integration.sync_state      one row per inbound source: the cursor and the health of the last runs
  integration.inbound_rejects events the sync could not store, with the reason (one row per event)
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

LMS_ID_START = 1_000_000_000

UPGRADE = [
    f"""
    ALTER TABLE core.student_activity
        ADD COLUMN source      text NOT NULL DEFAULT 'dataset' CHECK (source IN ('dataset', 'lms')),
        ADD COLUMN external_id text,
        ADD COLUMN received_at timestamptz,
        ADD CONSTRAINT ck_activity_id_range CHECK ((source = 'lms') = (activity_id >= {LMS_ID_START})),
        ADD CONSTRAINT ck_activity_external CHECK ((source = 'lms') = (external_id IS NOT NULL))
    """,
    "CREATE UNIQUE INDEX ux_activity_external ON core.student_activity (source, external_id) "
    "WHERE external_id IS NOT NULL",
    "CREATE INDEX ix_activity_received ON core.student_activity (received_at) WHERE source = 'lms'",
    f"CREATE SEQUENCE core.lms_activity_id_seq AS integer START {LMS_ID_START} MINVALUE {LMS_ID_START} "
    "OWNED BY core.student_activity.activity_id",
    """
    CREATE TABLE integration.sync_state (
        source                text PRIMARY KEY CHECK (source IN ('lms')),
        cursor                text,
        last_attempt_at       timestamptz,
        last_success_at       timestamptz,
        last_error            text,
        consecutive_failures  integer NOT NULL DEFAULT 0,
        next_attempt_at       timestamptz NOT NULL DEFAULT now(),
        events_received       bigint  NOT NULL DEFAULT 0,
        events_rejected       bigint  NOT NULL DEFAULT 0
    )
    """,
    "INSERT INTO integration.sync_state (source) VALUES ('lms')",
    """
    CREATE TABLE integration.inbound_rejects (
        reject_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        source       text        NOT NULL,
        external_id  text        NOT NULL,
        reason       text        NOT NULL,
        payload      jsonb       NOT NULL,
        received_at  timestamptz NOT NULL DEFAULT now(),
        UNIQUE (source, external_id)
    )
    """,
    "CREATE INDEX ix_inbound_rejects_time ON integration.inbound_rejects (source, received_at DESC)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE integration.inbound_rejects")
    op.execute("DROP TABLE integration.sync_state")
    op.execute("DELETE FROM core.student_activity WHERE source = 'lms'")
    op.execute("DROP SEQUENCE core.lms_activity_id_seq")
    op.execute("DROP INDEX core.ix_activity_received")
    op.execute("DROP INDEX core.ux_activity_external")
    op.execute("ALTER TABLE core.student_activity DROP CONSTRAINT ck_activity_external, "
               "DROP CONSTRAINT ck_activity_id_range, DROP COLUMN received_at, DROP COLUMN external_id, "
               "DROP COLUMN source")
