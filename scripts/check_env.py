#!/usr/bin/env python3
"""Check a production env file before deploying. Fails on missing, weak or unsafe values.

    python3 scripts/check_env.py .env.prod            # a real domain
    python3 scripts/check_env.py --local .env.prod    # allows DOMAIN=localhost (local testing)
    python3 scripts/check_env.py --fill-secrets .env.prod
        # generates every EMPTY secret in place (never overwrites one), then checks the file
    python3 scripts/check_env.py --examples [FILE ...]
        # fails if a committed example file (.env.example, .env.prod.example, web/.env.example)
        # contains a value that looks like a real secret (CI runs this)

Standard library only (it runs on the server without a virtualenv). Values are never
printed, only the names of the settings that are wrong.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
import stat
import sys
from collections.abc import Callable
from pathlib import Path

PLACEHOLDERS = {"", "change-me", "changeme", "change-me-to-a-strong-password", "secret", "password", "xxx"}
URLSAFE = re.compile(r"^[A-Za-z0-9_-]+$")
HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
EMAIL = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")
TELEGRAM_TOKEN = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,64}$")
BOT_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,28}bot$", re.IGNORECASE)  # 5-32 characters
WEBHOOK_SECRET = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
WEBHOOK_PATH = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
TURNSTILE_KEY = re.compile(r"^[A-Za-z0-9_-]{10,100}$")
# Cloudflare's documented test keys (always pass / always fail): never for production.
TURNSTILE_TEST_KEY = re.compile(r"^[123]x0{10,}")
GHCR_OWNER = re.compile(r"^[a-z0-9]([a-z0-9-]{0,38})$")

MIN_JWT = 32
MIN_BOT_SECRET = 32
MIN_DB_PASSWORD = 24

# Secrets that must all be different from each other.
DISTINCT = ("JWT_SECRET", "BOT_API_SECRET", "POSTGRES_PASSWORD", "REDIS_PASSWORD", "TELEGRAM_WEBHOOK_SECRET", "TOTP_ENCRYPTION_KEY")


def parse_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines like docker compose reads them (comments, blank lines, optional quotes)."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def is_fernet_key(value: str) -> bool:
    try:
        return len(base64.urlsafe_b64decode(value.encode())) == 32 and len(value) == 44
    except (binascii.Error, ValueError):
        return False


def check(env: dict[str, str], *, local: bool = False) -> tuple[list[str], list[str]]:
    """(errors, warnings) for these values. Messages name settings, never their values."""
    errors: list[str] = []
    warnings: list[str] = []

    def get(name: str) -> str:
        return env.get(name, "").strip()

    def need(name: str, why: str = "is required") -> str | None:
        value = get(name)
        if value.lower() in PLACEHOLDERS:
            errors.append(f"{name} {why}")
            return None
        return value

    # --- Site ---
    if domain := need("DOMAIN", "is required (the site's host name, e.g. example.com)"):
        if domain == "localhost":
            if not local:
                errors.append("DOMAIN=localhost is only allowed with --local")
        elif not HOSTNAME.fullmatch(domain):
            errors.append("DOMAIN must be a bare host name like example.com (no scheme, port or path)")
    if owner := need("GHCR_OWNER", "is required (your GitHub user or organization, lowercase)"):
        if not GHCR_OWNER.fullmatch(owner):
            errors.append("GHCR_OWNER must be a lowercase GitHub user or organization name")
    if email := need("CONTACT_EMAIL", "is required (shown on /privacy for data requests)"):
        if not EMAIL.fullmatch(email):
            errors.append("CONTACT_EMAIL is not a valid email address")

    # --- Settings that must not be weakened (the compose file sets them; .env.prod may not undo them) ---
    for name, wanted in (("ENV", "production"), ("COOKIE_SECURE", "true"), ("TRUST_PROXY_HEADERS", "true")):
        if name in env and get(name).lower() != wanted:
            errors.append(f"{name} must be {wanted} in production (or left out: the compose file sets it)")
    for name in ("DATABASE_URL", "REDIS_URL", "TRUSTED_PROXY_CIDRS", "CORS_ORIGINS"):
        if name in env:
            warnings.append(f"{name} is ignored: docker-compose.prod.yml builds it")

    if get("WWW_REDIRECT").lower() not in ("", "true", "false"):
        errors.append("WWW_REDIRECT must be true or false")

    # --- Size and sign-up ---
    if get("STACK_SIZE") not in ("", "standard", "small"):
        errors.append("STACK_SIZE must be standard or small")
    registration = get("REGISTRATION_MODE").lower()
    if registration not in ("", "open", "invite", "closed"):
        errors.append("REGISTRATION_MODE must be open, invite or closed (empty means invite)")
    elif registration == "open":
        warnings.append(
            "REGISTRATION_MODE=open lets anyone sign up: the free Finnhub and Massive plans don't allow "
            "public use (docs/LAUNCH_CHECKLIST.md)"
        )
    site_key, secret_key = get("TURNSTILE_SITE_KEY"), get("TURNSTILE_SECRET_KEY")
    if registration == "open" and not (site_key and secret_key):
        errors.append(
            "TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are required with REGISTRATION_MODE=open "
            "(docs/DEPLOY.md \"Turnstile CAPTCHA\")"
        )
    elif bool(site_key) != bool(secret_key):
        # Secret without site key: the form shows no widget and every sign-up fails the check.
        errors.append("TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY must be set together (or both left empty)")
    for name, value in (("TURNSTILE_SITE_KEY", site_key), ("TURNSTILE_SECRET_KEY", secret_key)):
        if value and not TURNSTILE_KEY.match(value):
            errors.append(f"{name} does not look like a Turnstile key (copy it from the Cloudflare dashboard)")
        elif value and TURNSTILE_TEST_KEY.match(value):
            errors.append(f"{name} is one of Cloudflare's test keys, which accept every visitor")
    for name in ("SIGNUPS_PER_IP_PER_HOUR", "SIGNUPS_GLOBAL_PER_HOUR", "ADMIN_DAILY_REPORT_HOUR", "BROADCASTS_PER_DAY"):
        value = get(name)
        low = 0 if name == "ADMIN_DAILY_REPORT_HOUR" else 1
        high = 23 if name == "ADMIN_DAILY_REPORT_HOUR" else 100000
        if value and not (value.isdigit() and low <= int(value) <= high):
            errors.append(f"{name} must be a whole number from {low} to {high}")
    if get("ADMIN_BOT_UNLOCK").lower() not in ("", "totp", "password"):
        errors.append("ADMIN_BOT_UNLOCK must be totp or password (empty means totp)")

    # --- Paper trading (v1.2.0, virtual money only) and forgot password ---
    paper = get("PAPER_TRADING_ENABLED").lower()
    if paper not in ("", "off", "superadmin", "on"):
        errors.append("PAPER_TRADING_ENABLED must be off, superadmin or on (empty means off)")
    elif paper == "on":
        warnings.append(
            "PAPER_TRADING_ENABLED=on opens the simulator to every user: try it with superadmin first "
            "(docs/DEPLOY.md \"Upgrading to v1.2.0\")"
        )
    for name, low, high in (
        ("PAPER_FILL_DELAY_MINUTES", 0, 240),
        ("PAPER_SLIPPAGE_BPS", 0, 500),
        ("FORGOT_PASSWORD_MINUTES", 5, 60),
        ("FORGOT_PASSWORD_PER_IP_PER_HOUR", 1, 1000),
        ("FORGOT_PASSWORD_PER_EMAIL_PER_HOUR", 1, 100),
    ):
        value = get(name)
        if value and not (value.isdigit() and low <= int(value) <= high):
            errors.append(f"{name} must be a whole number from {low} to {high}")

    # --- Database and Redis ---
    for name in ("POSTGRES_PASSWORD", "REDIS_PASSWORD"):
        if value := need(name):
            if len(value) < MIN_DB_PASSWORD:
                errors.append(f"{name} must be at least {MIN_DB_PASSWORD} characters")
            if not URLSAFE.fullmatch(value):
                errors.append(f"{name} may only use A-Z a-z 0-9 _ - (it goes into a connection URL)")

    # --- Auth ---
    if value := need("JWT_SECRET"):
        if len(value) < MIN_JWT:
            errors.append(f"JWT_SECRET must be at least {MIN_JWT} characters")
    if value := need("TOTP_ENCRYPTION_KEY", "is required (a Fernet key; encrypts 2FA secrets)"):
        if not is_fernet_key(value):
            errors.append("TOTP_ENCRYPTION_KEY is not a valid Fernet key (44 characters, url-safe base64 of 32 bytes)")

    # --- Telegram ---
    if value := need("TELEGRAM_BOT_TOKEN", "is required (from @BotFather)"):
        if not TELEGRAM_TOKEN.fullmatch(value):
            errors.append("TELEGRAM_BOT_TOKEN does not look like a bot token (123456789:AA...)")
    if value := need("TELEGRAM_BOT_USERNAME", "is required (the bot's username, without @)"):
        if not BOT_USERNAME.fullmatch(value.lstrip("@")):
            errors.append("TELEGRAM_BOT_USERNAME must be a bot username ending in 'bot'")
    if value := need("BOT_API_SECRET"):
        if len(value) < MIN_BOT_SECRET:
            errors.append(f"BOT_API_SECRET must be at least {MIN_BOT_SECRET} characters")
    mode = get("BOT_MODE") or "polling"
    if mode not in ("polling", "webhook"):
        errors.append("BOT_MODE must be polling or webhook")
    if mode == "webhook":
        if local:
            warnings.append("BOT_MODE=webhook can't work on localhost: Telegram needs a public HTTPS address")
        if not WEBHOOK_SECRET.fullmatch(get("TELEGRAM_WEBHOOK_SECRET")):
            errors.append("TELEGRAM_WEBHOOK_SECRET must be 32-256 characters of A-Z a-z 0-9 _ - when BOT_MODE=webhook")
        if not WEBHOOK_PATH.fullmatch(get("TELEGRAM_WEBHOOK_PATH")):
            errors.append("TELEGRAM_WEBHOOK_PATH must be 16-128 characters of A-Z a-z 0-9 _ - when BOT_MODE=webhook")

    # --- Market data ---
    for name in ("FINNHUB_API_KEY", "MASSIVE_API_KEY"):
        if not get(name):
            errors.append(f"{name} is required (market data endpoints return 503 without it)")

    # --- Optional ---
    for name in ("SENTRY_DSN", "SENTRY_DSN_WEB"):
        if get(name) and not get(name).startswith("https://"):
            errors.append(f"{name} must be an https:// DSN (or empty to switch Sentry off)")
    if not get("LETSENCRYPT_EMAIL") and not local:
        warnings.append("LETSENCRYPT_EMAIL is empty: Let's Encrypt can't warn you about expiring certificates")
    if get("BACKUP_AGE_RECIPIENT") and not get("BACKUP_AGE_RECIPIENT").startswith("age1"):
        errors.append("BACKUP_AGE_RECIPIENT must be an age public key (age1...)")
    if not (get("BACKUP_AGE_RECIPIENT") or get("BACKUP_GPG_RECIPIENT")):
        warnings.append("backups are not encrypted (set BACKUP_AGE_RECIPIENT)")
    if not get("RCLONE_REMOTE"):
        warnings.append("no off-site backup copy (set RCLONE_REMOTE)")

    # --- Secrets must not be reused ---
    seen: dict[str, str] = {}
    for name in DISTINCT:
        value = get(name)
        if not value:
            continue
        if value in seen:
            errors.append(f"{name} and {seen[value]} must be different secrets")
        seen.setdefault(value, name)

    return errors, warnings


def _fernet_key() -> str:
    import secrets

    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def _token(n: int) -> Callable[[], str]:
    import secrets

    return lambda: secrets.token_urlsafe(n)


# The secrets --fill-secrets may generate, and how.
GENERATED: dict[str, Callable[[], str]] = {
    "POSTGRES_PASSWORD": _token(32),
    "REDIS_PASSWORD": _token(32),
    "JWT_SECRET": _token(48),
    "BOT_API_SECRET": _token(48),
    "TOTP_ENCRYPTION_KEY": _fernet_key,
    "TELEGRAM_WEBHOOK_SECRET": _token(48),
    "TELEGRAM_WEBHOOK_PATH": _token(24),
}


def fill_secrets(path: Path) -> list[str]:
    """Give every secret in GENERATED that is present but EMPTY in `path` a new random value.

    Never touches a value that is already set (changing POSTGRES_PASSWORD or
    TOTP_ENCRYPTION_KEY after the first start would lock you out of the data). Returns the
    names it filled; never prints or returns a value. The file stays chmod 600.
    """
    filled: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for i, raw in enumerate(lines):
        key, sep, value = raw.rstrip("\r\n").partition("=")
        if sep and key.strip() in GENERATED and value.strip().strip("'\"") == "":
            lines[i] = f"{key.strip()}={GENERATED[key.strip()]()}\n"
            filled.append(key.strip())
    if filled:
        fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(lines))
    return filled


# --- Example files must hold placeholders only -------------------------------------------

EXAMPLE_FILES = (".env.example", ".env.prod.example", "web/.env.example")
# Setting names whose value is a secret.
SECRET_NAME = re.compile(r"(PASSWORD|SECRET|TOKEN|API_KEY|ENCRYPTION_KEY|PRIVATE|DSN|WEBHOOK_PATH|CREDENTIAL)", re.I)
# ...except settings that only hold a duration, a count, a limit or a mode.
NOT_SECRET_NAME = re.compile(r"_(MINUTES|HOURS|DAYS|SECONDS|ATTEMPTS|PER_[A-Z]+|LENGTH|MODE|USERNAME|ISSUER|ENVIRONMENT|SAMPLE_RATE)$")
# What a placeholder may look like: empty, change-me..., your-..., <...>, xxx, example...
PLACEHOLDER = re.compile(r"^(|change-?me[\w-]*|your[\w-]*|<[^>]*>|x+|\*+|example[\w.-]*|placeholder|secret|password)$", re.I)
# Shapes of real credentials, whatever the setting is called.
SECRET_SHAPES = (
    ("a Telegram bot token", re.compile(r"\b\d{5,15}:[A-Za-z0-9_-]{30,64}\b")),
    ("an AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("an age secret key", re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{20,}")),
    ("a Sentry DSN with a key", re.compile(r"https://[0-9a-f]{20,}@")),
)
URL_PASSWORD = re.compile(r"^[a-z][a-z0-9+.-]*://[^:/@\s]*:([^@\s]+)@", re.I)


def _entropy(value: str) -> float:
    import math
    from collections import Counter

    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def _looks_random(value: str) -> bool:
    """A long token-like string with letters and digits and high entropy (an API key, a hash)."""
    return (
        len(value) >= 20
        and re.fullmatch(r"[A-Za-z0-9_\-+/=]+", value) is not None
        and re.search(r"[A-Za-z]", value) is not None
        and re.search(r"\d", value) is not None
        and _entropy(value) >= 3.5
    )


def check_example(path: Path, real: dict[str, str] | None = None) -> list[str]:
    """Problems in an example file. Messages name the file, line and setting, never the value.

    `real`: values from a real env file next to it (.env, .env.prod), if one exists: an example
    value equal to a real secret is reported even if it looks harmless.
    """
    problems: list[str] = []
    real_secrets = {
        v for k, v in (real or {}).items()
        if SECRET_NAME.search(k) and not NOT_SECRET_NAME.search(k) and len(v) >= 8 and not PLACEHOLDER.fullmatch(v)
    }
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            # Comments may show commands, never values: check them for credential shapes too.
            for what, shape in SECRET_SHAPES:
                if shape.search(line):
                    problems.append(f"{path}:{number}: a comment contains what looks like {what}")
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        where = f"{path}:{number}: {key}"
        if SECRET_NAME.search(key) and not NOT_SECRET_NAME.search(key) and not PLACEHOLDER.fullmatch(value):
            problems.append(f"{where} must be empty or a placeholder like change-me (it is a secret)")
            continue
        if (match := URL_PASSWORD.match(value)) and not PLACEHOLDER.fullmatch(match.group(1)) and match.group(1) != "gis":
            problems.append(f"{where} has a password in its URL that is not a placeholder")
        for what, shape in SECRET_SHAPES:
            if shape.search(value):
                problems.append(f"{where} looks like {what}")
        if _looks_random(value):
            problems.append(f"{where} looks like a real key or token (long random string)")
        if value in real_secrets or (match and match.group(1) in real_secrets):
            problems.append(f"{where} is the same as a real secret in your local env file")
    return problems


def check_examples(paths: list[Path]) -> list[str]:
    """check_example for each file, comparing with .env / .env.prod next to it when present."""
    problems: list[str] = []
    for path in paths:
        if not path.is_file():
            continue
        real: dict[str, str] = {}
        for name in (".env", ".env.prod"):
            candidate = path.parent / name
            if candidate.is_file() and candidate.resolve() != path.resolve():
                real.update(parse_env_file(candidate))
        problems += check_example(path, real)
    return problems


def check_permissions(path: Path) -> list[str]:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        return [f"{path.name} is readable by other users (mode {mode:o}): run chmod 600 {path.name}"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("env_file", nargs="?", default=".env.prod")
    parser.add_argument("--local", action="store_true", help="allow DOMAIN=localhost (testing on this machine)")
    parser.add_argument("--fill-secrets", action="store_true", help="generate every empty secret first")
    parser.add_argument("--examples", nargs="*", metavar="FILE",
                        help="check example files for real-looking secrets (default: the repo's example files)")
    args = parser.parse_args(argv)

    if args.examples is not None:
        root = Path(__file__).resolve().parent.parent
        files = [Path(f) for f in args.examples] or [root / f for f in EXAMPLE_FILES]
        if args.env_file != ".env.prod":
            files.append(Path(args.env_file))
        problems = check_examples(files)
        for message in problems:
            print(f"error: {message}", file=sys.stderr)
        if problems:
            print(f"{len(problems)} problem(s): example files must hold placeholders only.", file=sys.stderr)
            return 1
        print(f"example files OK: {', '.join(str(f) for f in files if f.is_file())}")
        return 0

    path = Path(args.env_file)
    if not path.is_file():
        print(f"error: {path} not found (copy .env.prod.example)", file=sys.stderr)
        return 1
    if args.fill_secrets:
        if os.name == "posix" and check_permissions(path):
            print(f"error: chmod 600 {path.name} before writing secrets into it", file=sys.stderr)
            return 1
        filled = fill_secrets(path)
        print(f"generated: {', '.join(filled)}" if filled else "generated: nothing (every secret was already set)")
    errors = check_permissions(path) if os.name == "posix" else []
    more, warnings = check(parse_env_file(path), local=args.local)
    errors += more

    for message in warnings:
        print(f"warning: {message}")
    for message in errors:
        print(f"error: {message}", file=sys.stderr)
    if errors:
        print(f"{path}: {len(errors)} problem(s); fix them before deploying.", file=sys.stderr)
        return 1
    print(f"{path}: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
