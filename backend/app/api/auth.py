"""Authentication endpoints, user administration, and the guards every other route depends on.

Request flow for a protected route:
  cookie -> session lookup (hash of the token) -> user still active? -> for POST/PATCH/DELETE the
  X-CSRF-Token header must match the session's token -> must the password be changed first? ->
  role check (admin-only routes).
"""

import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from app.auth import service as auth
from app.core.config import get_settings
from app.core.errors import AppError
from app.db import get_connection

Db = Annotated[Connection, Depends(get_connection)]
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "X-CSRF-Token"


@dataclass(frozen=True)
class CurrentUser:
    user_id: int
    email: str
    full_name: str
    role: str
    must_change_password: bool
    session_id: int
    csrf_token: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def request_context(request: Request, user: CurrentUser | None = None) -> auth.Context:
    return auth.Context(user_id=user.user_id if user else None, email=user.email if user else None,
                        ip=request.client.host if request.client else None,
                        request_id=getattr(request.state, "request_id", None))


def current_session(request: Request, conn: Db) -> CurrentUser:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    session = auth.resolve_session(conn, token, settings) if token else None
    if session is None:
        raise AppError(401, "unauthenticated", "Please sign in.")
    if request.method not in SAFE_METHODS:
        supplied = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(supplied, session["csrf_token"]):
            raise AppError(403, "csrf_failed", "Security token missing or invalid. Reload the page and try again.")
    structlog.contextvars.bind_contextvars(user_id=session["user_id"])
    return CurrentUser(user_id=session["user_id"], email=session["email"], full_name=session["full_name"],
                       role=session["role"], must_change_password=session["must_change_password"],
                       session_id=session["session_id"], csrf_token=session["csrf_token"])


def require_user(user: Annotated[CurrentUser, Depends(current_session)]) -> CurrentUser:
    if user.must_change_password:
        raise AppError(403, "password_change_required", "Change your password to continue.")
    return user


def require_admin(user: Annotated[CurrentUser, Depends(require_user)]) -> CurrentUser:
    if not user.is_admin:
        raise AppError(403, "forbidden", "Only administrators can do this.")
    return user


Session = Annotated[CurrentUser, Depends(current_session)]
User = Annotated[CurrentUser, Depends(require_user)]
Admin = Annotated[CurrentUser, Depends(require_admin)]


# ---------------------------------------------------------------- schemas

class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class UserOut(BaseModel):
    user_id: int
    email: str
    full_name: str
    role: Literal["admin", "analyst"]
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime
    is_locked: bool = False


class Me(BaseModel):
    user: UserOut
    csrf_token: str


class CreateUserRequest(BaseModel):
    email: str = Field(max_length=254)
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["admin", "analyst"]
    password: str = Field(max_length=256, description="Temporary password; the user must change it at first login")


class UpdateUserRequest(BaseModel):
    role: Literal["admin", "analyst"] | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=120)


class ResetPasswordRequest(BaseModel):
    password: str = Field(max_length=256)


class AuditEntry(BaseModel):
    audit_id: int
    at: datetime
    user_id: int | None
    email: str | None
    action: str
    detail: dict
    ip: str | None
    request_id: str | None


def _policy_error(exc: auth.PasswordPolicyError) -> AppError:
    return AppError(422, "weak_password", f"Password {'; '.join(exc.problems)}.", exc.problems)


def _me(conn: Connection, user_id: int, csrf: str) -> Me:
    user = next(u for u in auth.list_users(conn) if u["user_id"] == user_id)
    return Me(user=UserOut(**user), csrf_token=csrf)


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
    structlog.contextvars.bind_contextvars(user_id=user["user_id"])
    return _me(conn, user["user_id"], csrf)


@router.post("/logout", status_code=204, summary="End this session")
def logout(request: Request, response: Response, user: Session, conn: Db) -> Response:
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
def list_users(_: Admin, conn: Db) -> list[dict]:
    return auth.list_users(conn)


@users_router.post("", response_model=UserOut, status_code=201,
                   summary="Create a user with a temporary password (changed at first login)")
def create_user(body: CreateUserRequest, request: Request, admin: Admin, conn: Db) -> dict:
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
def update_user(user_id: int, body: UpdateUserRequest, request: Request, admin: Admin, conn: Db) -> dict:
    try:
        return auth.update_user(conn, user_id, request_context(request, admin), role=body.role,
                                is_active=body.is_active, full_name=body.full_name)
    except auth.UserUpdateError as exc:
        raise AppError(409, "not_allowed", str(exc)) from None
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None


@users_router.post("/{user_id}/reset-password", response_model=UserOut,
                   summary="Set a temporary password, unlock the account and end the user's sessions")
def reset_password(user_id: int, body: ResetPasswordRequest, request: Request, admin: Admin, conn: Db) -> dict:
    try:
        return auth.reset_password(conn, user_id, body.password, request_context(request, admin))
    except auth.PasswordPolicyError as exc:
        raise _policy_error(exc) from None


audit_router = APIRouter(prefix="/api/v1/audit", tags=["users"])


@audit_router.get("", response_model=list[AuditEntry], summary="Security log: sign-ins, user changes, data access")
def audit_log(_: Admin, conn: Db, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict]:
    rows = auth.list_audit(conn, limit)
    for r in rows:
        if isinstance(r["detail"], str):  # some drivers return jsonb as text
            r["detail"] = json.loads(r["detail"])
    return rows
