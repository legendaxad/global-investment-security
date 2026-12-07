"""Provider exceptions. Messages are safe to log but are never sent to clients as-is."""


class ProviderError(Exception):
    """A provider call failed (network, 5xx, bad response, auth, ...)."""

    def __init__(self, provider: str, message: str = "Provider request failed") -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider


class ProviderRateLimited(ProviderError):
    """Our limiter or the provider (HTTP 429) says: too many calls right now."""

    def __init__(self, provider: str, retry_after: int = 60) -> None:
        super().__init__(provider, f"rate limited, retry after {retry_after}s")
        self.retry_after = max(1, int(retry_after))


class ProviderNotConfigured(ProviderError):
    """The provider's API key is not set."""

    def __init__(self, provider: str) -> None:
        super().__init__(provider, "not configured")


class SymbolNotFound(Exception):
    """The symbol does not exist (or the provider has no data for it)."""

    def __init__(self, symbol: str) -> None:
        super().__init__(f"Symbol not found: {symbol}")
        self.symbol = symbol
