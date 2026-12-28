"""The bot's look and how a screen gets on screen. No Telegram text lives here (see app.i18n).

* `header` puts the GIS mark on every screen; `spark` and `range_bar` draw small text charts from
  real numbers only.
* `show` turns a button press into an updated message. It treats "nothing changed" as success and
  falls back to a new message when the old one can't be edited, so a tap never ends in an error.
* `markdown_to_html` and `split_text` make the AI assistant's answer safe to send.
"""

import re
from collections.abc import Sequence
from html import escape

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

MARK = "◆ <b>GIS</b>"
BLOCKS = "▁▂▃▄▅▆▇█"
MAX_MESSAGE = 3500  # Telegram's limit is 4096; leave room for a header and footer


def header(title: str) -> str:
    """'◆ GIS ┃ title': the first line of every screen."""
    return f"{MARK} ┃ {title}"


def spark(values: Sequence[float], width: int = 20) -> str:
    """A one-line chart, oldest to newest. Empty for fewer than two values."""
    if len(values) < 2:
        return ""
    if len(values) > width:  # evenly spaced, always keeping the first and the last
        step = (len(values) - 1) / (width - 1)
        values = [values[round(i * step)] for i in range(width)]
    low, high = min(values), max(values)
    if high == low:
        return BLOCKS[3] * len(values)
    return "".join(BLOCKS[round((v - low) / (high - low) * (len(BLOCKS) - 1))] for v in values)


def range_bar(low: float | None, high: float | None, value: float, width: int = 10) -> str:
    """Where `value` sits between low and high: '━━━●━━━━━━'. Empty if the range is unknown."""
    if low is None or high is None or high <= low:
        return ""
    position = round(min(max((value - low) / (high - low), 0), 1) * (width - 1))
    return "━" * position + "●" + "━" * (width - 1 - position)


# --- sending -----------------------------------------------------------------------------------


def is_unchanged(exc: TelegramBadRequest) -> bool:
    return "message is not modified" in exc.message.lower()


async def show(callback: CallbackQuery, text: str, keyboard: InlineKeyboardMarkup | None = None) -> None:
    """Replace the pressed message with this screen (or send it, if that message can't be edited)."""
    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_text(text, reply_markup=keyboard)
            return
        except TelegramBadRequest as exc:
            if is_unchanged(exc):
                return
    # Older than 48 hours, deleted, or not a text message.
    assert callback.bot is not None
    await callback.bot.send_message(callback.from_user.id, text, reply_markup=keyboard)


# --- the assistant's Markdown ------------------------------------------------------------------

_CODE_RE = re.compile(r"```[^\n`]*\n?(.*?)```|`([^`\n]+)`", re.DOTALL)
_BOLD_RE = re.compile(r"\*\*(?=\S)([^\n]+?)(?<=\S)\*\*")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.MULTILINE)
_BULLET_RE = re.compile(r"^(\s*)[-*]\s+", re.MULTILINE)


def markdown_to_html(text: str) -> str:
    """Bold, headings, bullets and code as Telegram HTML; everything else is escaped text.

    Code is taken out first, so the tags can never overlap.
    """
    codes: list[str] = []

    def keep(match: re.Match[str]) -> str:
        block, inline = match.group(1), match.group(2)
        codes.append(f"<pre>{escape(block.strip(), quote=False)}</pre>" if block is not None
                     else f"<code>{escape(inline, quote=False)}</code>")
        return f"\x00{len(codes) - 1}\x00"

    out = escape(_CODE_RE.sub(keep, text.replace("\x00", "")), quote=False)
    out = _HEADING_RE.sub(lambda m: f"<b>{m.group(1).replace('**', '')}</b>", out)
    out = _BULLET_RE.sub(r"\1• ", out)
    out = "\n".join(line if line.startswith("<b>") and line.endswith("</b>") else _BOLD_RE.sub(r"<b>\1</b>", line)
                    for line in out.split("\n"))
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], out)


def split_text(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    """Cut long text into messages, at a blank line, a line end or a space where possible."""
    parts = []
    rest = text.strip()
    while len(rest) > limit:
        cut = max(rest.rfind("\n\n", 0, limit), 0) or max(rest.rfind("\n", 0, limit), 0) or rest.rfind(" ", 0, limit)
        if cut <= limit // 4:
            cut = limit
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return [*parts, rest] if rest or not parts else parts
