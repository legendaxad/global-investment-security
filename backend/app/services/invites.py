"""Single-use invite codes for REGISTRATION_MODE=invite.

A code looks like K7QM-3XTA-9HWR-PZ4C: 16 characters from a 30-letter alphabet without
look-alikes (no 0/O, 1/I/L, U), about 78 bits. Only its SHA-256 hash is stored, like refresh
tokens: a database leak doesn't leak usable codes. Codes are created by the admin script
(python -m app.scripts.invites) and used up by registration, in the same transaction that
creates the user.
"""

import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import as_utc, utcnow
from app.models.user import InviteCode

ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
CODE_LENGTH = 16
GROUP = 4
_VALID = re.compile(f"^[{ALPHABET}]{{{CODE_LENGTH}}}$")


def generate_code() -> str:
    """A new random code, grouped for reading: XXXX-XXXX-XXXX-XXXX."""
    raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(raw[i : i + GROUP] for i in range(0, CODE_LENGTH, GROUP))


def normalize(code: str | None) -> str | None:
    """Upper-case, without spaces and dashes; None if it can't be a code."""
    if not code:
        return None
    value = re.sub(r"[\s-]", "", code).upper()
    return value if _VALID.fullmatch(value) else None


def hash_code(normalized: str) -> str:
    return hashlib.sha256(normalized.encode()).hexdigest()


def status(invite: InviteCode, now: datetime | None = None) -> str:
    """unused, used, revoked or expired."""
    now = now or utcnow()
    if invite.used_at is not None:
        return "used"
    if invite.revoked_at is not None:
        return "revoked"
    if invite.expires_at is not None and as_utc(invite.expires_at) <= now:
        return "expired"
    return "unused"


async def find_usable(db: AsyncSession, code: str | None) -> InviteCode | None:
    """The unused, unexpired, unrevoked invite for this code, or None."""
    normalized = normalize(code)
    if normalized is None:
        return None
    invite = await db.scalar(select(InviteCode).where(InviteCode.code_hash == hash_code(normalized)))
    if invite is None or status(invite) != "unused":
        return None
    return invite


async def claim(db: AsyncSession, invite: InviteCode, user_id: uuid.UUID) -> bool:
    """Mark the invite used by `user_id`. False if another registration used it first.

    The WHERE used_at IS NULL makes this atomic: of two concurrent registrations with the same
    code, the second UPDATE waits for the first transaction and then matches no row.
    """
    result = await db.execute(
        update(InviteCode)
        .where(InviteCode.id == invite.id, InviteCode.used_at.is_(None), InviteCode.revoked_at.is_(None))
        .values(used_at=utcnow(), used_by_user_id=user_id)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1  # type: ignore[attr-defined]


async def create(
    db: AsyncSession, count: int = 1, days: int | None = 14, note: str | None = None,
    created_by: uuid.UUID | None = None, commit: bool = True,
) -> list[tuple[InviteCode, str]]:
    """Create `count` invites; returns them with their plain codes (shown once, never stored)."""
    if not 1 <= count <= 100:
        raise ValueError("count must be between 1 and 100")
    if days is not None and not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")
    if note is not None and len(note) > 100:
        raise ValueError("note must be at most 100 characters")
    expires_at = utcnow() + timedelta(days=days) if days is not None else None
    created: list[tuple[InviteCode, str]] = []
    for _ in range(count):
        code = generate_code()
        invite = InviteCode(
            code_hash=hash_code(normalize(code) or ""), code_prefix=code[:GROUP], note=note, expires_at=expires_at,
            created_by_user_id=created_by,
        )
        db.add(invite)
        created.append((invite, code))
    if commit:
        await db.commit()
    else:
        await db.flush()
    return created


def signup_link(code: str, site_url: str) -> str:
    """https://<site>/register?invite=CODE: the sign-up form with the code filled in."""
    return f"{site_url.rstrip('/')}/register?invite={code}"


async def revoke(db: AsyncSession, id_prefix: str) -> InviteCode:
    """Revoke the one unused invite whose id starts with `id_prefix` (at least 6 characters)."""
    prefix = id_prefix.strip().lower()
    if len(prefix) < 6:
        raise ValueError("give at least the first 6 characters of the id")
    matches = [i for i in await db.scalars(select(InviteCode)) if str(i.id).startswith(prefix)]
    if len(matches) != 1:
        raise ValueError(f"{len(matches)} invites match that id")
    invite = matches[0]
    if status(invite) != "unused":
        raise ValueError(f"that invite is already {status(invite)}")
    invite.revoked_at = utcnow()
    await db.commit()
    return invite
