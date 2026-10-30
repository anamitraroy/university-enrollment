"""Account recovery from the command line, for when no administrator can sign in.

    python -m app.auth.cli reset-password --email someone@example.edu
    python -m app.auth.cli create-admin --email someone@example.edu --name "Full Name"
    python -m app.auth.cli ensure-user --email e2e-admin@example.edu --name "E2E Admin" --role admin --ready

The password is read from a prompt (or the NEW_PASSWORD environment variable), never from the
command line, so it doesn't end up in shell history. It is temporary (the user must change it at
next sign-in) except with `ensure-user --ready`, which exists for automated end-to-end test accounts.
Every use is written to the security log.
"""

import argparse
import getpass
import os
import sys

from sqlalchemy import text

from app.auth.service import (
    Context,
    PasswordPolicyError,
    UserExistsError,
    UserUpdateError,
    create_user,
    reset_password,
    set_password,
    update_user,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db import get_engine


def _password() -> str:
    if value := os.environ.get("NEW_PASSWORD"):
        return value
    first = getpass.getpass("Temporary password: ")
    if first != getpass.getpass("Repeat: "):
        raise SystemExit("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Account recovery")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("reset-password", help="set a temporary password and unlock the account")
    r.add_argument("--email", required=True)
    c = sub.add_parser("create-admin", help="create an additional administrator")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    e = sub.add_parser("ensure-user", help="create or update a user with the given role and password (idempotent)")
    e.add_argument("--email", required=True)
    e.add_argument("--name", required=True)
    e.add_argument("--role", choices=["admin", "analyst"], required=True)
    e.add_argument("--ready", action="store_true", help="password is not temporary (automated test accounts only)")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, json=False)
    ctx = Context(email="cli")
    with get_engine().connect() as conn:
        try:
            if args.command == "reset-password":
                row = conn.execute(text("SELECT user_id FROM auth.users WHERE email = lower(:e)"),
                                   {"e": args.email.strip()}).first()
                if row is None:
                    print(f"No user with email {args.email}", file=sys.stderr)
                    return 1
                reset_password(conn, int(row[0]), _password(), ctx)
                print(f"Temporary password set for {args.email}; account unlocked, must change it at sign-in.")
            elif args.command == "create-admin":
                create_user(conn, args.email, args.name, "admin", _password(), ctx)
                print(f"Created administrator {args.email}; they must change the password at first sign-in.")
            else:
                password = _password()
                row = conn.execute(text("SELECT user_id FROM auth.users WHERE email = lower(:e)"),
                                   {"e": args.email.strip()}).first()
                if row is None:
                    create_user(conn, args.email, args.name, args.role, password, ctx,
                                must_change_password=not args.ready)
                    print(f"Created {args.role} {args.email}.")
                else:
                    update_user(conn, int(row[0]), ctx, role=args.role, is_active=True, full_name=args.name)
                    set_password(conn, int(row[0]), password, ctx, temporary=not args.ready)
                    print(f"Updated {args.role} {args.email}: password set, account active and unlocked.")
        except PasswordPolicyError as exc:
            print(f"Password {'; '.join(exc.problems)}", file=sys.stderr)
            return 1
        except (UserExistsError, UserUpdateError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
