"""Create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD, only when there are no users yet.

    python -m app.auth.bootstrap

Runs after migrations. Idempotent: once any user exists it does nothing, so changing the .env
values later can never overwrite a real account. The admin must change the password at first login.
"""

import sys

from app.auth.service import Context, PasswordPolicyError, count_users, create_user
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db import get_engine

log = get_logger("auth")


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    with get_engine().connect() as conn:
        if count_users(conn) > 0:
            log.info("auth.bootstrap_skipped", reason="users already exist")
            return 0
        if not settings.admin_email or not settings.admin_password:
            log.warning("auth.bootstrap_skipped", reason="no users and ADMIN_EMAIL / ADMIN_PASSWORD not set")
            return 0
        try:
            user = create_user(conn, settings.admin_email, settings.admin_full_name, "admin", settings.admin_password,
                               Context(email="bootstrap"), must_change_password=True)
        except PasswordPolicyError as exc:
            log.error("auth.bootstrap_failed", reason=f"ADMIN_PASSWORD {exc}")
            print(f"ADMIN_PASSWORD in .env is not acceptable: {exc}", file=sys.stderr)
            return 1
        except ValueError as exc:
            log.error("auth.bootstrap_failed", reason=str(exc))
            print(f"ADMIN_EMAIL / ADMIN_FULL_NAME in .env is not acceptable: {exc}", file=sys.stderr)
            return 1
    log.info("auth.bootstrap_admin_created", email=user["email"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
