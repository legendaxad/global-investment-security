"""Helper for writing audit log rows."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import AuditEvent, AuditLog


async def write_audit(
    db: AsyncSession,
    event: AuditEvent,
    *,
    user_id: uuid.UUID | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit row to the session (the caller commits). Never pass passwords or tokens."""
    log = AuditLog(
        event=event,
        user_id=user_id,
        ip=ip,
        user_agent=user_agent[:255] if user_agent else None,
        details=details,
    )
    db.add(log)
    return log
