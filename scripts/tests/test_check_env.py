"""Tests for scripts/check_env.py. Run: .venv/bin/python -m pytest -q scripts/tests"""

import base64
import importlib.util
import os
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("check_env", Path(__file__).resolve().parents[1] / "check_env.py")
assert _spec and _spec.loader
check_env = importlib.util.module_from_spec(_spec)
sys.modules["check_env"] = check_env
_spec.loader.exec_module(check_env)

# Test-only values. None of these is a real secret.
GOOD = {
    "DOMAIN": "invest.example.com",
    "GHCR_OWNER": "someone",
    "CONTACT_EMAIL": "privacy@example.com",
    "POSTGRES_PASSWORD": "pg_" + "a" * 30,
    "REDIS_PASSWORD": "rd_" + "b" * 30,
    "JWT_SECRET": "jwt_" + "c" * 40,
    # Built at runtime so secret scanners don't flag test data as real keys.
    "TOTP_ENCRYPTION_KEY": base64.urlsafe_b64encode(b"t" * 32).decode(),
    "TELEGRAM_BOT_TOKEN": "123456789:" + "A" * 35,
    "TELEGRAM_BOT_USERNAME": "gis_alerts_bot",
    "BOT_API_SECRET": "bot_" + "d" * 40,
    "FINNHUB_API_KEY": "fh-test",
    "MASSIVE_API_KEY": "ms-test",
    "LETSENCRYPT_EMAIL": "ops@example.com",
    "BACKUP_AGE_RECIPIENT": "age1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq",
    "RCLONE_REMOTE": "b2:bucket/gis",
}


def errors_for(**changes: str | None) -> list[str]:
    env = {**GOOD, **{k: v for k, v in changes.items() if v is not None}}
    for k, v in changes.items():
        if v is None:
            env.pop(k, None)
    errors, _ = check_env.check(env)
    return errors


def test_a_good_file_passes() -> None:
    errors, warnings = check_env.check(GOOD)
    assert errors == [] and warnings == []


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"JWT_SECRET": "change-me"}, "JWT_SECRET is required"),
        ({"JWT_SECRET": "short"}, "JWT_SECRET must be at least 32"),
        ({"BOT_API_SECRET": "x" * 31}, "BOT_API_SECRET must be at least 32"),
        ({"TOTP_ENCRYPTION_KEY": "not-a-fernet-key"}, "TOTP_ENCRYPTION_KEY is not a valid Fernet key"),
        ({"TOTP_ENCRYPTION_KEY": None}, "TOTP_ENCRYPTION_KEY is required"),
        ({"COOKIE_SECURE": "false"}, "COOKIE_SECURE must be true"),
        ({"TRUST_PROXY_HEADERS": "false"}, "TRUST_PROXY_HEADERS must be true"),
        ({"ENV": "development"}, "ENV must be production"),
        ({"POSTGRES_PASSWORD": "change-me-to-a-strong-password"}, "POSTGRES_PASSWORD is required"),
        ({"POSTGRES_PASSWORD": "p@ss/word:with#chars" + "x" * 10}, "POSTGRES_PASSWORD may only use"),
        ({"REDIS_PASSWORD": "short"}, "REDIS_PASSWORD must be at least 24"),
        ({"DOMAIN": "https://example.com"}, "DOMAIN must be a bare host name"),
        ({"DOMAIN": "localhost"}, "only allowed with --local"),
        ({"TELEGRAM_BOT_TOKEN": "nope"}, "TELEGRAM_BOT_TOKEN does not look like"),
        ({"TELEGRAM_BOT_USERNAME": "plain_username"}, "TELEGRAM_BOT_USERNAME must be"),
        ({"CONTACT_EMAIL": "nobody"}, "CONTACT_EMAIL is not a valid"),
        ({"GHCR_OWNER": "SomeOne"}, "GHCR_OWNER must be"),
        ({"FINNHUB_API_KEY": ""}, "FINNHUB_API_KEY is required"),
        ({"BOT_MODE": "webhook"}, "TELEGRAM_WEBHOOK_SECRET must be"),
        ({"BOT_MODE": "carrier-pigeon"}, "BOT_MODE must be"),
        ({"SENTRY_DSN": "http://key@sentry.example.com/1"}, "SENTRY_DSN must be an https://"),
        ({"BACKUP_AGE_RECIPIENT": "ssh-ed25519 AAAA"}, "BACKUP_AGE_RECIPIENT must be"),
        ({"BOT_API_SECRET": "jwt_" + "c" * 40}, "BOT_API_SECRET and JWT_SECRET must be different"),
        ({"STACK_SIZE": "tiny"}, "STACK_SIZE must be"),
        ({"WWW_REDIRECT": "yes"}, "WWW_REDIRECT must be"),
        ({"ADMIN_BOT_UNLOCK": "sms"}, "ADMIN_BOT_UNLOCK must be"),
        ({"REGISTRATION_MODE": "public"}, "REGISTRATION_MODE must be"),
    ],
)
def test_weak_or_missing_values_fail(changes: dict[str, str | None], fragment: str) -> None:
    errors = errors_for(**changes)
    assert any(fragment in e for e in errors), errors


