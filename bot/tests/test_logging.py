import io
import logging

import httpx
import respx

from app.api_client import BackendClient
from app.logging_setup import SecretMaskingFilter, setup_logging
from app.middlewares import callback_name, command_name
from tests.conftest import API, BACKEND, SECRET, TOKEN


def _capture(handler: logging.Handler) -> io.StringIO:
    stream = io.StringIO()
    handler.setStream(stream)  # type: ignore[attr-defined]
    return stream


def test_token_and_secret_are_masked_everywhere() -> None:
    handler = setup_logging("DEBUG", [TOKEN, SECRET])
    stream = _capture(handler)
    log = logging.getLogger("aiogram.test")
    log.info("POST https://api.telegram.org/bot%s/getUpdates", TOKEN)
    log.info("secret header %s", SECRET)
    log.info("another token 123456789:ABCdefGHIjklMNOpqrSTUvwxYZ012345 seen")
    try:
        raise RuntimeError(f"failed with {TOKEN}")
    except RuntimeError:
        log.exception("boom")
    output = stream.getvalue()
    assert TOKEN not in output and SECRET not in output
    assert "ABCdefGHIjklMNOpqrSTUvwxYZ012345" not in output
    assert "bot***/getUpdates" in output and "boom" in output


def test_mask_leaves_normal_text_alone() -> None:
    f = SecretMaskingFilter([TOKEN])
    assert f.mask("12:34:56 /price from telegram_id=42") == "12:34:56 /price from telegram_id=42"


async def test_api_client_logs_no_secret_or_user_input(respx_mock: respx.MockRouter) -> None:
    handler = setup_logging("DEBUG", [TOKEN, SECRET])
    stream = _capture(handler)
    logging.getLogger("httpx").setLevel(logging.DEBUG)  # even with httpx's URL logging on
    respx_mock.get(f"{API}/quote/SECRETSYM").mock(return_value=httpx.Response(503, json={"detail": "x"}))
    client = BackendClient(BACKEND, SECRET)
    try:
        await client.quote(42, "SECRETSYM")
    except Exception:  # noqa: BLE001
        pass
    await client.aclose()
    output = stream.getvalue()
    assert "backend quote -> 503" in output
    assert SECRET not in output


def test_only_command_names_are_logged() -> None:
    assert command_name("/price aapl") == "/price"
    assert command_name("/start ABCD2345") == "/start"  # the link code is not logged
    assert command_name("/alert@gis_bot AAPL > 200") == "/alert"
    assert command_name("my password is hunter2") == "text"
    assert command_name(None) == "non-text"
    assert callback_name("wl:price:AAPL") == "button wl:price"
    assert callback_name("al:pause:5f0c-uuid") == "button al:pause"
