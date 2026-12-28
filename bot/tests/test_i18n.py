"""Every language says everything, with the same placeholders and valid Telegram HTML."""

import re
import string
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.i18n import CATALOGS, LANGUAGES
from app.main import MENU

EN = CATALOGS["en"]
PLAIN = ("bot_", "btn_", "nav_", "cmd_", "set_", "adm_btn_")  # shown outside HTML messages


def fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class Balanced(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []

    def handle_starttag(self, tag: str, attrs: object) -> None:
        assert tag in {"b", "i", "code", "pre", "a"}, tag
        self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag


@pytest.mark.parametrize("lang", LANGUAGES)
def test_catalog_is_complete(lang: str) -> None:
    catalog = CATALOGS[lang]
    assert set(catalog) == set(EN)
    for key, text in catalog.items():
        assert text.strip(), key
        assert fields(text) == fields(EN[key]), key
        if key.startswith(PLAIN):
            assert not re.search(r"<\w|&\w+;", text), key
        else:
            parser = Balanced()
            parser.feed(text)
            assert not parser.open, key


@pytest.mark.parametrize("lang", LANGUAGES)
def test_telegram_limits(lang: str) -> None:
    catalog = CATALOGS[lang]
    assert len(catalog["bot_description"]) <= 512 and len(catalog["bot_short_description"]) <= 120
    assert all(1 <= len(catalog[f"cmd_{c}"]) <= 256 for c in MENU)
    alerts = [k for k in catalog if k.startswith(("err_", "ask_busy", "slow_down", "adm_locked"))]
    assert all(len(catalog[k]) <= 200 for k in alerts)  # also shown as a pop-up


def test_code_uses_only_existing_keys() -> None:
    source = "\n".join(p.read_text() for p in (Path(__file__).parents[1] / "app").rglob("*.py"))
    used = set(re.findall(r'\bt\(\s*[\w.]+(?:\([^)]*\))?,\s*"(\w+)"', source))
    assert len(used) > 60 and used <= set(EN), used - set(EN)
