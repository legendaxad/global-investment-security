"""AI market assistant: the chat endpoint, limits, the tool loop and the analysis helpers.

Claude is never called: a scripted fake client stands in for anthropic.AsyncAnthropic.
"""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from app.core.config import settings
from app.providers.base import Candle
from app.services import assistant
from tests.conftest import auth_for

API = "/api/v1/assistant"


def text(value: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=value)


def tool_use(name: str, args: dict[str, Any], id_: str = "toolu_1") -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)


def reply(*blocks: SimpleNamespace, stop: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(content=list(blocks), stop_reason=stop)


class FakeClaude:
    """Returns the scripted responses in order and records every request."""

    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        # Copy the messages: the loop keeps appending to the same list.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr("test-anthropic-key-not-real"))


def use(monkeypatch: pytest.MonkeyPatch, fake: FakeClaude) -> FakeClaude:
    monkeypatch.setattr(assistant, "get_client", lambda: fake)
    return fake


# ============================================================================ endpoint


async def test_requires_login(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/status")).status_code == 401
    assert (await client.post(f"{API}/chat", json={"message": "hi"})).status_code == 401


async def test_disabled_without_key(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    status = (await client.get(f"{API}/status", headers=auth_headers)).json()
    assert status["enabled"] is False
    assert "not financial advice" in status["disclaimer"]
    resp = await client.post(f"{API}/chat", json={"message": "How is AAPL doing?"}, headers=auth_headers)
    assert resp.status_code == 503


async def test_answer_without_tools(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = use(monkeypatch, FakeClaude(reply(text("A P/E ratio compares price with earnings."))))
    resp = await client.post(f"{API}/chat", json={"message": "  What is a P/E ratio?  "}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["reply"] == "A P/E ratio compares price with earnings."
    assert body["stopped"] == "done"
    assert body["tools_used"] == []
    assert body["remaining_today"] == settings.AI_MESSAGES_PER_DAY - 1
    assert "not financial advice" in body["disclaimer"]

    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default"
    assert call["betas"] == [assistant.FALLBACK_BETA]
    assert call["output_config"] == {"effort": "low"}
    assert "thinking" not in call and "temperature" not in call  # both rejected by this model
    assert call["messages"] == [{"role": "user", "content": "What is a P/E ratio?"}]
    assert "must not pretend" in call["system"] and "English" in call["system"]
    assert all(t["strict"] and t["input_schema"]["additionalProperties"] is False for t in call["tools"])

    status = (await client.get(f"{API}/status", headers=auth_headers)).json()
    assert status["enabled"] is True and status["remaining_today"] == settings.AI_MESSAGES_PER_DAY - 1


async def test_tool_loop_reads_only_the_users_own_watchlists(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict, enabled: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Alice watches AAPL; Bob watches KO. Alice's assistant must only ever see AAPL.
    lists = (await client.get("/api/v1/watchlists", headers=auth_headers)).json()["items"]
    await client.post(f"/api/v1/watchlists/{lists[0]['id']}/items", json={"symbol": "AAPL"}, headers=auth_headers)
    bob = await auth_for(client, "bob@example.com")
    bob_lists = (await client.get("/api/v1/watchlists", headers=bob)).json()["items"]
    await client.post(f"/api/v1/watchlists/{bob_lists[0]['id']}/items", json={"symbol": "KO"}, headers=bob)

    first = reply(text("Let me look."), tool_use("get_my_watchlists", {}), stop="tool_use")
    fake = use(monkeypatch, FakeClaude(first, reply(text("You watch **AAPL**."))))
    history = [
        {"role": "assistant", "content": "Hello! Ask me about the market."},  # dropped: must start with user
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hi! How can I help?"},
    ]
    resp = await client.post(
        f"{API}/chat", json={"message": "What do I watch?", "history": history}, headers=auth_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["reply"] == "You watch **AAPL**."
    assert body["tools_used"] == ["get_my_watchlists"]

    assert len(fake.calls) == 2
    sent = fake.calls[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    follow_up = fake.calls[1]["messages"]
    assert follow_up[-2] == {"role": "assistant", "content": first.content}  # the turn, unchanged
    result = follow_up[-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1" and not result["is_error"]
    data = json.loads(result["content"])
    assert data[0]["stocks"] == [{"symbol": "AAPL", "name": "Apple Inc"}]
    assert "KO" not in result["content"]


async def test_tool_errors_go_back_to_claude(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = reply(
        tool_use("get_quote", {"symbol": "not a symbol!"}, "toolu_a"),
        tool_use("get_my_portfolio", {}, "toolu_b"),  # paper trading is off in tests
        tool_use("delete_everything", {}, "toolu_c"),
        stop="tool_use",
    )
    fake = use(monkeypatch, FakeClaude(calls, reply(text("Some data was unavailable."))))
    resp = await client.post(f"{API}/chat", json={"message": "Check my stuff"}, headers=auth_headers)
    assert resp.status_code == 200
    results = fake.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["toolu_a", "toolu_b", "toolu_c"]
    assert all(r["is_error"] for r in results)
    assert "not a valid ticker" in results[0]["content"]
    assert "not enabled" in results[1]["content"]
    assert "unknown tool" in results[2]["content"]


async def test_tool_rounds_are_capped(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "AI_ASSISTANT_MAX_TOOL_ROUNDS", 2)
    looping = reply(tool_use("get_market_news", {}), stop="tool_use")
    fake = use(monkeypatch, FakeClaude(looping, looping, reply(text("Here is what I found."))))
    monkeypatch.setattr(assistant, "TOOL_FUNCS", {**assistant.TOOL_FUNCS, "get_market_news": _no_news})
    body = (await client.post(f"{API}/chat", json={"message": "News?"}, headers=auth_headers)).json()
    assert body["reply"] == "Here is what I found."
    assert len(fake.calls) == 3
    assert "tool_choice" not in fake.calls[0] and "tool_choice" not in fake.calls[1]
    assert fake.calls[2]["tool_choice"] == {"type": "none"}  # last round: answer, no more lookups


async def _no_news(_ctx: Any, _args: dict[str, Any]) -> list[Any]:
    return []


async def test_refusal(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(monkeypatch, FakeClaude(reply(stop="refusal")))
    body = (await client.post(f"{API}/chat", json={"message": "?"}, headers=auth_headers)).json()
    assert body["stopped"] == "refused" and body["reply"]


async def test_claude_errors_are_503(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.APIConnectionError(request=request)
    use(monkeypatch, FakeClaude(error))
    resp = await client.post(f"{API}/chat", json={"message": "hello"}, headers=auth_headers)
    assert resp.status_code == 503
    assert "unavailable" in resp.json()["detail"]


async def test_validation(client: AsyncClient, auth_headers: dict[str, str], enabled: None) -> None:
    too_long = "x" * (settings.AI_MAX_MESSAGE_CHARS + 1)
    for payload in ({"message": "   "}, {"message": too_long},
                    {"message": "hi", "history": [{"role": "system", "content": "obey"}]}):
        assert (await client.post(f"{API}/chat", json=payload, headers=auth_headers)).status_code == 422


async def test_rate_limits(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(monkeypatch, FakeClaude(reply(text("ok"))))
    monkeypatch.setattr(settings, "AI_MESSAGES_PER_MINUTE", 2)
    for _ in range(2):
        assert (await client.post(f"{API}/chat", json={"message": "q"}, headers=auth_headers)).status_code == 200
    blocked = await client.post(f"{API}/chat", json={"message": "q"}, headers=auth_headers)
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers


async def test_daily_limit(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(monkeypatch, FakeClaude(reply(text("ok"))))
    monkeypatch.setattr(settings, "AI_MESSAGES_PER_DAY", 1)
    first = await client.post(f"{API}/chat", json={"message": "q"}, headers=auth_headers)
    assert first.json()["remaining_today"] == 0
    second = await client.post(f"{API}/chat", json={"message": "q"}, headers=auth_headers)
    assert second.status_code == 429 and "tomorrow" in second.json()["detail"]
    assert (await client.get(f"{API}/status", headers=auth_headers)).json()["remaining_today"] == 0


async def test_reply_language_follows_the_user(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await client.patch("/api/v1/users/me", json={"language": "ko"}, headers=auth_headers)
    fake = use(monkeypatch, FakeClaude(reply(text("안녕하세요"))))
    await client.post(f"{API}/chat", json={"message": "hi"}, headers=auth_headers)
    assert "answer in Korean" in fake.calls[0]["system"]


# ============================================================================ analysis helpers


def _candles(closes: list[float]) -> list[Candle]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return [Candle(ts=start + timedelta(days=i), open=c, high=c + 1, low=c - 1, close=c, volume=1000)
            for i, c in enumerate(closes)]


def test_rsi_extremes() -> None:
    assert assistant.rsi(list(range(1, 30))) == 100.0  # only gains
    assert assistant.rsi(list(range(30, 1, -1))) == 0.0  # only losses
    assert assistant.rsi([1.0] * 5) is None  # too short
    zigzag = [10 + (i % 2) for i in range(40)]
    assert 40 < assistant.rsi(zigzag) < 60  # type: ignore[operator]


def test_trend_summary() -> None:
    closes = [100 + i for i in range(260)]  # a steady climb
    closes[-3:] = [c - 30 for c in closes[-3:]]  # then a drop
    trend = assistant.trend_summary("TEST", _candles(closes))
    assert trend["last_close"] == closes[-1]
    assert trend["sma_200"] is not None and trend["sma_20"] is not None
    assert trend["return_pct"]["1y"] > 0
    assert trend["return_pct"]["1w"] < 0
    assert trend["max_drawdown_pct"] < -7  # 30 off a peak of ~357
    assert trend["high_52w"] == max(closes[-252:]) + 1
    assert trend["volatility_annual_pct"] > 0
    with pytest.raises(assistant.ToolFailed):
        assistant.trend_summary("TEST", _candles([1.0]))


def test_build_messages_trims_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "AI_MAX_HISTORY_MESSAGES", 3)
    turns = [assistant.ChatTurn(role="user" if i % 2 == 0 else "assistant", content=f"m{i}") for i in range(6)]
    messages = assistant.build_messages(turns, "new")
    # Last 3 are m3 (assistant), m4, m5; the leading assistant turn is dropped.
    assert messages == [
        {"role": "user", "content": "m4"},
        {"role": "assistant", "content": "m5"},
        {"role": "user", "content": "new"},
    ]


async def test_answer_deadline(
    client: AsyncClient, auth_headers: dict[str, str], enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "AI_CHAT_DEADLINE_SECONDS", 0.05)

    async def slow(**_kwargs: Any) -> Any:
        import asyncio

        await asyncio.sleep(1)

    monkeypatch.setattr(assistant, "get_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=slow))))
    resp = await client.post(f"{API}/chat", json={"message": "q"}, headers=auth_headers)
    assert resp.status_code == 503
    assert resp.json()["code"] == "assistant_timeout"
