"""Authentication endpoints, API keys, user administration, and the guards every other route depends on.

Two ways to authenticate:
  * Browser session: cookie -> session lookup (hash of the token) -> user still active? -> for
    POST/PATCH the X-CSRF-Token header must match the session's token.
  * API key (scripts, notebooks, BI tools): `Authorization: Bearer eik_...` -> key lookup (hash) ->
    not revoked or expired, owner still active? -> read-only keys may only GET. No CSRF token: a
    browser never attaches this header on its own, so there is no cross-site request to forge.
Then for both: must the password be changed first? -> role check (admin-only routes).

Managing keys, users and the audit log needs a browser session: a leaked key can't create more
keys or change accounts.
"""

import hmac
import json
from dataclasses import dataclass
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Connection

from app.api.schemas import (
    ApiKeyOut,
    AuditEntry,
    ChangePasswordRequest,
    CreateApiKeyRequest,
    CreatedApiKey,
    CreateUserRequest,
    LoginRequest,
    Me,
    ResetPasswordRequest,
    UpdateUserRequest,
    UserOut,
    WhoAmI,
)
from app.auth import api_keys
from app.auth import service as auth
from app.core.config import get_settings
from app.core.errors import AppError
from app.db import get_connection

Db = Annotated[Connection, Depends(get_connection)]
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "X-CSRF-Token"
# Declares the scheme in the OpenAPI document (the "Authorize" button in /api/docs); checking is ours.
bearer = HTTPBearer(auto_error=False, scheme_name="API key",
                    description="An API key from Account → API keys, e.g. `eik_AbCd2345_…`")
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@dataclass(frozen=True)
class CurrentUser:
    user_id: int
    email: str
    full_name: str
    role: str
    must_change_password: bool
    session_id: int | None = None
    csrf_token: str | None = None
    api_key_id: int | None = None
    api_key_prefix: str | None = None
    scope: Literal["read", "write"] = "write"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def via_api_key(self) -> bool:
        return self.api_key_id is not None


def request_context(request: Request, user: CurrentUser | None = None) -> auth.Context:
    return auth.Context(user_id=user.user_id if user else None, email=user.email if user else None,
                        ip=request.client.host if request.client else None,
                        request_id=getattr(request.state, "request_id", None))


def _identify(request: Request, user_id: int, api_key_prefix: str | None) -> None:
    """Attach the caller to this request's log lines. Lines logged later in this request (by the route)
    get it from the context; the access-log line, written by the middleware after the response, reads
    it from request.state, because context set inside a dependency doesn't flow back to the middleware."""
    request.state.user_id, request.state.api_key = user_id, api_key_prefix
    structlog.contextvars.bind_contextvars(user_id=user_id, **({"api_key": api_key_prefix} if api_key_prefix else {}))


def _from_session(request: Request, conn: Connection) -> CurrentUser:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    session = auth.resolve_session(conn, token, settings) if token else None
    if session is None:
        raise AppError(401, "unauthenticated", "Please sign in.")
    if request.method not in SAFE_METHODS:
        supplied = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(supplied, session["csrf_token"]):
            raise AppError(403, "csrf_failed", "Security token missing or invalid. Reload the page and try again.")
    _identify(request, session["user_id"], None)
    return CurrentUser(user_id=session["user_id"], email=session["email"], full_name=session["full_name"],
                       role=session["role"], must_change_password=session["must_change_password"],
                       session_id=session["session_id"], csrf_token=session["csrf_token"])


def _from_api_key(request: Request, conn: Connection, credentials: HTTPAuthorizationCredentials | None) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(401, "invalid_api_key", "Send the API key as: Authorization: Bearer <key>.")
    ip = request.client.host if request.client else None
    key = api_keys.resolve(conn, credentials.credentials, ip)
    if key is None:
        raise AppError(401, "invalid_api_key", "The API key is invalid, expired or revoked.")
    if request.method not in SAFE_METHODS and key["scope"] != "write":
        raise AppError(403, "insufficient_scope", "This API key is read-only; create a key with write scope.")
    _identify(request, key["user_id"], key["prefix"])
    return CurrentUser(user_id=key["user_id"], email=key["email"], full_name=key["full_name"], role=key["role"],
                       must_change_password=key["must_change_password"], api_key_id=key["api_key_id"],
                       api_key_prefix=key["prefix"], scope=key["scope"])


