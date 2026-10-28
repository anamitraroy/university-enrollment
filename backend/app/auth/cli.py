"""Account recovery from the command line, for when no administrator can sign in.

    python -m app.auth.cli reset-password --email someone@example.edu
    python -m app.auth.cli create-admin --email someone@example.edu --name "Full Name"

The password is read from a prompt (or the NEW_PASSWORD environment variable), never from the
command line, so it doesn't end up in shell history. It is temporary: the user must change it at
next sign-in. Every use is written to the security log.
"""

import argparse
import getpass
import os
import sys

from sqlalchemy import text

from app.auth.service import Context, PasswordPolicyError, UserExistsError, create_user, reset_password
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
            else:
                create_user(conn, args.email, args.name, "admin", _password(), ctx)
                print(f"Created administrator {args.email}; they must change the password at first sign-in.")
        except PasswordPolicyError as exc:
            print(f"Password {'; '.join(exc.problems)}", file=sys.stderr)
            return 1
        except (UserExistsError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
