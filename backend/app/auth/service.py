"""Users, sessions and the security audit log. Each public function is one unit of work and commits.

Security properties
  * Passwords: scrypt (see passwords.py); a dummy hash is checked for unknown or disabled
    accounts, so response time doesn't reveal which emails exist.
  * Lockout: after `login_max_failures` consecutive failures the account locks for
    `login_lockout_minutes`. Every login failure returns the same generic error to the caller;
    the real reason goes to the audit log only.
  * Sessions: a 256-bit random token in the cookie, only its SHA-256 in the database. Expiry is
    idle (sliding) and absolute. A per-session CSRF token is required on every state-changing request.
  * Revocation: logout, deactivation, password change and password reset revoke sessions at once.
    Deactivation and an admin's password reset also revoke the user's API keys (api_keys.py).
"""

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from app.auth.passwords import dummy_hash, hash_password, needs_rehash, password_problems, verify_password
from app.core.config import Settings
from app.core.errors import NotFoundError

ROLES = ("admin", "analyst")
USER_COLS = """u.user_id, u.email, u.full_name, u.role, u.is_active, u.must_change_password,
               u.failed_login_count, u.locked_until, u.last_login_at, u.created_at, u.updated_at"""
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """Authentication failed. `reason` is for the audit log only, never for the client."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class PasswordPolicyError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("password " + "; ".join(problems))
        self.problems = problems


class UserExistsError(ValueError):
    pass


class UserUpdateError(ValueError):
    pass


@dataclass(frozen=True)
class Context:
    """Who is acting and from where, for the audit log."""
    user_id: int | None = None
    email: str | None = None
    ip: str | None = None
    request_id: str | None = None


def token_sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(email: str) -> str:
    value = (email or "").strip().lower()
    if len(value) > 254 or not _EMAIL.match(value):
        raise ValueError("enter a valid email address")
    return value


def audit(conn: Connection, action: str, ctx: Context, detail: dict | None = None,
          user_id: int | None = None, email: str | None = None) -> None:
    conn.execute(text("""
        INSERT INTO auth.audit_log (user_id, email, action, detail, ip, request_id)
        VALUES (:uid, :email, :action, CAST(:detail AS jsonb), :ip, :rid)"""),
        {"uid": user_id if user_id is not None else ctx.user_id, "email": email or ctx.email, "action": action,
         "detail": json.dumps(detail or {}, default=str), "ip": ctx.ip, "rid": ctx.request_id})


def _user(conn: Connection, user_id: int) -> dict[str, Any]:
    row = conn.execute(text(f"SELECT {USER_COLS} FROM auth.users u WHERE u.user_id = :id"),
                       {"id": user_id}).mappings().first()
    if row is None:
        raise NotFoundError("user", user_id)
    return dict(row)


# ---------------------------------------------------------------- users

def create_user(conn: Connection, email: str, full_name: str, role: str, password: str, ctx: Context,
                must_change_password: bool = True) -> dict[str, Any]:
    email = normalize_email(email)
    full_name = (full_name or "").strip()
    if not full_name:
        raise ValueError("full name is required")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    if problems := password_problems(password, email):
        raise PasswordPolicyError(problems)
    if conn.execute(text("SELECT 1 FROM auth.users WHERE email = :e"), {"e": email}).first():
        raise UserExistsError(f"a user with email {email} already exists")
    user_id = conn.execute(text("""
        INSERT INTO auth.users (email, full_name, role, password_hash, must_change_password, created_by)
        VALUES (:email, :name, :role, :hash, :must, :by) RETURNING user_id"""),
        {"email": email, "name": full_name, "role": role, "hash": hash_password(password),
         "must": must_change_password, "by": ctx.user_id}).scalar_one()
    audit(conn, "user.created", ctx, {"target_user_id": user_id, "target_email": email, "role": role})
    conn.commit()
    return _user(conn, int(user_id))


def list_users(conn: Connection) -> list[dict[str, Any]]:
    rows = conn.execute(text(f"""
        SELECT {USER_COLS}, (u.locked_until IS NOT NULL AND u.locked_until > now()) AS is_locked
        FROM auth.users u ORDER BY u.is_active DESC, lower(u.full_name)""")).mappings().all()
    return [dict(r) for r in rows]


def count_users(conn: Connection) -> int:
    return int(conn.execute(text("SELECT count(*) FROM auth.users")).scalar_one())


def update_user(conn: Connection, user_id: int, ctx: Context, role: str | None = None,
                is_active: bool | None = None, full_name: str | None = None) -> dict[str, Any]:
    target = _user(conn, user_id)
    if role is not None and role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    loses_admin = target["role"] == "admin" and target["is_active"] and (
        (role is not None and role != "admin") or is_active is False)
    if loses_admin:
        if user_id == ctx.user_id:
            raise UserUpdateError("you cannot remove your own admin access")
        others = conn.execute(text("SELECT count(*) FROM auth.users WHERE role = 'admin' AND is_active "
                                   "AND user_id <> :id"), {"id": user_id}).scalar_one()
        if int(others) == 0:
            raise UserUpdateError("at least one active admin must remain")

    changes: dict[str, Any] = {}
    if role is not None and role != target["role"]:
        changes["role"] = role
    if is_active is not None and is_active != target["is_active"]:
        changes["is_active"] = is_active
    if full_name is not None and full_name.strip() and full_name.strip() != target["full_name"]:
        changes["full_name"] = full_name.strip()
    if not changes:
        return target

    sets = ", ".join(f"{k} = :{k}" for k in changes)
    conn.execute(text(f"UPDATE auth.users SET {sets}, updated_at = now() WHERE user_id = :id"),
                 {**changes, "id": user_id})
    if changes.get("is_active") is False:
        _revoke_user_sessions(conn, user_id, reason="deactivated")
        _revoke_user_api_keys(conn, user_id, reason="owner deactivated")
    audit(conn, "user.updated", ctx, {"target_user_id": user_id, "target_email": target["email"],
                                      "changes": changes})
    conn.commit()
    return _user(conn, user_id)


def reset_password(conn: Connection, user_id: int, new_password: str, ctx: Context) -> dict[str, Any]:
    """Admin sets a temporary password: the user must change it at next login; their sessions end."""
    return set_password(conn, user_id, new_password, ctx, temporary=True)


def set_password(conn: Connection, user_id: int, new_password: str, ctx: Context, temporary: bool) -> dict[str, Any]:
    """Set a password, unlock the account and end the user's sessions.

    temporary=False (no forced change) is only reachable from the server-side CLI, for automated test
    accounts; every web path sets temporary passwords.
    """
    target = _user(conn, user_id)
    if problems := password_problems(new_password, target["email"]):
        raise PasswordPolicyError(problems)
    conn.execute(text("""
        UPDATE auth.users SET password_hash = :hash, must_change_password = :temporary, failed_login_count = 0,
               locked_until = NULL, password_changed_at = now(), updated_at = now()
        WHERE user_id = :id"""), {"hash": hash_password(new_password), "temporary": temporary, "id": user_id})
    _revoke_user_sessions(conn, user_id, reason="password_reset")
    _revoke_user_api_keys(conn, user_id, reason="owner's password reset by an admin")
    audit(conn, "user.password_reset", ctx,
          {"target_user_id": user_id, "target_email": target["email"], "temporary": temporary})
    conn.commit()
    return _user(conn, user_id)


def change_password(conn: Connection, user_id: int, session_id: int, current: str, new: str,
                    ctx: Context) -> None:
    row = conn.execute(text("SELECT email, password_hash FROM auth.users WHERE user_id = :id FOR UPDATE"),
                       {"id": user_id}).mappings().first()
    if row is None or not verify_password(current, row["password_hash"]):
        audit(conn, "password.change_failed", ctx, {"reason": "wrong current password"})
        conn.commit()
        raise AuthError("wrong current password")
    problems = password_problems(new, row["email"])
    if verify_password(new, row["password_hash"]):
        problems.append("must differ from the current password")
    if problems:
        conn.rollback()
        raise PasswordPolicyError(problems)
    conn.execute(text("""
        UPDATE auth.users SET password_hash = :hash, must_change_password = false, password_changed_at = now(),
               updated_at = now() WHERE user_id = :id"""), {"hash": hash_password(new), "id": user_id})
    _revoke_user_sessions(conn, user_id, reason="password_changed", keep_session_id=session_id)
    audit(conn, "password.changed", ctx)
    conn.commit()


# ---------------------------------------------------------------- login and sessions

def authenticate(conn: Connection, email: str, password: str, settings: Settings, ctx: Context) -> dict[str, Any]:
    try:
        email = normalize_email(email)
    except ValueError:
        verify_password(password, dummy_hash())
        raise AuthError("malformed email") from None

    row = conn.execute(text(f"""
        SELECT {USER_COLS}, u.password_hash,
               (u.locked_until IS NOT NULL AND u.locked_until > now()) AS is_locked,
               (u.locked_until IS NOT NULL AND u.locked_until <= now()) AS lock_expired
        FROM auth.users u WHERE u.email = :email FOR UPDATE"""), {"email": email}).mappings().first()

    def fail(reason: str, user_id: int | None = None, **detail: Any) -> AuthError:
        audit(conn, "login.failed", ctx, {"reason": reason, **detail}, user_id=user_id, email=email)
        conn.commit()
        return AuthError(reason)

    if row is None:
        verify_password(password, dummy_hash())
        raise fail("unknown email")
    if not row["is_active"]:
        verify_password(password, dummy_hash())
        raise fail("account deactivated", row["user_id"])
    if row["is_locked"]:
        verify_password(password, dummy_hash())
        raise fail("account locked", row["user_id"], locked_until=row["locked_until"])

    if not verify_password(password, row["password_hash"]):
        failures = 1 if row["lock_expired"] else int(row["failed_login_count"]) + 1
        lock = failures >= settings.login_max_failures
        conn.execute(text("""
            UPDATE auth.users SET failed_login_count = :n,
                   locked_until = CASE WHEN :lock THEN now() + make_interval(mins => :mins) ELSE NULL END
            WHERE user_id = :id"""), {"n": failures, "lock": lock, "mins": settings.login_lockout_minutes,
                                      "id": row["user_id"]})
        if lock:
            audit(conn, "account.locked", ctx, {"failures": failures, "minutes": settings.login_lockout_minutes},
                  user_id=row["user_id"], email=email)
        raise fail("wrong password", row["user_id"], failures=failures)

    new_hash = hash_password(password) if needs_rehash(row["password_hash"]) else None
    conn.execute(text("""
        UPDATE auth.users SET failed_login_count = 0, locked_until = NULL, last_login_at = now(),
               password_hash = COALESCE(:hash, password_hash)
        WHERE user_id = :id"""), {"hash": new_hash, "id": row["user_id"]})
    audit(conn, "login.succeeded", ctx, user_id=row["user_id"], email=email)
    conn.commit()
    return _user(conn, int(row["user_id"]))


def create_session(conn: Connection, user_id: int, settings: Settings, ip: str | None,
                   user_agent: str | None) -> tuple[str, str, Any]:
    """Returns (token for the cookie, csrf token, expires_at). Only the token's hash is stored."""
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    expires_at = conn.execute(text("""
        INSERT INTO auth.sessions (token_sha256, user_id, csrf_token, expires_at, ip, user_agent)
        VALUES (:h, :uid, :csrf, now() + make_interval(hours => :hours), :ip, :ua)
        RETURNING expires_at"""),
        {"h": token_sha256(token), "uid": user_id, "csrf": csrf, "hours": settings.session_absolute_hours,
         "ip": ip, "ua": (user_agent or "")[:300]}).scalar_one()
    # Housekeeping: drop sessions that ended over a week ago.
    conn.execute(text("DELETE FROM auth.sessions WHERE expires_at < now() - interval '7 days'"))
    conn.commit()
    return token, csrf, expires_at


