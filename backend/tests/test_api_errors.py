"""API routes return the right status codes and response shapes for error cases."""

import pytest

from app.market.cache import price_cache

TRADE = "/api/portfolio/trade"


@pytest.fixture(autouse=True)
def seed_prices():
    price_cache._prices.clear()
    price_cache.update("AAPL", 150.0)
    yield
    price_cache._prices.clear()


async def _assert_portfolio_untouched(client):
    resp = await client.get("/api/portfolio")
    assert resp.status_code == 200
    data = resp.json()
    assert data["cash_balance"] == 10000.0
    assert data["positions"] == []
    history = (await client.get("/api/portfolio/history")).json()
    assert history == []


def _assert_error_shape(resp, status: int, contains: str | None = None):
    assert resp.status_code == status
    body = resp.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"]
    if contains:
        assert contains in body["detail"].lower()


# --- Trade: business-rule errors (400 with {"detail": str}) ----------------


@pytest.mark.parametrize("side", ["short", "hold", "", "buyy"])
async def test_trade_bad_side(client, side):
    resp = await client.post(TRADE, json={"ticker": "AAPL", "quantity": 1, "side": side})
    _assert_error_shape(resp, 400, "side")
    await _assert_portfolio_untouched(client)


@pytest.mark.parametrize("side", ["BUY", "Buy"])
async def test_trade_side_is_case_insensitive(client, side):
    resp = await client.post(TRADE, json={"ticker": "AAPL", "quantity": 1, "side": side})
    assert resp.status_code == 200
    assert resp.json()["side"] == "buy"


@pytest.mark.parametrize("quantity", [0, 0.0, -1, -0.5, -1000])
@pytest.mark.parametrize("side", ["buy", "sell"])
async def test_trade_zero_or_negative_quantity(client, quantity, side):
    resp = await client.post(TRADE, json={"ticker": "AAPL", "quantity": quantity, "side": side})
    _assert_error_shape(resp, 400, "quantity")
    await _assert_portfolio_untouched(client)


@pytest.mark.parametrize("side", ["buy", "sell"])
async def test_trade_unknown_ticker(client, side):
    resp = await client.post(TRADE, json={"ticker": "ZZZZ", "quantity": 1, "side": side})
    _assert_error_shape(resp, 400, "no price")
    assert "ZZZZ" in resp.json()["detail"]
    await _assert_portfolio_untouched(client)


async def test_trade_insufficient_cash_shape(client):
    resp = await client.post(TRADE, json={"ticker": "AAPL", "quantity": 1000, "side": "buy"})
    _assert_error_shape(resp, 400, "insufficient cash")
    await _assert_portfolio_untouched(client)


async def test_trade_sell_unowned_shape(client):
    resp = await client.post(TRADE, json={"ticker": "AAPL", "quantity": 1, "side": "sell"})
    _assert_error_shape(resp, 400, "insufficient shares")
    await _assert_portfolio_untouched(client)


# --- Trade: malformed requests (422 validation errors) ---------------------


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"ticker": "AAPL", "side": "buy"},
        {"ticker": "AAPL", "quantity": 1},
        {"quantity": 1, "side": "buy"},
        {"ticker": "AAPL", "quantity": "lots", "side": "buy"},
        {"ticker": "AAPL", "quantity": None, "side": "buy"},
    ],
)
async def test_trade_malformed_body_returns_422(client, payload):
    resp = await client.post(TRADE, json=payload)
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert isinstance(detail, list) and detail
    assert all("loc" in err and "msg" in err for err in detail)
    await _assert_portfolio_untouched(client)


async def test_trade_non_json_body_returns_422(client):
    resp = await client.post(TRADE, content=b"not json", headers={"content-type": "application/json"})
    assert resp.status_code == 422


# --- Success response shapes (contrast with the errors above) --------------


async def test_trade_success_shape(client):
    resp = await client.post(TRADE, json={"ticker": "aapl", "quantity": 2, "side": "buy"})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"id", "ticker", "side", "quantity", "price", "executed_at"}
    assert body["ticker"] == "AAPL"
    assert body["price"] == 150.0


async def test_portfolio_shape(client):
    await client.post(TRADE, json={"ticker": "AAPL", "quantity": 2, "side": "buy"})
    body = (await client.get("/api/portfolio")).json()
    assert set(body) == {"cash_balance", "total_value", "positions"}
    assert set(body["positions"][0]) == {
        "ticker",
        "quantity",
        "avg_cost",
        "current_price",
        "unrealized_pnl",
        "pnl_percent",
    }


async def test_history_shape(client):
    await client.post(TRADE, json={"ticker": "AAPL", "quantity": 2, "side": "buy"})
    history = (await client.get("/api/portfolio/history")).json()
    assert len(history) == 1
    assert set(history[0]) == {"total_value", "recorded_at"}


# --- Method / routing errors -----------------------------------------------


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", TRADE),
        ("DELETE", "/api/portfolio"),
        ("PUT", "/api/watchlist"),
        ("POST", "/api/stream/prices"),
    ],
)
async def test_wrong_method_returns_405(client, method, path):
    resp = await client.request(method, path)
    assert resp.status_code == 405


async def test_unknown_api_route_returns_404(client):
    resp = await client.get("/api/does-not-exist")
    assert resp.status_code == 404
