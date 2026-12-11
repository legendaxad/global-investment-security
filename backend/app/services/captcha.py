"""Cloudflare Turnstile: checks the token the sign-up and /request-access forms send.

The website renders the widget with TURNSTILE_SITE_KEY; the browser gets a one-time token;
the backend asks Cloudflare (siteverify) with TURNSTILE_SECRET_KEY whether it is valid, for
this action, issued on our own site. No secret key = no CAPTCHA (development); the backend
refuses to start without one when REGISTRATION_MODE=open in production (app.core.config).

Fails closed: a missing or invalid token is 400 captcha_failed, Cloudflare not answering is
503 captcha_unavailable. The token and the secret are never logged.
"""

import logging
from typing import Literal
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings, settings
from app.core.errors import AppError

logger = logging.getLogger(__name__)

Action = Literal["register", "access_request", "forgot_password"]

CAPTCHA_FAILED = "The security check failed. Please try again."
CAPTCHA_UNAVAILABLE = "The security check is not available right now. Try again in a minute."
MAX_TOKEN_LENGTH = 2048  # Cloudflare: tokens are at most 2048 characters


def enabled(cfg: Settings = settings) -> bool:
    return cfg.TURNSTILE_SECRET_KEY is not None


def _site_host(cfg: Settings) -> str | None:
    return urlsplit(cfg.SITE_URL).hostname


async def verify(
    token: str | None,
    action: Action,
    ip: str | None,
    *,
    cfg: Settings = settings,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Raise AppError unless `token` is a valid Turnstile token for `action`. No-op when off."""
    if cfg.TURNSTILE_SECRET_KEY is None:
        return
    if not token or len(token) > MAX_TOKEN_LENGTH:
        raise AppError(400, CAPTCHA_FAILED, code="captcha_failed")
    form = {"secret": cfg.TURNSTILE_SECRET_KEY.get_secret_value(), "response": token}
    if ip:
        form["remoteip"] = ip
    try:
        async with httpx.AsyncClient(timeout=cfg.TURNSTILE_TIMEOUT_SECONDS, transport=transport) as client:
            response = await client.post(cfg.TURNSTILE_VERIFY_URL, data=form)
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("turnstile siteverify failed: %s", type(exc).__name__)
        raise AppError(503, CAPTCHA_UNAVAILABLE, code="captcha_unavailable") from exc
    if not isinstance(body, dict):
        logger.warning("turnstile siteverify answered HTTP %s", response.status_code)
        raise AppError(503, CAPTCHA_UNAVAILABLE, code="captcha_unavailable")
    if body.get("success") is not True:
        codes = [str(c)[:40] for c in body.get("error-codes", [])][:5]
        logger.info("turnstile rejected a token: %s", ",".join(codes) or "no reason")
        raise AppError(400, CAPTCHA_FAILED, code="captcha_failed")
    # The token must be for this form and from our own site (not one solved elsewhere).
    if body.get("action") not in (None, "", action):
        logger.info("turnstile token for another action: %s", str(body.get("action"))[:40])
        raise AppError(400, CAPTCHA_FAILED, code="captcha_failed")
    host = _site_host(cfg)
    if host and body.get("hostname") and body["hostname"] != host and cfg.ENV == "production":
        logger.info("turnstile token from another hostname")
        raise AppError(400, CAPTCHA_FAILED, code="captcha_failed")