def resolve_session(conn: Connection, token: str, settings: Settings) -> dict[str, Any] | None:
    """The live session and its user, or None (unknown, revoked, expired, idle too long, user deactivated)."""
    row = conn.execute(text(f"""
        SELECT s.session_id, s.csrf_token, s.expires_at,
               (s.last_seen_at < now() - interval '1 minute') AS stale, {USER_COLS}
        FROM auth.sessions s JOIN auth.users u ON u.user_id = s.user_id
        WHERE s.token_sha256 = :h AND s.revoked_at IS NULL AND s.expires_at > now()
          AND s.last_seen_at > now() - make_interval(mins => :idle) AND u.is_active"""),
        {"h": token_sha256(token), "idle": settings.session_idle_minutes}).mappings().first()
    if row is None:
        return None
    if row["stale"]:  # sliding idle timeout, written at most once a minute per session
        conn.execute(text("UPDATE auth.sessions SET last_seen_at = now() WHERE session_id = :id"),
                     {"id": row["session_id"]})
        conn.commit()
    return dict(row)


def revoke_session(conn: Connection, session_id: int, ctx: Context) -> None:
    conn.execute(text("UPDATE auth.sessions SET revoked_at = now() WHERE session_id = :id AND revoked_at IS NULL"),
                 {"id": session_id})
    audit(conn, "logout", ctx)
    conn.commit()


def _revoke_user_sessions(conn: Connection, user_id: int, reason: str, keep_session_id: int | None = None) -> None:
    conn.execute(text("""
        UPDATE auth.sessions SET revoked_at = now()
        WHERE user_id = :uid AND revoked_at IS NULL AND (CAST(:keep AS bigint) IS NULL OR session_id <> :keep)"""),
        {"uid": user_id, "keep": keep_session_id})


def _revoke_user_api_keys(conn: Connection, user_id: int, reason: str) -> None:
    """A deactivated account, or one an admin had to reset, may be compromised: its keys end too."""
    conn.execute(text("""
        UPDATE auth.api_keys SET revoked_at = now(), revoked_reason = :r
        WHERE user_id = :uid AND revoked_at IS NULL"""), {"uid": user_id, "r": reason})


def list_audit(conn: Connection, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT audit_id, at, user_id, email, action, detail, ip, request_id
        FROM auth.audit_log ORDER BY at DESC, audit_id DESC LIMIT :limit"""), {"limit": limit}).mappings().all()
    return [dict(r) for r in rows]
