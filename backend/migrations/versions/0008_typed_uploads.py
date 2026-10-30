"""Uploads of one data type (CSV or XLSX) besides full workbooks.

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-30

  etl.load_batch.scope      what a batch loaded: 'workbook' (every table, a full snapshot) or one
                            data type such as 'enrollment' (a set of changes to that table)
  etl.ingestions.data_type  the data type an uploaded file was declared as
  ix_ingestions_pending     finds older files still waiting, so files are loaded in the order received
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TYPES = ("workbook", "department", "program", "term", "student", "instructor", "course", "section",
         "enrollment", "student_activity", "integration_event")
_IN = ", ".join(f"'{t}'" for t in TYPES)


def upgrade() -> None:
    op.execute(f"""ALTER TABLE etl.load_batch ADD COLUMN scope text NOT NULL DEFAULT 'workbook'
                   CONSTRAINT load_batch_scope_check CHECK (scope IN ({_IN}))""")
    op.execute(f"""ALTER TABLE etl.ingestions ADD COLUMN data_type text NOT NULL DEFAULT 'workbook'
                   CONSTRAINT ingestions_data_type_check CHECK (data_type IN ({_IN}))""")
    op.execute("""CREATE INDEX ix_ingestions_pending ON etl.ingestions (received_at, ingestion_id)
                  WHERE status IN ('queued', 'loading')""")


def downgrade() -> None:
    op.execute("DROP INDEX etl.ix_ingestions_pending")
    op.execute("ALTER TABLE etl.ingestions DROP COLUMN data_type")
    op.execute("ALTER TABLE etl.load_batch DROP COLUMN scope")
