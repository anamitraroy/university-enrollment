"""Landing-zone ingestion and the plain-language (LLM) features.

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-30

  etl.ingestions        one row per workbook version that arrived in the landing zone (Blob Storage):
                        where it came from, its state, and the load batch it produced. Unique per
                        (blob, ETag), so a repeated blob-created event can't load a file twice.
  ai.interactions       every question asked and summary generated: who, what, which tools the model
                        used, the answer, tokens and latency (for transparency and cost tracking)
  summary columns       a generated plain-English summary on forecast runs and load batches
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE etl.ingestions (
        ingestion_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        blob_name      text        NOT NULL,
        etag           text        NOT NULL,
        size_bytes     bigint,
        file_sha256    char(64),
        status         text        NOT NULL DEFAULT 'queued'
                       CHECK (status IN ('queued', 'loading', 'succeeded', 'failed', 'invalid', 'duplicate')),
        trigger        text        NOT NULL CHECK (trigger IN ('upload', 'event', 'scan')),
        uploaded_by    bigint REFERENCES auth.users ON DELETE SET NULL,
        original_name  text,
        load_batch_id  bigint REFERENCES etl.load_batch ON DELETE SET NULL,
        forecast_run_id bigint REFERENCES analytics.forecast_run ON DELETE SET NULL,
        attempts       integer     NOT NULL DEFAULT 0,
        error          text,
        received_at    timestamptz NOT NULL DEFAULT now(),
        started_at     timestamptz,
        finished_at    timestamptz,
        UNIQUE (blob_name, etag)
    )
    """,
    "CREATE INDEX ix_ingestions_received ON etl.ingestions (received_at DESC)",
    "CREATE SCHEMA ai",
    """
    CREATE TABLE ai.interactions (
        interaction_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        kind              text        NOT NULL CHECK (kind IN ('question', 'forecast_summary', 'load_summary')),
        user_id           bigint REFERENCES auth.users ON DELETE SET NULL,
        question          text,
        answer            text,
        tools             jsonb       NOT NULL DEFAULT '[]'::jsonb,
        status            text        NOT NULL CHECK (status IN ('answered', 'failed')),
        error             text,
        model             text,
        prompt_tokens     integer,
        completion_tokens integer,
        latency_ms        integer,
        request_id        text,
        created_at        timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX ix_ai_interactions_user ON ai.interactions (user_id, created_at DESC)",
    "CREATE INDEX ix_ai_interactions_time ON ai.interactions (created_at DESC)",
    "ALTER TABLE analytics.forecast_run ADD COLUMN summary text, ADD COLUMN summary_at timestamptz",
    "ALTER TABLE etl.load_batch ADD COLUMN summary text, ADD COLUMN summary_at timestamptz",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE etl.load_batch DROP COLUMN summary, DROP COLUMN summary_at")
    op.execute("ALTER TABLE analytics.forecast_run DROP COLUMN summary, DROP COLUMN summary_at")
    op.execute("DROP SCHEMA ai CASCADE")
    op.execute("DROP TABLE etl.ingestions")
