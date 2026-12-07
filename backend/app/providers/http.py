"""Shared HTTP plumbing for providers: limiter, retries, error mapping and safe logging."""

import asyncio
import logging
import re
from typing import Any

import httpx

from app.core.provider_limiter import ProviderLimiter
from app.providers.errors import ProviderError, ProviderRateLimited, SymbolNotFound

logger = logging.getLogger("app.providers")

TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0)

# Query parameters that may carry credentials; their values are always masked in logs.
_SECRET_PARAMS = re.compile(
    r"(?i)\b(apikey|api_key|token|access_token|authorization|signature|sig)=([^&\s\"']+)"
)

# Telegram Bot API URLs carry the token in the path: /bot<id>:<secret>/sendMessage
_BOT_TOKEN_PATH = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


def _mask(text: str) -> str:
    return _BOT_TOKEN_PATH.sub("bot***", _SECRET_PARAMS.sub(r"\1=***", text))


class RedactingFilter(logging.Filter):
    """Masks credential-like query parameters and bot tokens in log records
    (httpx logs full request URLs at INFO)."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _mask(message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).addFilter(RedactingFilter())

# One AsyncClient per provider, shared by all requests in this process.
_clients: dict[str, httpx.AsyncClient] = {}


def get_http_client(name: str, base_url: str) -> httpx.AsyncClient:
    """Return the shared AsyncClient for a provider, creating it on first use."""
    client = _clients.get(name)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(base_url=base_url, timeout=TIMEOUT)
        _clients[name] = client
    return client


async def close_http_clients() -> None:
    """Close every shared client (app shutdown, test teardown)."""
    for client in list(_clients.values()):
        await client.aclose()
    _clients.clear()


def redact(text: str, *secrets: str | None) -> str:
    """Remove API keys from a string before it is logged."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return _mask(text)


class ProviderHttp:
    """Makes rate-limited, retried GET requests to one provider."""

    def __init__(
        self,
        name: str,
        client: httpx.AsyncClient,
        limiter: ProviderLimiter,
        *,
        auth_headers: dict[str, str],
        redirect_hosts: tuple[str, ...] = (),
        secret: str,
        max_wait: float,
        retries: int = 2,
        backoff: float = 0.5,
    ) -> None:
        self.name = name
        self.client = client
        self.limiter = limiter
        self.auth_headers = auth_headers
        self.secret = secret
        self.max_wait = max_wait
        self.retries = retries
        self.backoff = backoff
        # Domains (and their subdomains) a 3xx may point to. Empty: redirects are errors.
        self.redirect_hosts = redirect_hosts

    def _safe(self, value: object) -> str:
        return redact(str(value), self.secret)

    async def get_json(self, path: str, params: dict[str, Any] | None = None, *, symbol: str = "") -> Any:
        """GET path and return the decoded JSON.

        Retries only on timeouts, network errors and 5xx. 429 -> ProviderRateLimited,
        404 -> SymbolNotFound, any other 4xx -> ProviderError, all without retrying.
        Each attempt takes a limiter slot, because each attempt counts against the quota.
        """
        attempt = 0
        while True:
            await self.limiter.acquire(self.name, self.max_wait)
            try:
                response = await self.client.get(path, params=params, headers=self.auth_headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                failure = f"{type(exc).__name__}: {self._safe(exc)}"
            else:
                url = self._safe(response.request.url)
                status = response.status_code
                if 300 <= status < 400:
                    return await self._follow_redirect(response, url)
                if status < 400:
                    logger.debug("%s GET %s -> %s", self.name, url, status)
                    try:
                        return response.json()
                    except ValueError as exc:
                        logger.warning("%s GET %s returned invalid JSON", self.name, url)
                        raise ProviderError(self.name, "invalid JSON") from exc
                if status == 429:
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                    logger.warning("%s GET %s -> 429 (rate limited by provider)", self.name, url)
                    raise ProviderRateLimited(self.name, retry_after)
                if status == 404 and symbol:
                    raise SymbolNotFound(symbol)
                if status < 500:
                    # The response body is not logged: it could echo request details.
                    logger.warning("%s GET %s -> %s", self.name, url, status)
                    raise ProviderError(self.name, f"HTTP {status}")
                failure = f"HTTP {status}"

            if attempt >= self.retries:
                logger.warning("%s GET %s failed after %d attempts: %s", self.name, self._safe(path), attempt + 1, failure)
                raise ProviderError(self.name, failure)
            delay = self.backoff * (2**attempt)
            logger.info("%s GET %s failed (%s); retrying in %.1fs", self.name, self._safe(path), failure, delay)
            attempt += 1
            await asyncio.sleep(delay)


    def _redirect_allowed(self, location: httpx.URL) -> bool:
        host = (location.host or "").lower()
        return location.scheme == "https" and any(
            host == allowed or host.endswith("." + allowed) for allowed in self.redirect_hosts
        )

    async def _follow_redirect(self, response: httpx.Response, url: str) -> Any:
        """Follow ONE redirect to the provider's own (signed) file URL, WITHOUT our API key.

        httpx's follow_redirects would forward custom headers such as X-Finnhub-Token to
        the new host, so redirects are handled here instead. The target is fetched with a
        plain request; it does not count against the API quota, so it takes no limiter slot.
        """
        target = response.headers.get("Location")
        if not target:
            raise ProviderError(self.name, f"HTTP {response.status_code} without Location")
        location = response.request.url.join(target)
        if not self._redirect_allowed(location):
            logger.warning("%s GET %s redirected to a host that is not allowed", self.name, url)
            raise ProviderError(self.name, "unexpected redirect")
        safe_target = self._safe(location.copy_with(query=None))
        try:
            followed = await self.client.get(location)  # no auth headers
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderError(self.name, f"redirect fetch failed: {type(exc).__name__}") from exc
        logger.debug("%s GET %s -> %s via %s", self.name, url, followed.status_code, safe_target)
        if followed.status_code != 200:
            logger.warning("%s redirect target %s -> %s", self.name, safe_target, followed.status_code)
            raise ProviderError(self.name, f"redirect target HTTP {followed.status_code}")
        try:
            return followed.json()
        except ValueError as exc:
            raise ProviderError(self.name, "invalid JSON from redirect target") from exc


def _parse_retry_after(value: str | None) -> int:
    """Read a Retry-After header in seconds, defaulting to 60."""
    try:
        return max(1, int(float(value))) if value else 60
    except ValueError:
        return 60
