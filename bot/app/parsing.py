"""Pure functions that turn command arguments into validated values (or None).

The backend validates everything again; this only gives users a quick, friendly answer.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.models import Condition

LANGUAGES = ("en", "uz", "ko", "ru")
SYMBOL_PATTERN = r"^[A-Z0-9][A-Z0-9.\-]{0,15}$"
_SYMBOL_RE = re.compile(SYMBOL_PATTERN)
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_ALERT_RE = re.compile(
    rf"""^\$?(?P<symbol>[A-Za-z0-9][A-Za-z0-9.\-]{{0,15}}?)\s*
        (?:
            (?P<op>[<>])\s*\$?(?P<price>{_NUMBER})
          | (?P<sign>[+-])\s*(?P<pct>{_NUMBER})\s*%
        )$""",
    re.VERBOSE,
)
_CODE_RE = re.compile(r"^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{8}$")
MAX_DECIMALS = 4


@dataclass(frozen=True)
class AlertRequest:
    symbol: str
    condition: Condition
    threshold: Decimal


def parse_symbol(text: str | None) -> str | None:
    """'aapl' / '$AAPL' / ' BRK.B ' -> upper-case symbol; None for anything else."""
    if not text:
        return None
    candidate = text.strip().lstrip("$").upper()
    return candidate if _SYMBOL_RE.fullmatch(candidate) else None


def parse_number(raw: str) -> Decimal | None:
    """A positive number with at most MAX_DECIMALS decimals, else None."""
    try:
        value = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0 or -value.as_tuple().exponent > MAX_DECIMALS:  # type: ignore[operator]
        return None
    return value


def parse_alert(text: str | None) -> AlertRequest | None:
    """Parse '/alert' arguments:

        AAPL > 200  -> price_above 200        AAPL +5%  -> pct_change_up 5
        AAPL < 180  -> price_below 180        AAPL -5%  -> pct_change_down 5
    """
    if not text:
        return None
    match = _ALERT_RE.fullmatch(text.strip())
    if match is None:
        return None
    symbol = parse_symbol(match["symbol"])
    if symbol is None:
        return None
    if match["op"]:
        value = parse_number(match["price"])
        condition: Condition = "price_above" if match["op"] == ">" else "price_below"
    else:
        value = parse_number(match["pct"])
        condition = "pct_change_up" if match["sign"] == "+" else "pct_change_down"
    if value is None:
        return None
    return AlertRequest(symbol=symbol, condition=condition, threshold=value)


def parse_link_code(text: str | None) -> str | None:
    """An 8-character link code (case-insensitive, dashes and spaces ignored)."""
    if not text:
        return None
    code = text.strip().upper().replace("-", "").replace(" ", "")
    return code if _CODE_RE.fullmatch(code) else None


def parse_language(text: str | None) -> str | None:
    code = (text or "").strip().lower()
    return code if code in LANGUAGES else None


MAX_QTY = 1_000_000


@dataclass(frozen=True)
class TradeRequest:
    symbol: str
    qty: int


def parse_trade(text: str | None) -> TradeRequest | None:
    """'AAPL 10' / 'aapl 1,000' -> TradeRequest; whole shares from 1 to MAX_QTY, else None."""
    parts = (text or "").split()
    if len(parts) != 2:
        return None
    symbol = parse_symbol(parts[0])
    raw = parts[1].replace(",", "")
    if symbol is None or not raw.isdigit():
        return None
    qty = int(raw)
    return TradeRequest(symbol, qty) if 1 <= qty <= MAX_QTY else None


def parse_order_id(text: str | None) -> int | None:
    """'/cancel 42' or '#42' -> 42."""
    raw = (text or "").strip().lstrip("#")
    return int(raw) if raw.isdigit() and 0 < int(raw) < 2**63 else None