def authenticate(request: Request, conn: Db, credentials: Bearer) -> CurrentUser:
    """A browser session or an API key, whichever the request carries (an Authorization header wins)."""
    if "authorization" in request.headers:
        return _from_api_key(request, conn, credentials)
    return _from_session(request, conn)


def current_session(request: Request, conn: Db) -> CurrentUser:
    """Browser sessions only: signing out, passwords, API keys, users and the audit log."""
    if "authorization" in request.headers:
        raise AppError(403, "session_required", "This needs a signed-in browser session; API keys can't use it.")
    return _from_session(request, conn)


def _current_password(user: CurrentUser) -> CurrentUser:
    if user.must_change_password:
        raise AppError(403, "password_change_required", "Change your password to continue.")
    return user


def require_user(user: Annotated[CurrentUser, Depends(authenticate)]) -> CurrentUser:
    return _current_password(user)


def require_admin(user: Annotated[CurrentUser, Depends(require_user)]) -> CurrentUser:
    if not user.is_admin:
        raise AppError(403, "forbidden", "Only administrators can do this.")
    return user


def require_session_user(user: Annotated[CurrentUser, Depends(current_session)]) -> CurrentUser:
    return _current_password(user)


def require_admin_session(user: Annotated[CurrentUser, Depends(require_session_user)]) -> CurrentUser:
    if not user.is_admin:
        raise AppError(403, "forbidden", "Only administrators can do this.")
    return user


Session = Annotated[CurrentUser, Depends(current_session)]           # session, even before a password change
User = Annotated[CurrentUser, Depends(require_user)]                  # session or API key
Admin = Annotated[CurrentUser, Depends(require_admin)]                # session or API key, admin role
SessionUser = Annotated[CurrentUser, Depends(require_session_user)]   # session only
AdminSession = Annotated[CurrentUser, Depends(require_admin_session)]  # session only, admin role


def _policy_error(exc: auth.PasswordPolicyError) -> AppError:
    return AppError(422, "weak_password", f"Password {'; '.join(exc.problems)}.", exc.problems)


def _me(conn: Connection, user_id: int, csrf: str | None) -> Me:
    user = next(u for u in auth.list_users(conn) if u["user_id"] == user_id)
    return Me(user=UserOut(**user), csrf_token=csrf or "")


# ---------------------------------------------------------------- /auth

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=Me, summary="Sign in; sets an HttpOnly session cookie")
def login(body: LoginRequest, request: Request, response: Response, conn: Db) -> Me:
    settings = get_settings()
    ctx = request_context(request)
    try:
        user = auth.authenticate(conn, body.email, body.password, settings, ctx)
    except auth.AuthError:
        # One message for every failure: no hint whether the email exists, is locked or disabled.
        raise AppError(401, "invalid_credentials", "Email or password is incorrect, or the account is locked. "
                       "Try again in a few minutes or contact an administrator.") from None
    token, csrf, _ = auth.create_session(conn, user["user_id"], settings, ctx.ip, request.headers.get("user-agent"))
    response.set_cookie(settings.session_cookie_name, token, max_age=settings.session_absolute_hours * 3600,
                        httponly=True, secure=settings.session_cookie_secure, samesite="strict", path="/")
    _identify(request, user["user_id"], None)
    return _me(conn, user["user_id"], csrf)


@router.post("/logout", status_code=204, summary="End this session")
def logout(request: Request, response: Response, user: Session, conn: Db) -> Response:
    assert user.session_id is not None  # current_session only returns browser sessions
    auth.revoke_session(conn, user.session_id, request_context(request, user))
    response.delete_cookie(get_settings().session_cookie_name, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=Me, summary="The signed-in user and the CSRF token for this session")
def me(user: Session, conn: Db) -> Me:
    return _me(conn, user.user_id, user.csrf_token)


@router.post("/change-password", response_model=Me, summary="Change your password (ends your other sessions)")
def change_password(body: ChangePasswordRequest, request: Request, user: Session, conn: Db) -> Me:
    try:
        assert user.session_id is not None
        auth.change_password(conn, user.user_id, user.session_id, body.current_password, body.new_password,
                             request_context(request, user))
    except auth.AuthError:
        raise AppError(422, "wrong_password", "Current password is incorrect.") from None
    except auth.PasswordPolicyError as exc:
        raise _policy_error(exc) from None
    return _me(conn, user.user_id, user.csrf_token)


