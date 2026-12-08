"""Superadmin management, on the server only (there is no API for any of this).

    python -m app.scripts.admin promote --email you@example.com [--replace]
    python -m app.scripts.admin demote
    python -m app.scripts.admin set-password            # asks twice; never on the command line
    python -m app.scripts.admin show

In production: scripts/admin.sh <command> (runs this in the backend container).

* Exactly one superadmin at most: `promote` refuses while another account has the role, unless
  --replace (that account becomes a normal user and loses its admin password).
* The admin password is separate from the login password: at least 16 characters, never the
  same as the login password, stored as an Argon2id hash. /admin also needs 2FA on the account.
* `set-password --stdin` reads it from standard input (one line) for automation, e.g. tests.
Every change is written to the audit log.
"""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable, Coroutine
from typing import Any

from app.core.config import settings


async def _promote(email: str, replace: bool) -> int:
    from app.core.database import SessionLocal
    from app.services import admin_auth

    async with SessionLocal() as db:
        try:
            user, replaced = await admin_auth.promote(db, email, replace=replace)
        except admin_auth.AdminSetupError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        two_fa = user.is_2fa_enabled
    if replaced is not None:
        print(f"{replaced.email} is no longer the superadmin.")
    print(f"{user.email} is now the superadmin.")
    if not two_fa:
        print("next: turn on 2FA for this account (Settings -> Two-factor authentication); /admin requires it.")
    print("next: scripts/admin.sh set-password (the separate admin password for /admin).")
    return 0


async def _demote() -> int:
    from app.core.database import SessionLocal
    from app.services import admin_auth

    async with SessionLocal() as db:
        try:
            user = await admin_auth.demote(db)
        except admin_auth.AdminSetupError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    print(f"{user.email} is no longer the superadmin; there is no superadmin now.")
    return 0


def _read_password(from_stdin: bool) -> str | None:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("New admin password (at least 16 characters, not your login password): ")
    second = getpass.getpass("Again: ")
    if first != second:
        print("error: the two passwords are different", file=sys.stderr)
        return None
    return first


async def _set_password(password: str) -> int:
    from app.core.database import SessionLocal
    from app.services import admin_auth

    async with SessionLocal() as db:
        try:
            user = await admin_auth.set_admin_password(db, password)
        except admin_auth.AdminSetupError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    print(f"Admin password set for {user.email}. Open admin sessions were ended.")
    return 0


async def _show() -> int:
    from app.core.database import SessionLocal
    from app.models.user import AdminCredential
    from app.services import admin_auth

    async with SessionLocal() as db:
        user = await admin_auth.get_superadmin(db)
        if user is None:
            print("no superadmin. Make one: scripts/admin.sh promote --email you@example.com")
            return 0
        has_password = await db.get(AdminCredential, user.id) is not None
    print(f"superadmin: {user.email}")
    print(f"  2FA: {'on' if user.is_2fa_enabled else 'OFF (required for /admin)'}")
    print(f"  admin password: {'set' if has_password else 'NOT SET (scripts/admin.sh set-password)'}")
    print(f"  Telegram: {'linked' if user.telegram_id else 'not linked (no admin alerts or bot commands)'}")
    print(f"  bot unlock: {settings.ADMIN_BOT_UNLOCK}")
    return 0


def _run(make: Callable[[], Coroutine[Any, Any, int]]) -> int:
    async def wrapper() -> int:
        from app.core.database import engine

        try:
            return await make()
        finally:
            await engine.dispose()

    return asyncio.run(wrapper())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.scripts.admin", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    promote = sub.add_parser("promote", help="make an account THE superadmin")
    promote.add_argument("--email", required=True)
    promote.add_argument("--replace", action="store_true", help="hand the role over from the current superadmin")
    sub.add_parser("demote", help="remove the superadmin role (nobody has it afterwards)")
    password = sub.add_parser("set-password", help="set the separate admin password for /admin")
    password.add_argument("--stdin", action="store_true", help="read it from standard input instead of asking")
    sub.add_parser("show", help="who is the superadmin and what is set up")
    args = parser.parse_args(argv)

    if args.command == "promote":
        return _run(lambda: _promote(args.email, args.replace))
    if args.command == "demote":
        return _run(_demote)
    if args.command == "set-password":
        value = _read_password(args.stdin)
        if value is None:
            return 2
        return _run(lambda: _set_password(value))
    return _run(_show)


if __name__ == "__main__":
    sys.exit(main())