def test_webhook_mode_with_good_values_passes() -> None:
    assert errors_for(BOT_MODE="webhook", TELEGRAM_WEBHOOK_SECRET="s" * 48, TELEGRAM_WEBHOOK_PATH="p" * 24) == []


def test_stack_size_and_registration_mode() -> None:
    for size in ("standard", "small"):
        assert errors_for(STACK_SIZE=size) == []
    for mode in ("invite", "closed", "Invite"):
        errors, warnings = check_env.check({**GOOD, "REGISTRATION_MODE": mode})
        assert errors == [] and warnings == []
    errors, warnings = check_env.check({**GOOD, "REGISTRATION_MODE": "open", **TURNSTILE})
    assert errors == [] and any("REGISTRATION_MODE=open" in w for w in warnings)


TURNSTILE = {"TURNSTILE_SITE_KEY": "0x4AAAAAAA" + "s" * 12, "TURNSTILE_SECRET_KEY": "0x4AAAAAAA" + "k" * 25}


def test_open_registration_needs_turnstile() -> None:
    errors, _ = check_env.check({**GOOD, "REGISTRATION_MODE": "open"})
    assert any("TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are required" in e for e in errors)
    errors, _ = check_env.check({**GOOD, "REGISTRATION_MODE": "open", "TURNSTILE_SECRET_KEY": TURNSTILE["TURNSTILE_SECRET_KEY"]})
    assert any("are required" in e for e in errors)
    # Invite mode may use Turnstile too (on /request-access), but both keys or neither.
    assert errors_for(**TURNSTILE) == []
    assert any("set together" in e for e in errors_for(TURNSTILE_SECRET_KEY=TURNSTILE["TURNSTILE_SECRET_KEY"]))


def test_turnstile_keys_are_checked_without_printing_them() -> None:
    bad = check_env.check({**GOOD, **TURNSTILE, "TURNSTILE_SECRET_KEY": "x y"})[0]
    assert any("TURNSTILE_SECRET_KEY does not look like" in e for e in bad)
    test_keys = {"TURNSTILE_SITE_KEY": "1x00000000000000000000AA", "TURNSTILE_SECRET_KEY": "1x0000000000000000000000000000000AA"}
    errors = check_env.check({**GOOD, "REGISTRATION_MODE": "open", **test_keys})[0]
    assert sum("Cloudflare's test keys" in e for e in errors) == 2
    assert not any("1x000" in e for e in errors)


def test_signup_and_report_numbers() -> None:
    assert errors_for(SIGNUPS_PER_IP_PER_HOUR="5", SIGNUPS_GLOBAL_PER_HOUR="50", ADMIN_DAILY_REPORT_HOUR="0") == []
    assert any("SIGNUPS_PER_IP_PER_HOUR" in e for e in errors_for(SIGNUPS_PER_IP_PER_HOUR="0"))
    assert any("ADMIN_DAILY_REPORT_HOUR" in e for e in errors_for(ADMIN_DAILY_REPORT_HOUR="24"))
    assert any("BROADCASTS_PER_DAY" in e for e in errors_for(BROADCASTS_PER_DAY="many"))


