"""API keys for programmatic access.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-29

A user creates a key for scripts, notebooks or BI tools and sends it as `Authorization: Bearer <key>`.
Like sessions, only the key's SHA-256 is stored; the key itself is shown once, at creation.

  prefix      the first characters of the key, stored in clear so a key can be recognized in lists
              and logs without revealing it
  scope       'read' (GET only) or 'write' (also the actions the owner's role allows)
  expires_at  every key expires (at most a year); revoked_at ends it early
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE auth.api_keys (
        api_key_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id       bigint      NOT NULL REFERENCES auth.users ON DELETE CASCADE,
        name          text        NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 80),
        prefix        text        NOT NULL UNIQUE,
        key_sha256    char(64)    NOT NULL UNIQUE,
        scope         text        NOT NULL CHECK (scope IN ('read', 'write')),
        created_at    timestamptz NOT NULL DEFAULT now(),
        expires_at    timestamptz NOT NULL,
        last_used_at  timestamptz,
        last_used_ip  text,
        revoked_at    timestamptz,
        revoked_reason text,
        CHECK (expires_at > created_at AND expires_at <= created_at + interval '366 days')
    )
    """,
    "CREATE INDEX ix_api_keys_user ON auth.api_keys (user_id, created_at DESC)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE auth.api_keys")
