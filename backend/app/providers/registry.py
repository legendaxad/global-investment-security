"""Builds provider instances from settings. A provider without a key is None."""

from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.config import Settings, settings
from app.core.provider_limiter import ProviderLimiter
from app.providers import finnhub, massive
from app.providers.base import CandleProvider, DividendProvider, NewsProvider, QuoteProvider, SymbolListProvider
from app.providers.errors import ProviderNotConfigured
from app.providers.finnhub import FinnhubProvider
from app.providers.http import get_http_client
from app.providers.massive import MassiveProvider


@dataclass
class Providers:
    """The providers this deployment has keys for."""

    quotes: QuoteProvider | None
    symbols: SymbolListProvider | None
    candles: CandleProvider | None
    limiter: ProviderLimiter
    news: NewsProvider | None = None
    dividends: DividendProvider | None = None

    def require_quotes(self) -> QuoteProvider:
        if self.quotes is None:
            raise ProviderNotConfigured(finnhub.NAME)
        return self.quotes

    def require_symbols(self) -> SymbolListProvider:
        if self.symbols is None:
            raise ProviderNotConfigured(finnhub.NAME)
        return self.symbols

    def require_news(self) -> NewsProvider:
        if self.news is None:
            raise ProviderNotConfigured(finnhub.NAME)
        return self.news

    def require_dividends(self) -> DividendProvider:
        if self.dividends is None:
            raise ProviderNotConfigured(massive.NAME)
        return self.dividends

    def require_candles(self) -> CandleProvider:
        if self.candles is None:
            raise ProviderNotConfigured(massive.NAME)
        return self.candles


def build_limiter(redis: Redis, cfg: Settings = settings) -> ProviderLimiter:
    """The shared limiter, with each provider's calls-per-minute budget."""
    return ProviderLimiter(
        redis,
        {finnhub.NAME: cfg.FINNHUB_CALLS_PER_MINUTE, massive.NAME: cfg.MASSIVE_CALLS_PER_MINUTE},
    )


def build_providers(redis: Redis, *, max_wait: float | None = None, cfg: Settings = settings) -> Providers:
    """Create providers for this request or script. Cheap: HTTP clients are shared."""
    limiter = build_limiter(redis, cfg)
    wait = cfg.PROVIDER_MAX_WAIT_SECONDS if max_wait is None else max_wait
    opts = {"max_wait": wait, "retries": cfg.PROVIDER_RETRIES, "backoff": cfg.PROVIDER_RETRY_BACKOFF_SECONDS}

    fh: FinnhubProvider | None = None
    if cfg.FINNHUB_API_KEY is not None:
        fh = FinnhubProvider(
            cfg.FINNHUB_API_KEY.get_secret_value(),
            get_http_client(finnhub.NAME, cfg.FINNHUB_BASE_URL),
            limiter,
            **opts,
        )
    ms: MassiveProvider | None = None
    if cfg.MASSIVE_API_KEY is not None:
        ms = MassiveProvider(
            cfg.MASSIVE_API_KEY.get_secret_value(),
            get_http_client(massive.NAME, cfg.MASSIVE_BASE_URL),
            limiter,
            **opts,
        )
    return Providers(quotes=fh, symbols=fh, candles=ms, limiter=limiter, news=fh, dividends=ms)
