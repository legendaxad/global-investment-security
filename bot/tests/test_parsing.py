from decimal import Decimal

import pytest

from app.parsing import AlertRequest, parse_alert, parse_language, parse_link_code, parse_symbol


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("AAPL > 200", AlertRequest("AAPL", "price_above", Decimal("200"))),
        ("AAPL < 180", AlertRequest("AAPL", "price_below", Decimal("180"))),
        ("AAPL +5%", AlertRequest("AAPL", "pct_change_up", Decimal("5"))),
        ("AAPL -5%", AlertRequest("AAPL", "pct_change_down", Decimal("5"))),
        # spacing, case and small variations
        ("aapl>200", AlertRequest("AAPL", "price_above", Decimal("200"))),
        ("  msft   <   99.5  ", AlertRequest("MSFT", "price_below", Decimal("99.5"))),
        ("AAPL + 2.5 %", AlertRequest("AAPL", "pct_change_up", Decimal("2.5"))),
        ("AAPL-5%", AlertRequest("AAPL", "pct_change_down", Decimal("5"))),
        ("$AAPL > $1,200.25", AlertRequest("AAPL", "price_above", Decimal("1200.25"))),
        ("brk.b > 400", AlertRequest("BRK.B", "price_above", Decimal("400"))),
        ("BRK-B -3%", AlertRequest("BRK-B", "pct_change_down", Decimal("3"))),
        ("AAPL > 1", AlertRequest("AAPL", "price_above", Decimal("1"))),
    ],
)
def test_parse_alert_valid(text: str, expected: AlertRequest) -> None:
    assert parse_alert(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "AAPL",
        "AAPL 200",
        "AAPL >",
        "> 200",
        "AAPL = 200",
        "AAPL >= 200",
        "AAPL > -5",
        "AAPL > 0",
        "AAPL +0%",
        "AAPL 5%",
        "AAPL +5",
        "AAPL > 1.23456",  # more than 4 decimals
        "AAPL > abc",
        "AAPL MSFT > 5",
        "AAPL; DROP > 5",
        "<b>AAPL</b> > 5",
        "TOOLONGSYMBOLNAME1 > 5",
        "AAPL > 1,00",
        "AAPL +5%%",
    ],
)
def test_parse_alert_invalid(text: str | None) -> None:
    assert parse_alert(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [("AAPL", "AAPL"), ("aapl", "AAPL"), (" $msft ", "MSFT"), ("BRK.B", "BRK.B"), ("brk-b", "BRK-B")],
)
def test_parse_symbol_valid(text: str, expected: str) -> None:
    assert parse_symbol(text) == expected


@pytest.mark.parametrize("text", [None, "", "  ", "AAPL MSFT", "AA$PL", ".AAPL", "-", "<b>", "A" * 17, "аapl"])
def test_parse_symbol_invalid(text: str | None) -> None:
    assert parse_symbol(text) is None


def test_parse_link_code() -> None:
    assert parse_link_code("abcd2345") == "ABCD2345"
    assert parse_link_code(" ABCD-2345 ") == "ABCD2345"
    for bad in (None, "", "ABCD234", "ABCD23456", "ABCD0345", "ABCDO345", "ABCD1345", "ABCDI345"):
        assert parse_link_code(bad) is None


def test_parse_language() -> None:
    assert [parse_language(x) for x in ("uz", "KO", " ru ", "en")] == ["uz", "ko", "ru", "en"]
    assert parse_language("fr") is None and parse_language(None) is None
