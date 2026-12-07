import httpx
import pytest
import respx

from app.api_client import ApiError, BackendClient, ErrorKind
from app.i18n import t
from tests.conftest import API, SECRET

QUOTE = {"symbol": "AAPL", "price": 345.87, "change": -0.98, "change_pct": -0.28, "high": 350.9, "low": 344.27,
         "prev_close": 346.85, "ts": "2026-12-04T21:00:00Z", "delayed": True, "stale": False,
         "as_of": "2026-12-07T11:00:00Z", "cached": True, "source": "finnhub", "disclaimer": "x"}
PREFS = {"X-User-Language": "uz", "X-User-Timezone": "Asia/Tashkent"}


async def test_success_sends_secret_and_telegram_id(api: BackendClient, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(f"{API}/quote/AAPL").mock(return_value=httpx.Response(200, json=QUOTE, headers=PREFS))
    result = await api.quote(42, "AAPL")
    assert result.data.price == 345.87 and result.data.symbol == "AAPL"
    assert (result.prefs.language, result.prefs.timezone) == ("uz", "Asia/Tashkent")  # type: ignore[union-attr]
    request = route.calls.last.request
    assert request.headers["X-Bot-Secret"] == SECRET and request.headers["X-Telegram-Id"] == "42"
    assert "Authorization" not in request.headers


async def test_symbol_is_url_encoded(api: BackendClient, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(f"{API}/quote/BRK.B").mock(return_value=httpx.Response(200, json=QUOTE | {"symbol": "BRK.B"}))
    await api.quote(42, "BRK.B")
    assert route.called
    respx_mock.get(url__regex=r".*/quote/.*").mock(return_value=httpx.Response(404, json={"code": "symbol_not_found"}))
    with pytest.raises(ApiError):
        await api.quote(42, "../me")  # can't escape the /quote/ path
    assert "%2F" in str(respx_mock.calls.last.request.url)


@pytest.mark.parametrize(
    ("status", "body", "kind", "key"),
    [
        (401, {"detail": "Telegram account is not linked", "code": "not_linked"}, ErrorKind.not_linked, "err_not_linked"),
        (401, {"detail": "Missing bot secret"}, ErrorKind.unavailable, "err_unavailable"),
        (403, {"detail": "Invalid bot secret"}, ErrorKind.unavailable, "err_unavailable"),
        (429, {"detail": "Too many requests", "code": "rate_limited"}, ErrorKind.rate_limited, "err_rate_limited"),
        (404, {"detail": "Symbol not found", "code": "symbol_not_found"}, ErrorKind.not_found, "err_symbol_not_found"),
        (404, {"detail": "Not Found"}, ErrorKind.not_found, "err_not_found"),
        (409, {"detail": "AAPL is already in this watchlist", "code": "already_in_watchlist"}, ErrorKind.conflict,
         "err_already_in_watchlist"),
        (409, {"detail": "x", "code": "alert_limit"}, ErrorKind.conflict, "err_alert_limit"),
        (422, {"detail": "body.threshold: Input should be greater than 0"}, ErrorKind.invalid, "err_invalid"),
        (422, {"detail": "x", "code": "invalid_threshold"}, ErrorKind.invalid, "err_invalid_threshold"),
        (400, {"detail": "x", "code": "invalid_code"}, ErrorKind.invalid, "err_invalid_code"),
        (500, {"detail": "Internal Server Error"}, ErrorKind.unavailable, "err_unavailable"),
        (502, "<html>Bad gateway</html>", ErrorKind.unavailable, "err_unavailable"),
        (503, {"detail": "Market data provider unavailable"}, ErrorKind.unavailable, "err_unavailable"),
        (418, {"detail": "teapot", "code": "some_new_code"}, ErrorKind.unknown, "err_generic"),
    ],
)
async def test_error_mapping(
    api: BackendClient, respx_mock: respx.MockRouter, status: int, body: object, kind: ErrorKind, key: str
) -> None:
    if isinstance(body, dict):
        body = body | {"detail": f"RAW-BACKEND-DETAIL {body['detail']}"}
    response = httpx.Response(status, json=body) if isinstance(body, dict) else httpx.Response(status, text=body)
    respx_mock.get(f"{API}/watchlist").mock(return_value=response)
    with pytest.raises(ApiError) as caught:
        await api.watchlist(42)
    assert caught.value.kind is kind and caught.value.message_key == key
    # Every key resolves to a real, friendly message in every language; never the raw detail.
    for lang in ("en", "uz", "ko", "ru"):
        text = t(lang, caught.value.message_key)
        assert text != caught.value.message_key
        assert "RAW-BACKEND-DETAIL" not in text and "<html>" not in text


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_network_errors_are_unavailable(api: BackendClient, respx_mock: respx.MockRouter, error: Exception) -> None:
    respx_mock.get(f"{API}/market").mock(side_effect=error)
    with pytest.raises(ApiError) as caught:
        await api.market(42)
    assert caught.value.kind is ErrorKind.unavailable
    assert t("en", caught.value.message_key) == "Service temporarily unavailable. Please try again later."


async def test_unexpected_body_is_unavailable(api: BackendClient, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/market").mock(return_value=httpx.Response(200, json={"unexpected": True}))
    with pytest.raises(ApiError) as caught:
        await api.market(42)
    assert caught.value.kind is ErrorKind.unavailable


async def test_errors_carry_user_language(api: BackendClient, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/watchlist/items").mock(
        return_value=httpx.Response(404, json={"code": "symbol_not_found"}, headers=PREFS)
    )
    with pytest.raises(ApiError) as caught:
        await api.add_to_watchlist(42, "NOPE")
    assert caught.value.prefs is not None and caught.value.prefs.language == "uz"


async def test_alert_calls(api: BackendClient, respx_mock: respx.MockRouter) -> None:
    alert = {"id": "5f0c", "symbol": "AAPL", "condition": "price_above", "threshold": 200.0, "is_active": True,
             "current_price": None, "channel": "telegram"}
    create = respx_mock.post(f"{API}/alerts").mock(return_value=httpx.Response(201, json=alert))
    listing = respx_mock.get(f"{API}/alerts").mock(return_value=httpx.Response(200, json={"items": [alert]}))
    patch = respx_mock.patch(f"{API}/alerts/5f0c").mock(return_value=httpx.Response(200, json=alert | {"is_active": False}))
    delete = respx_mock.delete(f"{API}/alerts/5f0c").mock(return_value=httpx.Response(204))

    await api.create_alert(42, "AAPL", "price_above", "200")
    assert create.calls.last.request.content == b'{"symbol":"AAPL","condition":"price_above","threshold":"200"}'
    assert [a.id for a in (await api.alerts(42)).data] == ["5f0c"]
    assert listing.calls.last.request.url.params["active"] == "true"
    assert (await api.set_alert_active(42, "5f0c", False)).data.is_active is False
    assert patch.called
    await api.delete_alert(42, "5f0c")
    assert delete.called
