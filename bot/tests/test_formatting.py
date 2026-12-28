import string
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.formatting import (
    alert_created_message,
    alerts_message,
    fmt_change,
    fmt_compact,
    fmt_money,
    fmt_pct,
    fmt_threshold,
    fmt_time,
    market_message,
    plain,
    price_message,
    watchlist_message,
)
from app.i18n import CATALOGS, normalize_language, t
from app.models import Alert, MarketItem, Overview, Quote, Watchlist, WatchlistItem

QUOTE = Quote(
    symbol="AAPL", price=345.87, change=-0.98, change_pct=-0.2825, high=350.9199, low=344.27,
    prev_close=346.85, ts=datetime(2026, 12, 4, 21, 0, tzinfo=UTC),
)


# --- numbers ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [(345.87, "$345.87"), (1234.5, "$1,234.50"), (0.54321, "$0.5432"), (0, "$0.00"), (-12.3, "-$12.30"),
     (Decimal("200"), "$200.00"), (None, "—")],
)
def test_fmt_money(value: float | None, expected: str) -> None:
    assert fmt_money(value) == expected


def test_fmt_pct_change_compact() -> None:
    assert [fmt_pct(1.25), fmt_pct(-0.2825), fmt_pct(0), fmt_pct(None)] == ["+1.25%", "-0.28%", "0.00%", "—"]
    assert [fmt_change(1.5), fmt_change(-0.98), fmt_change(0)] == ["+1.50", "-0.98", "0.00"]
    assert [fmt_compact(5_026_245_752_490), fmt_compact(1.5e9), fmt_compact(3.5e8), fmt_compact(12_300), fmt_compact(999)] == [
        "5.03T", "1.50B", "350.00M", "12.30K", "999"
    ]


def test_fmt_threshold_and_time() -> None:
    assert fmt_threshold("price_above", 200) == "$200.00"
    assert fmt_threshold("pct_change_up", 5.0) == "5%"
    assert fmt_threshold("pct_change_down", Decimal("2.50")) == "2.5%"
    ts = datetime(2026, 12, 4, 21, 0, tzinfo=UTC)
    assert fmt_time(ts, "Asia/Seoul") == "2026-12-05 06:00 KST"
    assert fmt_time(ts, "Asia/Tashkent") == "2026-12-05 02:00 +05"
    assert fmt_time(ts, "Not/AZone") == "2026-12-04 21:00 UTC"
    assert fmt_time(None, "UTC") == "—"


# --- messages --------------------------------------------------------------------------------


def test_price_message_en() -> None:
    text = price_message(QUOTE, "en", "Asia/Seoul")
    assert text.splitlines()[:4] == [
        "<b>AAPL</b> · <b>$345.87</b>",
        "▼ -0.98 (-0.28%)",
        "Day range: $344.27 – $350.92",
        "Prev. close: $346.85",
    ]
    assert "⏱ Delayed · as of 2026-12-05 06:00 KST" in text
    assert text.endswith("<i>Delayed data. Educational information, not financial advice.</i>")


def test_price_message_uz_and_stale() -> None:
    text = price_message(QUOTE.model_copy(update={"stale": True}), "uz", "Asia/Tashkent")
    assert "Kunlik oraliq: $344.27 – $350.92" in text
    assert "Kechiktirilgan · 2026-12-05 02:00 +05 holatiga" in text
    assert "oxirgi ma’lum narx" in text and "moliyaviy maslahat emas" in text


def test_market_message() -> None:
    overview = Overview(
        items=[MarketItem(symbol="SPY", label="S&P 500", quote=QUOTE.model_copy(update={"symbol": "SPY", "change_pct": 1.5})),
               MarketItem(symbol="QQQ", label="Nasdaq 100", quote=None)],
        as_of=datetime(2026, 12, 4, 21, 0, tzinfo=UTC),
    )
    text = market_message(overview, "en", "UTC")
    assert "<b>SPY</b> · $345.87 ▲ +1.50%  <i>S&amp;P 500</i>" in text
    assert "<b>QQQ</b> · no price" in text


def test_watchlist_message_escapes_names() -> None:
    wl = Watchlist(
        id="w1", name="<My> & list",
        items=[WatchlistItem(symbol="AAPL", name="Apple", exchange="NASDAQ", quote=QUOTE),
               WatchlistItem(symbol="MSFT", name="Microsoft", exchange="NASDAQ", quote=None)],
    )
    text = watchlist_message(wl, "en")
    assert text.startswith("◆ <b>GIS</b> ┃ ⭐ <b>&lt;My&gt; &amp; list</b> (2)")
    assert "<b>AAPL</b> · $345.87 ▼ -0.28%" in text and "<b>MSFT</b> · no price" in text
    empty = watchlist_message(Watchlist(id="w1", name="My Watchlist", items=[]), "uz")
    assert "bo‘sh" in empty


def test_alert_messages() -> None:
    alerts = [
        Alert(id="a1", symbol="AAPL", condition="price_above", threshold=200, is_active=True, current_price=345.87),
        Alert(id="a2", symbol="MSFT", condition="pct_change_down", threshold=5, is_active=True, current_price=None),
    ]
    text = alerts_message(alerts, "en")
    assert "1. AAPL at or above $200.00 · now $345.87" in text
    assert "2. MSFT down 5% or more today · now —" in text
    assert "faol" in alerts_message([], "uz").lower()
    created = alert_created_message(alerts[0], "en")
    assert "Alert set: <b>AAPL at or above $200.00</b>" in created and "$345.87" in created


def test_plain_strips_tags() -> None:
    assert plain("🗑 <b>AAPL</b> removed &amp; gone") == "🗑 AAPL removed & gone"


# --- i18n ------------------------------------------------------------------------------------


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def test_every_english_key_exists_in_uzbek_with_the_same_placeholders() -> None:
    en, uz = CATALOGS["en"], CATALOGS["uz"]
    assert set(en) == set(uz)
    for key in en:
        assert _placeholders(en[key]) == _placeholders(uz[key]), key


@pytest.mark.parametrize("lang", ["ko", "ru"])
def test_other_languages_have_no_extra_keys_or_bad_placeholders(lang: str) -> None:
    catalog = CATALOGS[lang]
    assert set(catalog) <= set(CATALOGS["en"])
    for key, template in catalog.items():
        assert _placeholders(template) == _placeholders(CATALOGS["en"][key]), (lang, key)


def test_lookup_never_crashes() -> None:
    assert t("uz", "lang_set") == "✅ Til: O‘zbekcha"
    assert t("fr", "lang_set") == "✅ Language: English"  # unknown language -> English
    assert t(None, "disclaimer").startswith("Delayed data")
    assert t("ko", "no_such_key") == "no_such_key"
    assert t("ru", "linked") == "linked"  # a missing placeholder value: the key, not an exception
    CATALOGS["ko"]["__test_only__"] = "{oops"
    try:
        assert t("ko", "__test_only__") == "__test_only__"
    finally:
        del CATALOGS["ko"]["__test_only__"]


def test_normalize_language() -> None:
    assert [normalize_language(x) for x in ("uz", "ru-RU", "ko_KR", "EN", "fr", None, "")] == [
        "uz", "ru", "ko", "en", "en", "en", "en"
    ]
