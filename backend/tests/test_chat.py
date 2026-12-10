"""Tests for the POST /api/chat endpoint in mock mode."""

import os

os.environ["LLM_MOCK"] = "true"

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest_asyncio.fixture
async def client(tmp_path):
    """Async test client with a fresh per-test SQLite DB."""
    import app.database as database

    db_file = str(tmp_path / "test.db")
    database.DB_PATH = db_file
    await database.init_db()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_health(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_chat_greeting(client):
    resp = await client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 200
    data = resp.json()
    assert "FinAlly" in data["message"]
    assert data["trades"] is None
    assert data["watchlist_changes"] is None


async def test_chat_buy_aapl(client):
    """Mock buy always buys 10 shares of the matched ticker at $150."""
    resp = await client.post("/api/chat", json={"message": "buy some AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["trades"] is not None
    assert len(data["trades"]) == 1
    trade = data["trades"][0]
    assert trade["ticker"] == "AAPL"
    assert trade["side"] == "buy"
    assert trade["quantity"] == 10
    # No errors appended
    assert "Errors" not in data["message"]


async def test_chat_sell_insufficient(client):
    """Selling without owning shares should report error in message."""
    resp = await client.post("/api/chat", json={"message": "sell some AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    # Upstream appends errors to message
    assert "Insufficient" in data["message"] or "Errors" in data["message"]


async def test_chat_buy_then_sell(client):
    """Buy then sell should succeed."""
    # Buy first (10 shares at $150 = $1500)
    resp = await client.post("/api/chat", json={"message": "buy some TSLA"})
    data = resp.json()
    assert data["trades"][0]["ticker"] == "TSLA"
    assert "Errors" not in data["message"]

    # Sell (10 shares at avg cost)
    resp = await client.post("/api/chat", json={"message": "sell some TSLA"})
    data = resp.json()
    assert "Insufficient" not in data["message"]


async def test_chat_buy_insufficient_cash(client):
    """Buying more than cash allows should fail. 10 * $150 = $1500, so
    need to exhaust cash first."""
    # Buy 7 times: 7 * 10 * $150 = $10,500 > $10,000
    # First 6 buys: 6 * $1500 = $9000 (leaving $1000)
    for _ in range(6):
        await client.post("/api/chat", json={"message": "buy some AAPL"})

    # 7th buy: $1500 > $1000 remaining
    resp = await client.post("/api/chat", json={"message": "buy some AAPL"})
    data = resp.json()
    assert "Insufficient" in data["message"]


async def test_chat_watchlist_add(client):
    resp = await client.post("/api/chat", json={"message": "add PYPL to watchlist"})
    data = resp.json()
    assert data["watchlist_changes"] is not None
    assert data["watchlist_changes"][0]["ticker"] == "PYPL"
    assert data["watchlist_changes"][0]["action"] == "add"


async def test_chat_watchlist_remove(client):
    resp = await client.post("/api/chat", json={"message": "remove NFLX"})
    data = resp.json()
    assert data["watchlist_changes"] is not None
    assert data["watchlist_changes"][0]["ticker"] == "NFLX"
    assert data["watchlist_changes"][0]["action"] == "remove"


async def test_chat_portfolio_query(client):
    resp = await client.post("/api/chat", json={"message": "show my portfolio"})
    data = resp.json()
    assert "portfolio" in data["message"].lower()
    assert data["trades"] is None


async def test_chat_fallback(client):
    resp = await client.post("/api/chat", json={"message": "random nonsense xyz"})
    data = resp.json()
    assert "trade" in data["message"].lower() or "portfolio" in data["message"].lower()


# ---------------------------------------------------------------------------
# Real (non-mock) LLM path, with LiteLLM's acompletion stubbed out
# ---------------------------------------------------------------------------

import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402

import app.chat as chat_module  # noqa: E402


def _llm_reply(content):
    """Build an object shaped like a LiteLLM ModelResponse."""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


@pytest.fixture
def fake_llm(monkeypatch):
    """Disable mock mode and stub acompletion. Set .content or .error per test."""
    monkeypatch.setenv("LLM_MOCK", "false")
    state = SimpleNamespace(calls=[], content='{"message": "ok"}', error=None)

    async def fake_acompletion(**kwargs):
        state.calls.append(kwargs)
        if state.error is not None:
            raise state.error
        return _llm_reply(state.content)

    monkeypatch.setattr(chat_module, "acompletion", fake_acompletion)
    return state


def _assert_no_additional_properties(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False, node
        for value in node.values():
            _assert_no_additional_properties(value)
    elif isinstance(node, list):
        for item in node:
            _assert_no_additional_properties(item)


async def test_llm_request_uses_structured_outputs_and_cerebras(client, fake_llm):
    resp = await client.post("/api/chat", json={"message": "how am I doing?"})
    assert resp.status_code == 200
    assert resp.json()["message"] == "ok"

    assert len(fake_llm.calls) == 1
    kwargs = fake_llm.calls[0]
    assert kwargs["model"] == "openrouter/openai/gpt-oss-120b"

    # True Structured Outputs: a strict json_schema, not plain JSON mode
    rf = kwargs["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["strict"] is True
    schema = rf["json_schema"]["schema"]
    assert schema["type"] == "object"
    assert schema["required"] == ["message"]
    assert set(schema["properties"]) == {"message", "trades", "watchlist_changes"}
    _assert_no_additional_properties(schema)
    trade_schema = schema["$defs"]["TradeAction"]
    assert trade_schema["properties"]["side"]["enum"] == ["buy", "sell"]
    change_schema = schema["$defs"]["WatchlistChange"]
    assert change_schema["properties"]["action"]["enum"] == ["add", "remove"]

    # Routed to Cerebras on OpenRouter, with no fallback to other providers
    provider = kwargs["extra_body"]["provider"]
    assert provider["only"] == ["cerebras"]
    assert provider["order"] == ["cerebras"]
    assert provider["allow_fallbacks"] is False

    # Prompt carries system prompt, portfolio context and the user message
    messages = kwargs["messages"]
    assert messages[0]["role"] == "system"
    assert "Cash:" in messages[1]["content"]
    assert messages[-1] == {"role": "user", "content": "how am I doing?"}


async def test_llm_trades_and_watchlist_changes_execute(client, fake_llm):
    fake_llm.content = json.dumps(
        {
            "message": "Bought 2 NVDA and added PYPL.",
            "trades": [{"ticker": "NVDA", "side": "buy", "quantity": 2}],
            "watchlist_changes": [{"ticker": "PYPL", "action": "add"}],
        }
    )
    resp = await client.post("/api/chat", json={"message": "buy 2 NVDA, watch PYPL"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"] == "Bought 2 NVDA and added PYPL."
    assert data["trades"] == [{"ticker": "NVDA", "side": "buy", "quantity": 2}]

    portfolio = (await client.get("/api/portfolio")).json()
    assert any(p["ticker"] == "NVDA" for p in portfolio["positions"])
    watchlist = (await client.get("/api/watchlist")).json()
    assert "PYPL" in json.dumps(watchlist)


async def test_llm_failed_trade_validation_reported_in_reply(client, fake_llm):
    fake_llm.content = json.dumps(
        {
            "message": "Selling 5 AAPL.",
            "trades": [{"ticker": "AAPL", "side": "sell", "quantity": 5}],
        }
    )
    resp = await client.post("/api/chat", json={"message": "sell 5 AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"].startswith("Selling 5 AAPL.")
    assert "Insufficient shares" in data["message"]

    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []


@pytest.mark.parametrize(
    "content",
    [
        "this is not json",
        '{"message": "truncated',
        "",
        None,
        "[]",
        '{"trades": []}',  # missing required message
        '{"message": "hi", "trades": [{"ticker": "AAPL", "side": "hold", "quantity": 1}]}',
        '{"message": "hi", "trades": [{"ticker": "AAPL", "side": "buy", "quantity": -5}]}',
        '{"message": "hi", "watchlist_changes": [{"ticker": "AAPL"}]}',
    ],
)
async def test_llm_malformed_reply_degrades_gracefully(client, fake_llm, content):
    fake_llm.content = content
    resp = await client.post("/api/chat", json={"message": "buy AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"] == chat_module.LLM_ERROR_MESSAGE
    assert data["trades"] is None
    assert data["watchlist_changes"] is None

    # Nothing was executed
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["cash_balance"] == 10000.0
    assert portfolio["positions"] == []


async def test_llm_api_error_degrades_gracefully(client, fake_llm):
    fake_llm.error = RuntimeError("OpenRouter unreachable")
    resp = await client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 200
    assert resp.json()["message"] == chat_module.LLM_ERROR_MESSAGE


async def test_mock_mode_does_not_call_llm(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "true")

    async def boom(**kwargs):
        raise AssertionError("acompletion must not be called in mock mode")

    monkeypatch.setattr(chat_module, "acompletion", boom)
    resp = await client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 200
    assert "FinAlly" in resp.json()["message"]
