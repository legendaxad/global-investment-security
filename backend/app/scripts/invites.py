"""Admin: create, list and revoke single-use invite codes (REGISTRATION_MODE=invite).

Run from backend/ (or, in production, through scripts/invite.sh, which runs it in the
backend container):

    python -m app.scripts.invites create [--count N] [--days D | --no-expiry] [--note TEXT]
    python -m app.scripts.invites list [--all]
    python -m app.scripts.invites revoke ID_PREFIX

A code is printed ONCE, when it is created: only its hash is stored, so it can't be shown
again. Send each code to one person; it works for one registration. A sign-up link with the
code filled in is printed too (https://<DOMAIN>/register?invite=CODE) when SITE_URL is set.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Coroutine
from typing import Any

from sqlalchemy import select

from app.core.config import settings


async def _create(count: int, days: int | None, note: str | None) -> int:
    from app.core.database import SessionLocal
    from app.services import invites

    try:
        async with SessionLocal() as db:
            created = await invites.create(db, count=count, days=days, note=note)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    site = os.environ.get("SITE_URL", "").rstrip("/")
    expiry = f"expires in {days} days" if days else "never expires"
    print(f"Created {len(created)} invite(s), each single-use, {expiry}. Copy them now: they are not shown again.")
    for invite, code in created:
        link = f"  {site}/register?invite={code}" if site else ""
        print(f"{code}  id={str(invite.id)[:8]}{link}")
    if settings.registration_mode != "invite":
        print(f"note: REGISTRATION_MODE is {settings.registration_mode}, so invite codes are not checked right now.")
    return 0


async def _list(show_all: bool) -> int:
    from app.core.database import SessionLocal
    from app.models.user import InviteCode
    from app.services import invites

    async with SessionLocal() as db:
        rows = list(await db.scalars(select(InviteCode).order_by(InviteCode.created_at)))
    shown = [i for i in rows if show_all or invites.status(i) == "unused"]
    print(f"registration mode: {settings.registration_mode}; {len(shown)} of {len(rows)} invite(s) shown"
          + ("" if show_all else " (unused only; --all for every one)"))
    for i in shown:
        expires = i.expires_at.strftime("%Y-%m-%d") if i.expires_at else "never"
        used = f" used={i.used_at:%Y-%m-%d}" if i.used_at else ""
        print(f"id={str(i.id)[:8]}  {invites.status(i):8}  created={i.created_at:%Y-%m-%d}  expires={expires}{used}"
              f"  note={i.note or '-'}")
    return 0


async def _revoke(id_prefix: str) -> int:
    from app.core.database import SessionLocal
    from app.services import invites

    try:
        async with SessionLocal() as db:
            invite = await invites.revoke(db, id_prefix)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Revoked invite id={str(invite.id)[:8]}")
    return 0


def _run(coro: Coroutine[Any, Any, int]) -> int:
    """Run one command, then close the database pool (avoids warnings at exit)."""

    async def wrapper() -> int:
        from app.core.database import engine

        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(wrapper())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.scripts.invites", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="create new invite codes")
    create.add_argument("--count", type=int, default=1, help="how many (1-100, default 1)")
    expiry = create.add_mutually_exclusive_group()
    expiry.add_argument("--days", type=int, default=14, help="valid for this many days (1-365, default 14)")
    expiry.add_argument("--no-expiry", action="store_true", help="never expires")
    create.add_argument("--note", help="a reminder for you, max 100 characters (no personal data)")
    listing = sub.add_parser("list", help="list invites (never their codes)")
    listing.add_argument("--all", action="store_true", help="include used, revoked and expired ones")
    revoke = sub.add_parser("revoke", help="revoke an unused invite")
    revoke.add_argument("id_prefix", help="the first characters of its id, as `list` shows")
    args = parser.parse_args(argv)

    if args.command == "create":
        return _run(_create(args.count, None if args.no_expiry else args.days, args.note))
    if args.command == "list":
        return _run(_list(args.all))
    return _run(_revoke(args.id_prefix))


if __name__ == "__main__":
    sys.exit(main())
