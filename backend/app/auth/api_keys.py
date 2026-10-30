"""API keys: long-lived credentials for scripts, sent as `Authorization: Bearer eik_<prefix>_<secret>`.

  * 32 random bytes of secret; only the SHA-256 of the whole key is stored, the key is shown once.
  * The prefix (`eik_` + 8 characters) is stored in clear so a key can be recognized in lists, logs
    and rate limits without revealing it.
  * Scopes: 'read' allows GET only; 'write' also allows the actions the owner's role allows.
  * Every key expires (1 to 365 days). Revoking it, deactivating its owner, or an admin resetting the
    owner's password ends it at once. A key's owner must still be active and have a current password.
  * Keys can't manage keys, users or the audit log: those need an interactive session.
"""

import re
import secrets
from typing import Any, Literal

from sqlalchemy import Connection, text

from app.auth.service import USER_COLS, Context, audit, token_sha256
from app.core.errors import NotFoundError

Scope = Literal["read", "write"]
KEY_PATTERN = re.compile(r"^(eik_[A-Za-z0-9]{8})_[A-Za-z0-9_-]{43}$")
MAX_KEYS_PER_USER = 20
MAX_DAYS = 365
KEY_COLS = """k.api_key_id, k.user_id, u.email AS owner_email, k.name, k.prefix, k.scope, k.created_at,
              k.expires_at, k.last_used_at, k.last_used_ip, k.revoked_at, k.revoked_reason,
              (k.revoked_at IS NULL AND k.expires_at > now()) AS is_active"""


class ApiKeyError(Exception):
    """A request that can't be done (limit reached, not allowed)."""


def generate() -> tuple[str, str]:
    """Returns (key, prefix). The secret part is 43 url-safe characters (32 bytes)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    prefix = "eik_" + "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{prefix}_{secrets.token_urlsafe(32)}", prefix


def prefix_of(key: str) -> str | None:
    """The prefix of a well-formed key, else None (malformed keys are rejected before any lookup)."""
    m = KEY_PATTERN.match(key)
    return m.group(1) if m else None


def create(conn: Connection, user_id: int, name: str, scope: Scope, expires_in_days: int,
           ctx: Context) -> tuple[str, dict[str, Any]]:
    """Returns (the key, shown once; its row)."""
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("name must be 1 to 80 characters")
    if not 1 <= expires_in_days <= MAX_DAYS:
        raise ValueError(f"expires_in_days must be between 1 and {MAX_DAYS}")
    active = int(conn.execute(text(
        "SELECT count(*) FROM auth.api_keys WHERE user_id = :u AND revoked_at IS NULL AND expires_at > now()"),
        {"u": user_id}).scalar_one())
    if active >= MAX_KEYS_PER_USER:
        raise ApiKeyError(f"at most {MAX_KEYS_PER_USER} active keys per user; revoke one first")
    key, prefix = generate()
    key_id = int(conn.execute(text("""
        INSERT INTO auth.api_keys (user_id, name, prefix, key_sha256, scope, expires_at)
        VALUES (:u, :name, :prefix, :h, :scope, now() + make_interval(days => :days))
        RETURNING api_key_id"""),
        {"u": user_id, "name": name, "prefix": prefix, "h": token_sha256(key), "scope": scope,
         "days": expires_in_days}).scalar_one())
    audit(conn, "api_key.created", ctx, {"api_key_id": key_id, "prefix": prefix, "name": name, "scope": scope,
                                         "expires_in_days": expires_in_days})
    conn.commit()
    return key, get(conn, key_id)


def get(conn: Connection, key_id: int) -> dict[str, Any]:
    row = conn.execute(text(f"SELECT {KEY_COLS} FROM auth.api_keys k JOIN auth.users u ON u.user_id = k.user_id "
                            "WHERE k.api_key_id = :id"), {"id": key_id}).mappings().first()
    if row is None:
        raise NotFoundError("API key", key_id)
    return dict(row)


def list_keys(conn: Connection, user_id: int | None) -> list[dict[str, Any]]:
    """A user's keys, or everyone's (user_id=None, for admins). Newest first; revoked and expired included."""
    rows = conn.execute(text(f"""
        SELECT {KEY_COLS} FROM auth.api_keys k JOIN auth.users u ON u.user_id = k.user_id
        WHERE CAST(:u AS bigint) IS NULL OR k.user_id = :u
        ORDER BY k.created_at DESC, k.api_key_id DESC LIMIT 500"""), {"u": user_id}).mappings().all()
    return [dict(r) for r in rows]


def revoke(conn: Connection, key_id: int, actor_id: int, actor_is_admin: bool, ctx: Context) -> dict[str, Any]:
    key = get(conn, key_id)
    if key["user_id"] != actor_id and not actor_is_admin:
        raise NotFoundError("API key", key_id)   # don't reveal other users' keys
    if key["revoked_at"] is None:
        conn.execute(text("UPDATE auth.api_keys SET revoked_at = now(), revoked_reason = :r WHERE api_key_id = :id"),
                     {"id": key_id, "r": "revoked by owner" if key["user_id"] == actor_id else "revoked by admin"})
        audit(conn, "api_key.revoked", ctx, {"api_key_id": key_id, "prefix": key["prefix"],
                                             "owner_user_id": key["user_id"]})
        conn.commit()
    return get(conn, key_id)


def resolve(conn: Connection, key: str, ip: str | None) -> dict[str, Any] | None:
    """The live key and its owner, or None (malformed, unknown, revoked, expired, owner deactivated)."""
    if prefix_of(key) is None:
        return None
    row = conn.execute(text(f"""
        SELECT k.api_key_id, k.prefix, k.scope,
               (k.last_used_at IS NULL OR k.last_used_at < now() - interval '1 minute') AS stale, {USER_COLS}
        FROM auth.api_keys k JOIN auth.users u ON u.user_id = k.user_id
        WHERE k.key_sha256 = :h AND k.revoked_at IS NULL AND k.expires_at > now() AND u.is_active"""),
        {"h": token_sha256(key)}).mappings().first()
    if row is None:
        return None
    if row["stale"]:  # usage is recorded at most once a minute per key
        conn.execute(text("UPDATE auth.api_keys SET last_used_at = now(), last_used_ip = :ip WHERE api_key_id = :id"),
                     {"id": row["api_key_id"], "ip": ip})
        conn.commit()
    return dict(row)