def test_paper_trading_and_forgot_password_settings() -> None:
    for mode in ("", "off", "superadmin", "OFF"):
        errors, warnings = check_env.check({**GOOD, "PAPER_TRADING_ENABLED": mode})
        assert errors == [] and not any("PAPER_TRADING_ENABLED" in w for w in warnings)
    errors, warnings = check_env.check({**GOOD, "PAPER_TRADING_ENABLED": "on"})
    assert errors == [] and any("PAPER_TRADING_ENABLED=on" in w for w in warnings)
    assert any("PAPER_TRADING_ENABLED must be" in e for e in errors_for(PAPER_TRADING_ENABLED="yes"))
    assert errors_for(PAPER_FILL_DELAY_MINUTES="15", FORGOT_PASSWORD_MINUTES="15", FORGOT_PASSWORD_PER_IP_PER_HOUR="5") == []
    assert any("FORGOT_PASSWORD_MINUTES" in e for e in errors_for(FORGOT_PASSWORD_MINUTES="600"))
    assert any("PAPER_SLIPPAGE_BPS" in e for e in errors_for(PAPER_SLIPPAGE_BPS="-5"))


def test_messages_never_contain_values() -> None:
    secret = "super-secret-VALUE-that-must-not-leak"
    errors, warnings = check_env.check({**GOOD, "JWT_SECRET": "short-" + secret[:5], "BOT_API_SECRET": secret})
    assert not any(secret in m or secret[:5] in m for m in errors + warnings)


def test_local_allows_localhost() -> None:
    errors, _ = check_env.check({**GOOD, "DOMAIN": "localhost"}, local=True)
    assert errors == []


def test_parse_env_file_and_permissions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / ".env.prod"
    lines = ["# comment", "", *(f"{k}={v}" for k, v in GOOD.items()), "export CONTACT_EMAIL='privacy@example.com'"]
    path.write_text("\n".join(lines) + "\n")
    assert check_env.parse_env_file(path)["CONTACT_EMAIL"] == "privacy@example.com"

    os.chmod(path, 0o644)
    assert check_env.main([str(path)]) == 1
    assert "chmod 600" in capsys.readouterr().err

    os.chmod(path, 0o600)
    assert check_env.main([str(path)]) == 0


