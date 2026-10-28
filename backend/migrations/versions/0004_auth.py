"""Authentication: users, server-side sessions and a security audit log.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-28

Sessions are server-side: the browser holds a random token in an HttpOnly cookie, the database
holds only its SHA-256. Logging out, deactivating a user or changing a password revokes sessions
immediately, which a stateless token cannot do.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UPGRADE = [
    "CREATE SCHEMA auth",
    """
    CREATE TABLE auth.users (
        user_id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        email                 text        NOT NULL CHECK (email = lower(email) AND position('@' in email) > 1),
        full_name             text        NOT NULL CHECK (length(trim(full_name)) > 0),
        role                  text        NOT NULL CHECK (role IN ('admin', 'analyst')),
        password_hash         text        NOT NULL,
        is_active             boolean     NOT NULL DEFAULT true,
        must_change_password  boolean     NOT NULL DEFAULT true,
        failed_login_count    integer     NOT NULL DEFAULT 0,
        locked_until          timestamptz,
        last_login_at         timestamptz,
        password_changed_at   timestamptz NOT NULL DEFAULT now(),
        created_at            timestamptz NOT NULL DEFAULT now(),
        updated_at            timestamptz NOT NULL DEFAULT now(),
        created_by            bigint REFERENCES auth.users
    )
    """,
    "CREATE UNIQUE INDEX ux_users_email ON auth.users (email)",
    """
    CREATE TABLE auth.sessions (
        session_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        token_sha256  char(64)    NOT NULL UNIQUE,
        user_id       bigint      NOT NULL REFERENCES auth.users ON DELETE CASCADE,
        csrf_token    text        NOT NULL,
        created_at    timestamptz NOT NULL DEFAULT now(),
        last_seen_at  timestamptz NOT NULL DEFAULT now(),
        expires_at    timestamptz NOT NULL,
        revoked_at    timestamptz,
        ip            text,
        user_agent    text
    )
    """,
    "CREATE INDEX ix_sessions_user ON auth.sessions (user_id) WHERE revoked_at IS NULL",
    "CREATE INDEX ix_sessions_expires ON auth.sessions (expires_at)",
    """
    CREATE TABLE auth.audit_log (
        audit_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        at          timestamptz NOT NULL DEFAULT now(),
        user_id     bigint REFERENCES auth.users ON DELETE SET NULL,
        email       text,
        action      text        NOT NULL,
        detail      jsonb       NOT NULL DEFAULT '{}'::jsonb,
        ip          text,
        request_id  text
    )
    """,
    "CREATE INDEX ix_audit_at ON auth.audit_log (at DESC)",
    "CREATE INDEX ix_audit_user ON auth.audit_log (user_id, at DESC)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS auth CASCADE")
