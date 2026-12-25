"""Application settings loaded from environment variables / .env."""

from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_network
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me"
MIN_JWT_SECRET_LENGTH = 32
MIN_BOT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Runtime configuration. Every value can be overridden by an env var."""

    # Real env vars win over .env files; ../.env lets you run from backend/ with the root .env.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    ENV: Literal["development", "test", "production"] = "development"

    DATABASE_URL: str = "postgresql+asyncpg://gis:gis@localhost:5432/gis"
    REDIS_URL: str = "redis://localhost:6379/0"
    # Connections per process (each uvicorn worker and the arq worker has its own pool).
    # Keep (pool size + overflow) x processes well under Postgres max_connections.
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    # arq: how many jobs one worker runs at the same time (arq's own default is 10).
    ARQ_MAX_JOBS: int = 10

    # Who may create an account. open: anyone; invite: only with a single-use invite code
    # (python -m app.scripts.invites); closed: nobody. Empty = invite when ENV=production
    # (the free market data plans don't allow public use), open otherwise.
    REGISTRATION_MODE: Literal["open", "invite", "closed"] | None = None

    JWT_SECRET: str = DEFAULT_JWT_SECRET
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 15
    REFRESH_TOKEN_DAYS: int = 30

    # Comma-separated in the env file, e.g. "http://localhost:3000,https://app.example.com"
    CORS_ORIGINS: Annotated[list[str], NoDecode] = []

    # --- Client IP behind proxies (Week 6) ---
    # Trust X-Forwarded-For ONLY when this is true AND the direct peer is inside one of
    # TRUSTED_PROXY_CIDRS (the internal Docker network the website calls us from).
    TRUST_PROXY_HEADERS: bool = False
    TRUSTED_PROXY_CIDRS: Annotated[list[IPv4Network | IPv6Network], NoDecode] = []

    # --- Operations ---
    LOG_FORMAT: Literal["text", "json"] = "text"
    LOG_LEVEL: str = "INFO"
    SENTRY_DSN: SecretStr | None = None  # empty = Sentry off
    SENTRY_ENVIRONMENT: str = "production"
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0
    AUDIT_LOG_RETENTION_DAYS: int = 365
    SESSION_RETENTION_DAYS: int = 30  # revoked / expired sessions

    LOGIN_MAX_ATTEMPTS: int = 5  # failed attempts per (ip + email)
    LOGIN_MAX_ATTEMPTS_PER_IP: int = 20  # failed attempts per ip, any email
    LOGIN_WINDOW_SECONDS: int = 900

    # --- Market data providers (free tiers). Empty key = provider not configured. ---
    FINNHUB_API_KEY: SecretStr | None = None
    FINNHUB_BASE_URL: str = "https://finnhub.io/api/v1"
    FINNHUB_CALLS_PER_MINUTE: int = 50  # free plan allows 60
    MASSIVE_API_KEY: SecretStr | None = None
    MASSIVE_BASE_URL: str = "https://api.massive.com"
    MASSIVE_CALLS_PER_MINUTE: int = 4  # free plan allows 5
    MASSIVE_MAX_HISTORY_DAYS: int = 730  # free plan: 2 years of history

    # How long an API request may wait for a provider slot before giving up (503).
    PROVIDER_MAX_WAIT_SECONDS: float = 5.0
    PROVIDER_RETRIES: int = 2
    PROVIDER_RETRY_BACKOFF_SECONDS: float = 0.5

    # --- Market data cache TTLs (seconds) ---
    CACHE_TTL_QUOTE: int = 30
    CACHE_TTL_SEARCH: int = 3600
    CACHE_TTL_PROFILE: int = 86400
    CACHE_TTL_METRICS: int = 43200
    CACHE_TTL_CANDLES: int = 3600
    CACHE_TTL_OVERVIEW: int = 60
    CACHE_TTL_HEATMAP: int = 180  # ~30 quotes per refresh: keep Finnhub use near 10 calls/min
    CACHE_TTL_NEWS: int = 900
    CACHE_TTL_EARNINGS: int = 21600  # the calendar changes rarely within a day
    CACHE_TTL_DIVIDENDS: int = 43200  # dividends are declared weeks ahead: 12 h is plenty
    CACHE_TTL_NOT_FOUND: int = 300
    CACHE_TTL_LAST_KNOWN_GOOD: int = 86400

    # Per-user limit on market data endpoints
    MARKET_REQUESTS_PER_MINUTE: int = 120

    # --- Watchlists and alerts ---
    MAX_WATCHLISTS_PER_USER: int = 10
    MAX_WATCHLIST_ITEMS: int = 50
    MAX_ACTIVE_ALERTS_PER_USER: int = 20
    ALERT_CHECK_SECONDS: int = 60
    # How long the alert worker may wait for a provider slot per quote
    ALERT_PROVIDER_MAX_WAIT_SECONDS: float = 20.0

    # --- Two-factor authentication (TOTP) ---
    # Fernet key that encrypts TOTP secrets at rest. Required when ENV=production.
    TOTP_ENCRYPTION_KEY: SecretStr | None = None
    TOTP_ISSUER: str = "Global Investment & Security"
    MFA_TOKEN_MINUTES: int = 5
    MFA_MAX_ATTEMPTS_PER_TOKEN: int = 5
    MFA_MAX_ATTEMPTS_PER_USER: int = 10
    MFA_WINDOW_SECONDS: int = 900

    # --- Telegram bot (Week 4) ---
    # From @BotFather. Empty = bot features off (link codes still work, sender idles).
    TELEGRAM_BOT_TOKEN: SecretStr | None = None
    TELEGRAM_BOT_USERNAME: str = ""  # without "@", used for the t.me deep link
    TELEGRAM_API_BASE: str = "https://api.telegram.org"
    # Shared secret the bot sends in X-Bot-Secret to /api/v1/internal/telegram/*.
    BOT_API_SECRET: SecretStr | None = None
    BOT_REQUESTS_PER_MINUTE: int = 30  # per telegram_id, on the internal routes
    LINK_CODE_TTL_SECONDS: int = 600
    LINK_CODES_PER_HOUR: int = 5  # per user
    LINK_ATTEMPTS_PER_TELEGRAM_ID: int = 5  # per LINK_ATTEMPT_WINDOW_SECONDS
    LINK_ATTEMPT_WINDOW_SECONDS: int = 900
    # Notification delivery worker
    NOTIFY_INTERVAL_SECONDS: int = 10
    NOTIFY_BATCH_SIZE: int = 50
    NOTIFY_MAX_ATTEMPTS: int = 3
    NOTIFY_RETRY_BASE_SECONDS: int = 30  # backoff: 30s, 60s, ...
    NOTIFY_MAX_AGE_HOURS: int = 24  # older queued alerts are not sent to Telegram
    TELEGRAM_MESSAGES_PER_SECOND: int = 20  # global; Telegram's limit is ~30

    # --- Superadmin (/admin and the bot's admin commands) ---
    # The public site URL, for invite links: https://<DOMAIN> in production.
    SITE_URL: str = "http://localhost:3000"
    ADMIN_SESSION_MINUTES: int = 30  # /admin after the admin password: fixed, never extended
    ADMIN_MAX_FAILURES: int = 5  # wrong admin password / code per hour, then locked
    ADMIN_LOCK_SECONDS: int = 3600
    ADMIN_REQUESTS_PER_MINUTE: int = 60
    # How the bot's /admin is unlocked: the current TOTP code, or the admin password.
    ADMIN_BOT_UNLOCK: Literal["totp", "password"] = "totp"
    ADMIN_BOT_UNLOCK_MINUTES: int = 15
    ADMIN_BOT_MAX_FAILURES: int = 3
    ADMIN_ALERT_COOLDOWN_SECONDS: int = 3600  # at most one Telegram alert per issue per hour
    # Instant Telegram messages to the superadmin, per type (access requests, lockouts and
    # monitoring alerts are always on). Repeats of the same event are rate limited.
    ADMIN_NOTIFY_SIGNUPS: bool = True  # a new account: name, email, language
    ADMIN_NOTIFY_ADMIN_LOGINS: bool = True  # /admin unlocked on the website or in Telegram
    ADMIN_NOTIFY_FAILED_LOGINS: bool = True  # FAILED_LOGIN_ALERT_THRESHOLD failures for one account or IP
    ADMIN_NOTIFY_SIGNUP_CAP: bool = True  # the global sign-up cap was reached
    FAILED_LOGIN_ALERT_THRESHOLD: int = 5  # within LOGIN_WINDOW_SECONDS (15 min)
    ADMIN_SIGNUP_ALERT_COOLDOWN_SECONDS: int = 60  # same email: at most one sign-up message per minute
    # Daily report to the superadmin's Telegram at this hour (0-23) in ADMIN_REPORT_TIMEZONE.
    ADMIN_DAILY_REPORT: bool = True
    ADMIN_DAILY_REPORT_HOUR: int = 9
    ADMIN_REPORT_TIMEZONE: str = "Asia/Seoul"
    # Announcements (/broadcast in the bot): to linked users who haven't turned them off.
    BROADCAST_MAX_LENGTH: int = 1000
    BROADCASTS_PER_DAY: int = 5
    # Password reset links made by the superadmin (/user in the bot). No email is sent.
    PASSWORD_RESET_HOURS: int = 24
    ADMIN_CONFIRM_SECONDS: int = 300  # a pending [Confirm] button (bot) stays valid this long

    # --- Sign-up protection (open registration) ---
    # Cloudflare Turnstile on sign-up and /request-access. Both keys empty = no CAPTCHA (dev).
    # The secret stays here (backend); the website gets only TURNSTILE_SITE_KEY.
    TURNSTILE_SECRET_KEY: SecretStr | None = None
    TURNSTILE_VERIFY_URL: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    TURNSTILE_TIMEOUT_SECONDS: float = 5.0
    SIGNUPS_PER_IP_PER_HOUR: int = 5  # sign-up attempts per IP (after the CAPTCHA)
    SIGNUPS_GLOBAL_PER_HOUR: int = 50  # accounts created per hour, all IPs; then 429 + admin alert

    # Access requests (/request-access)
    ACCESS_REQUESTS_PER_IP_PER_HOUR: int = 3
    ACCESS_REQUESTS_PER_EMAIL_PER_DAY: int = 2
    ACCESS_REQUEST_INVITE_DAYS: int = 14
    # Monitoring: status files from the ops scripts (cert.pem, backup.json), mounted read-only.
    # Empty = not on a server (the status page shows "not available").
    STATE_DIR: str = ""
    APP_VERSION: str = ""  # the deployed image tag
    BACKUP_MAX_AGE_HOURS: int = 26
    CERT_WARN_DAYS: int = 14
    HOST_MEMORY_MIN_MB: int = 80
    REDIS_MEMORY_WARN_PERCENT: int = 80

    # --- Self-service password reset ("Forgot password?", v1.2.0) ---
    # The link goes ONLY to the account's linked Telegram chat; no email is ever sent.
    FORGOT_PASSWORD_MINUTES: int = 15  # how long the link works (single use)
    FORGOT_PASSWORD_PER_IP_PER_HOUR: int = 5
    FORGOT_PASSWORD_PER_EMAIL_PER_HOUR: int = 3  # also caps the Telegram messages per account

    # --- Paper trading (v1.2.0): a virtual-money simulator. No real trading, ever. ---
    # off: hidden everywhere; superadmin: only the superadmin sees it (try it in production);
    # on: every user.
    PAPER_TRADING_ENABLED: Literal["off", "superadmin", "on"] = "off"
    PAPER_STARTING_CASH: int = 100_000  # virtual US dollars
    PAPER_FILL_DELAY_MINUTES: int = 15  # filled at the first fresh quote after this delay
    PAPER_FEE_RATE: float = 0.001  # 0.1 % of the trade value ...
    PAPER_FEE_MIN: float = 1.0  # ... at least $1
    PAPER_SLIPPAGE_BPS: float = 5.0  # buys fill 5 bps above the quote, sells 5 bps below
    PAPER_BUY_RESERVE_BUFFER: float = 0.05  # cash held for a pending buy: price x qty x 1.05 + fee
    PAPER_MAX_POSITIONS: int = 30
    PAPER_MAX_PENDING_ORDERS: int = 20
    PAPER_MAX_ORDERS_PER_DAY: int = 50
    PAPER_MAX_QTY: int = 1_000_000  # shares per order
    PAPER_RESETS_PER_30_DAYS: int = 3
    PAPER_ORDER_EXPIRY_TRADING_DAYS: int = 5  # pending longer than this: expired
    PAPER_FILL_SECONDS: int = 60  # how often the fill job runs
    PAPER_FILL_BATCH_SIZE: int = 500
    # NYSE regular session, America/New_York. Full-day holidays as ISO dates (comma-separated);
    # early closes (13:00) likewise. Keep these lists up to date once a year: docs/DEPLOY.md.
    PAPER_MARKET_TIMEZONE: str = "America/New_York"
    PAPER_MARKET_OPEN: str = "09:30"
    PAPER_MARKET_CLOSE: str = "16:00"
    PAPER_EARLY_CLOSE: str = "13:00"
    PAPER_HOLIDAYS: Annotated[list[str], NoDecode] = [
        # 2026
        "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
        "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
        # 2027
        "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
        "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
        # 2028 (1 January 2028 is a Saturday: not observed)
        "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29", "2028-06-19", "2028-07-04",
        "2028-09-04", "2028-11-23", "2028-12-25",
    ]
    PAPER_EARLY_CLOSES: Annotated[list[str], NoDecode] = [
        "2026-11-27", "2026-12-24", "2027-11-26", "2028-07-03", "2028-11-24",
    ]

    # --- AI market assistant (/assistant): Claude answers questions with the app's own data. ---
    # Empty key = assistant off (the page says it is not configured). Explains and analyses only:
    # it never promises price moves or tells anyone to buy or sell.
    ANTHROPIC_API_KEY: SecretStr | None = None
    AI_ASSISTANT_MODEL: str = "claude-opus-5-5"
    AI_ASSISTANT_EFFORT: Literal["low", "medium", "high", "xhigh", "max"] = "low"  # chat: low is plenty
    AI_ASSISTANT_MAX_TOKENS: int = 4096  # per answer
    AI_ASSISTANT_MAX_TOOL_ROUNDS: int = 6  # data lookups per question before Claude must answer
    AI_ASSISTANT_TIMEOUT_SECONDS: float = 60.0  # one Claude call
    # The whole answer (all calls and lookups). Keep below the website's 110 s and Nginx's 120 s
    # for /api/bff/assistant/chat.
    AI_CHAT_DEADLINE_SECONDS: float = 100.0
    AI_MESSAGES_PER_MINUTE: int = 5  # per user
    AI_MESSAGES_PER_DAY: int = 50  # per user, rolling 24 h from the first question
    AI_MAX_MESSAGE_CHARS: int = 2000
    AI_MAX_HISTORY_MESSAGES: int = 20  # earlier turns sent back with each question

    # --- Community (profiles, stock discussions, follows) ---
    COMMUNITY_POSTS_PER_MINUTE: int = 5  # posts and comments, per user
    COMMUNITY_POSTS_PER_DAY: int = 100
    COMMUNITY_MAX_FOLLOWING: int = 500

    @property
    def assistant_enabled(self) -> bool:
        """Whether the AI assistant can answer (a Claude API key is configured)."""
        return self.ANTHROPIC_API_KEY is not None

    def paper_enabled_for(self, role: str | None) -> bool:
        """Whether paper trading is open to a user with this role."""
        if self.PAPER_TRADING_ENABLED == "on":
            return True
        return self.PAPER_TRADING_ENABLED == "superadmin" and role == "superadmin"

    @field_validator("PAPER_TRADING_ENABLED", mode="before")
    @classmethod
    def _paper_mode(cls, value: object) -> object:
        """Case-insensitive; empty means off."""
        if isinstance(value, str):
            return value.strip().lower() or "off"
        return value

    @field_validator("PAPER_HOLIDAYS", "PAPER_EARLY_CLOSES", mode="before")
    @classmethod
    def _split_dates(cls, value: object) -> object:
        """'2027-01-01, 2027-01-18' -> list of ISO dates."""
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @property
    def registration_mode(self) -> Literal["open", "invite", "closed"]:
        """REGISTRATION_MODE, or its default for this ENV."""
        if self.REGISTRATION_MODE is not None:
            return self.REGISTRATION_MODE
        return "invite" if self.ENV == "production" else "open"

    @field_validator("REGISTRATION_MODE", mode="before")
    @classmethod
    def _blank_mode_is_default(cls, value: object) -> object:
        """An empty REGISTRATION_MODE means: the default for this ENV."""
        if isinstance(value, str):
            return value.strip().lower() or None
        return value

    @field_validator(
        "FINNHUB_API_KEY", "MASSIVE_API_KEY", "TOTP_ENCRYPTION_KEY", "TELEGRAM_BOT_TOKEN", "BOT_API_SECRET", "SENTRY_DSN",
        "TURNSTILE_SECRET_KEY", "ANTHROPIC_API_KEY",
        mode="before",
    )
    @classmethod
    def _blank_key_is_none(cls, value: object) -> object:
        """Treat an empty or whitespace-only key as not configured."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("TRUSTED_PROXY_CIDRS", mode="before")
    @classmethod
    def _split_cidrs(cls, value: object) -> object:
        """'172.30.0.0/24, 10.0.0.0/8' -> list of networks (strict: host bits must be 0)."""
        if isinstance(value, str):
            return [ip_network(part.strip(), strict=True) for part in value.split(",") if part.strip()]
        return value

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Accept a comma-separated string as well as a list."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _check_production_secret(self) -> "Settings":
        """Refuse to start with unsafe secrets in production, or a malformed TOTP key."""
        if self.ENV == "production" and (
            self.JWT_SECRET == DEFAULT_JWT_SECRET or len(self.JWT_SECRET) < MIN_JWT_SECRET_LENGTH
        ):
            raise ValueError(
                f"JWT_SECRET must be set to a random value of at least "
                f"{MIN_JWT_SECRET_LENGTH} characters when ENV=production"
            )
        if self.ENV == "production" and self.TOTP_ENCRYPTION_KEY is None:
            raise ValueError("TOTP_ENCRYPTION_KEY must be set when ENV=production")
        if self.BOT_API_SECRET is not None and len(self.BOT_API_SECRET.get_secret_value()) < MIN_BOT_SECRET_LENGTH:
            raise ValueError(f"BOT_API_SECRET must be at least {MIN_BOT_SECRET_LENGTH} characters")
        if self.TRUST_PROXY_HEADERS and not self.TRUSTED_PROXY_CIDRS:
            raise ValueError("TRUST_PROXY_HEADERS=true needs TRUSTED_PROXY_CIDRS (the internal network)")
        if self.DB_POOL_SIZE < 1 or self.DB_MAX_OVERFLOW < 0 or self.ARQ_MAX_JOBS < 1:
            raise ValueError("DB_POOL_SIZE and ARQ_MAX_JOBS must be at least 1, DB_MAX_OVERFLOW at least 0")
        if self.ENV == "production" and self.registration_mode == "open" and self.TURNSTILE_SECRET_KEY is None:
            raise ValueError(
                "REGISTRATION_MODE=open in production needs TURNSTILE_SECRET_KEY (and the website's "
                "TURNSTILE_SITE_KEY): see docs/DEPLOY.md, Turnstile"
            )
        if not 0 <= self.ADMIN_DAILY_REPORT_HOUR <= 23:
            raise ValueError("ADMIN_DAILY_REPORT_HOUR must be between 0 and 23")
        try:
            ZoneInfo(self.ADMIN_REPORT_TIMEZONE)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("ADMIN_REPORT_TIMEZONE is not a known time zone (e.g. Asia/Seoul)") from exc
        if self.SIGNUPS_PER_IP_PER_HOUR < 1 or self.SIGNUPS_GLOBAL_PER_HOUR < 1:
            raise ValueError("SIGNUPS_PER_IP_PER_HOUR and SIGNUPS_GLOBAL_PER_HOUR must be at least 1")
        if not 1 <= self.TELEGRAM_MESSAGES_PER_SECOND < 25:
            raise ValueError("TELEGRAM_MESSAGES_PER_SECOND must be between 1 and 24")
        self._check_paper()
        if self.TOTP_ENCRYPTION_KEY is not None:
            try:
                Fernet(self.TOTP_ENCRYPTION_KEY.get_secret_value())
            except ValueError as exc:
                raise ValueError("TOTP_ENCRYPTION_KEY is not a valid Fernet key") from exc
        return self

    def _check_paper(self) -> None:
        """Paper trading and forgot-password values that would break the simulator."""
        from datetime import date, time

        try:
            ZoneInfo(self.PAPER_MARKET_TIMEZONE)
            opens, closes, early = (
                time.fromisoformat(v) for v in (self.PAPER_MARKET_OPEN, self.PAPER_MARKET_CLOSE, self.PAPER_EARLY_CLOSE)
            )
            for day in [*self.PAPER_HOLIDAYS, *self.PAPER_EARLY_CLOSES]:
                date.fromisoformat(day)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                "PAPER_MARKET_TIMEZONE / PAPER_MARKET_OPEN / PAPER_MARKET_CLOSE / PAPER_EARLY_CLOSE / "
                "PAPER_HOLIDAYS / PAPER_EARLY_CLOSES: a value is not a valid time zone, HH:MM or YYYY-MM-DD"
            ) from exc
        if not opens < early <= closes:
            raise ValueError("PAPER_MARKET_OPEN < PAPER_EARLY_CLOSE <= PAPER_MARKET_CLOSE is required")
        if self.PAPER_STARTING_CASH < 1 or self.PAPER_FILL_DELAY_MINUTES < 0:
            raise ValueError("PAPER_STARTING_CASH must be at least 1 and PAPER_FILL_DELAY_MINUTES not negative")
        if not 0 <= self.PAPER_FEE_RATE < 0.1 or self.PAPER_FEE_MIN < 0 or not 0 <= self.PAPER_SLIPPAGE_BPS <= 500:
            raise ValueError("PAPER_FEE_RATE must be 0-0.1, PAPER_FEE_MIN >= 0, PAPER_SLIPPAGE_BPS 0-500")
        if min(
            self.PAPER_MAX_POSITIONS, self.PAPER_MAX_PENDING_ORDERS, self.PAPER_MAX_ORDERS_PER_DAY,
            self.PAPER_MAX_QTY, self.PAPER_ORDER_EXPIRY_TRADING_DAYS, self.PAPER_FILL_SECONDS,
            self.FORGOT_PASSWORD_MINUTES, self.FORGOT_PASSWORD_PER_IP_PER_HOUR,
            self.FORGOT_PASSWORD_PER_EMAIL_PER_HOUR,
        ) < 1 or self.PAPER_RESETS_PER_30_DAYS < 0 or self.PAPER_BUY_RESERVE_BUFFER < 0:
            raise ValueError("PAPER_* limits and FORGOT_PASSWORD_* values must be positive")


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()


settings = get_settings()
