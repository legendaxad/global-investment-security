"""Password reset tokens: how they are stored (SHA-256 hash) and the link that carries them.

Kept apart from app.services.password_reset so that the worker (which sends the "Forgot
password?" links) doesn't import app.core.security: that module computes an Argon2 dummy hash
(64 MiB) at import, and the worker's health check imports the worker settings every 60 s.
"""

import hashlib

from app.core.config import settings


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset_link(token: str, site_url: str | None = None) -> str:
    return f"{(site_url or settings.SITE_URL).rstrip('/')}/reset-password#token={token}"