def test_fill_secrets_fills_only_empty_values(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = tmp_path / ".env.prod"
    env.write_text(
        "# comment\nDOMAIN=example.com\nPOSTGRES_PASSWORD=\nREDIS_PASSWORD=keep_this_one_" + "r" * 20 + "\n"
        'JWT_SECRET=""\nTOTP_ENCRYPTION_KEY=\nTELEGRAM_WEBHOOK_PATH=\nFINNHUB_API_KEY=\n'
    )
    env.chmod(0o644)
    assert check_env.main(["--fill-secrets", str(env)]) == 1  # refuses a readable file
    env.chmod(0o600)
    check_env.main(["--fill-secrets", str(env)])
    out = capsys.readouterr().out
    values = check_env.parse_env_file(env)
    assert "generated: POSTGRES_PASSWORD, JWT_SECRET, TOTP_ENCRYPTION_KEY, TELEGRAM_WEBHOOK_PATH" in out
    assert len(values["POSTGRES_PASSWORD"]) >= 24 and check_env.URLSAFE.fullmatch(values["POSTGRES_PASSWORD"])
    assert len(values["JWT_SECRET"]) >= 32
    assert check_env.is_fernet_key(values["TOTP_ENCRYPTION_KEY"])
    assert check_env.WEBHOOK_PATH.fullmatch(values["TELEGRAM_WEBHOOK_PATH"])
    assert values["REDIS_PASSWORD"].startswith("keep_this_one_")  # never overwritten
    assert values["FINNHUB_API_KEY"] == ""  # not a generated secret
    assert env.read_text().startswith("# comment\nDOMAIN=example.com\n")
    for name in ("POSTGRES_PASSWORD", "JWT_SECRET", "TOTP_ENCRYPTION_KEY"):
        assert values[name] not in out  # values are never printed
    assert oct(env.stat().st_mode & 0o777) == "0o600"

    before = env.read_text()
    check_env.main(["--fill-secrets", str(env)])
    assert "generated: nothing" in capsys.readouterr().out
    assert env.read_text() == before


# --- example files --------------------------------------------------------

def _fake(n: int, seed: str) -> str:
    """A random-looking string built at runtime (secret scanners must not see a literal)."""
    import hashlib

    return hashlib.sha256(seed.encode()).hexdigest()[:n].replace("a", "Q")


def test_repo_example_files_hold_placeholders_only() -> None:
    root = Path(__file__).resolve().parents[2]
    files = [root / f for f in check_env.EXAMPLE_FILES]
    assert all(f.is_file() for f in files[:2])
    assert check_env.check_examples([f for f in files if f.is_file()]) == []


def test_placeholders_and_plain_settings_pass(tmp_path: Path) -> None:
    example = tmp_path / ".env.example"
    example.write_text(
        "# Generate with: python3 -c 'import secrets; print(secrets.token_urlsafe(48))'\n"
        "JWT_SECRET=change-me\nPOSTGRES_PASSWORD=change-me-to-a-strong-password\nREDIS_PASSWORD=\n"
        "DATABASE_URL=postgresql+asyncpg://gis:change-me-to-a-strong-password@db:5432/gis\n"
        "REDIS_URL=redis://redis:6379/0\nGHCR_OWNER=your-github-user\nTELEGRAM_BOT_TOKEN=<from BotFather>\n"
        "ACCESS_TOKEN_MINUTES=15\nREFRESH_TOKEN_DAYS=30\nBOT_REQUESTS_PER_MINUTE=30\n"
        "TOTP_ISSUER=Global Investment & Security\nFINNHUB_BASE_URL=https://finnhub.io/api/v1\n"
        "TRUSTED_PROXY_CIDRS=172.30.1.10/32\nREGISTRATION_MODE=invite\nTELEGRAM_BOT_USERNAME=\n"
    )
    assert check_env.check_example(example) == []


@pytest.mark.parametrize(
    ("line", "fragment"),
    [
        (lambda: "FINNHUB_API_KEY=" + _fake(20, "fh"), "FINNHUB_API_KEY must be empty"),
        (lambda: "JWT_SECRET=" + _fake(40, "jwt"), "JWT_SECRET must be empty"),
        (lambda: "TOTP_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(b"k" * 32).decode(), "TOTP_ENCRYPTION_KEY must be empty"),
        (lambda: "TELEGRAM_WEBHOOK_PATH=" + _fake(24, "path"), "TELEGRAM_WEBHOOK_PATH must be empty"),
        (lambda: "DATABASE_URL=postgresql://gis:" + _fake(28, "pg") + "@db/gis", "password in its URL"),
        # a real-looking value under an innocent name is caught by its shape
        (lambda: "NOTES=" + "1234567" + "89:" + "A" * 35, "looks like a Telegram bot token"),
        (lambda: "SOMETHING=" + _fake(32, "x") + "9z", "long random string"),
        (lambda: "# example: " + "1234567" + "89:" + "B" * 35, "a comment contains"),
    ],
)
def test_real_looking_values_fail(tmp_path: Path, line: object, fragment: str) -> None:
    example = tmp_path / ".env.example"
    text = line()  # type: ignore[operator]
    example.write_text(text + "\n")
    problems = check_env.check_example(example)
    assert any(fragment in p for p in problems), problems
    secret = text.split("=", 1)[-1].split(":")[-1]
    assert not any(secret in p for p in problems)  # values are never printed


def test_example_equal_to_a_real_local_value_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    real = "correct-horse-battery-staple"  # a passphrase: no shape check would catch it
    (tmp_path / ".env").write_text(f"BOT_API_SECRET={real}\nJWT_SECRET=change-me\n")
    example = tmp_path / ".env.example"
    example.write_text("JWT_SECRET=change-me\nNOTE=" + real + "\n")
    problems = check_env.check_examples([example])
    assert len(problems) == 1 and "same as a real secret" in problems[0] and "NOTE" in problems[0]
    assert check_env.main(["--examples", str(example)]) == 1
    assert real not in capsys.readouterr().err