# ---------------------------------------------------------------- /users (admin)

users_router = APIRouter(prefix="/api/v1/users", tags=["users"])


@users_router.get("", response_model=list[UserOut])
def list_users(_: AdminSession, conn: Db) -> list[dict]:
    return auth.list_users(conn)


@users_router.post("", response_model=UserOut, status_code=201,
                   summary="Create a user with a temporary password (changed at first login)")
def create_user(body: CreateUserRequest, request: Request, admin: AdminSession, conn: Db) -> dict:
    try:
        created = auth.create_user(conn, body.email, body.full_name, body.role, body.password,
                                   request_context(request, admin))
    except auth.PasswordPolicyError as exc:
        raise _policy_error(exc) from None
    except auth.UserExistsError as exc:
        raise AppError(409, "user_exists", str(exc)) from None
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None
    return created


@users_router.patch("/{user_id}", response_model=UserOut, summary="Change role, name, or activate/deactivate")
def update_user(user_id: int, body: UpdateUserRequest, request: Request, admin: AdminSession, conn: Db) -> dict:
    try:
        return auth.update_user(conn, user_id, request_context(request, admin), role=body.role,
                                is_active=body.is_active, full_name=body.full_name)
    except auth.UserUpdateError as exc:
        raise AppError(409, "not_allowed", str(exc)) from None
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None


@users_router.post("/{user_id}/reset-password", response_model=UserOut,
                   summary="Set a temporary password, unlock the account and end the user's sessions")
def reset_password(user_id: int, body: ResetPasswordRequest, request: Request, admin: AdminSession,
                   conn: Db) -> dict:
    try:
        return auth.reset_password(conn, user_id, body.password, request_context(request, admin))
    except auth.PasswordPolicyError as exc:
        raise _policy_error(exc) from None


audit_router = APIRouter(prefix="/api/v1/audit", tags=["users"])


@audit_router.get("", response_model=list[AuditEntry], summary="Security log: sign-ins, user changes, data access")
def audit_log(_: AdminSession, conn: Db, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict]:
    rows = auth.list_audit(conn, limit)
    for r in rows:
        if isinstance(r["detail"], str):  # some drivers return jsonb as text
            r["detail"] = json.loads(r["detail"])
    return rows


@router.get("/whoami", response_model=WhoAmI, summary="Who this request is authenticated as (session or API key)")
def whoami(user: User, conn: Db) -> WhoAmI:
    me = _me(conn, user.user_id, None)
    return WhoAmI(user=me.user, auth="api_key" if user.via_api_key else "session",
                  api_key_prefix=user.api_key_prefix, scope=user.scope)


# ---------------------------------------------------------------- /api-keys (browser session only)

keys_router = APIRouter(prefix="/api/v1/api-keys", tags=["api keys"])


@keys_router.get("", response_model=list[ApiKeyOut],
                 summary="Your API keys (admins: all=true for everyone's), newest first")
def list_api_keys(user: SessionUser, conn: Db,
                  everyone: Annotated[bool, Query(alias="all")] = False) -> list[dict]:
    if everyone and not user.is_admin:
        raise AppError(403, "forbidden", "Only administrators can list other users' keys.")
    return api_keys.list_keys(conn, None if everyone else user.user_id)


@keys_router.post("", response_model=CreatedApiKey, status_code=201,
                  summary="Create an API key. The key is in this response only; store it now.")
def create_api_key(body: CreateApiKeyRequest, request: Request, user: SessionUser, conn: Db) -> dict:
    try:
        key, row = api_keys.create(conn, user.user_id, body.name, body.scope, body.expires_in_days,
                                   request_context(request, user))
    except api_keys.ApiKeyError as exc:
        raise AppError(409, "too_many_keys", str(exc)) from None
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None
    return {"key": key, "api_key": row}


@keys_router.post("/{api_key_id}/revoke", response_model=ApiKeyOut,
                  summary="Revoke a key at once (yours; admins: anyone's)")
def revoke_api_key(api_key_id: int, request: Request, user: SessionUser, conn: Db) -> dict:
    return api_keys.revoke(conn, api_key_id, user.user_id, user.is_admin, request_context(request, user))
