"""Findings that are for review rather than data errors.

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-31

  etl.dq_issue.severity  adds 'info': a flagged finding that describes who takes a course (a student from
                         another college, or at another level of study) rather than a value that looks wrong
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE etl.dq_issue DROP CONSTRAINT dq_issue_severity_check")
    op.execute("ALTER TABLE etl.dq_issue ADD CONSTRAINT dq_issue_severity_check "
               "CHECK (severity IN ('error', 'warning', 'info'))")


def downgrade() -> None:
    op.execute("DELETE FROM etl.dq_issue WHERE severity = 'info'")
    op.execute("ALTER TABLE etl.dq_issue DROP CONSTRAINT dq_issue_severity_check")
    op.execute("ALTER TABLE etl.dq_issue ADD CONSTRAINT dq_issue_severity_check "
               "CHECK (severity IN ('error', 'warning'))")
