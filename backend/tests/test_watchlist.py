"""Tests for watchlist endpoints: list with prices, add, remove."""

import pytest

from app.database import DEFAULT_TICKERS
from app.market.cache import price_cache


@pytest.fixture(autouse=True)
def clear_prices():
    price_cache._prices.clear()
    yield
    price_cache._prices.clear()


async def _tickers(client) -> list[str]:
    resp = await client.get("/api/watchlist")
    assert resp.status_code == 200
    return [item["ticker"] for item in resp.json()]


# --- GET -------------------------------------------------------------------


async def test_get_returns_default_seed_tickers(client):
    assert sorted(await _tickers(client)) == sorted(DEFAULT_TICKERS)


async def test_get_includes_latest_prices(client):
    price_cache.update("AAPL", 200.0)
    price_cache.update("AAPL", 220.0)
    price_cache.update("AAPL", 210.0)

    resp = await client.get("/api/watchlist")
    assert resp.status_code == 200
    items = {item["ticker"]: item for item in resp.json()}

    aapl = items["AAPL"]
    assert aapl["price"] == 210.0
    assert aapl["previous_price"] == 220.0
    assert aapl["change_percent"] == 5.0


async def test_get_ticker_without_price_has_null_fields(client):
    price_cache.update("AAPL", 200.0)
    items = {item["ticker"]: item for item in (await client.get("/api/watchlist")).json()}

    assert items["MSFT"] == {
        "ticker": "MSFT",
        "price": None,
        "previous_price": None,
        "change_percent": None,
    }


async def test_get_item_shape(client):
    price_cache.update("NVDA", 880.0)
    for item in (await client.get("/api/watchlist")).json():
        assert set(item) == {"ticker", "price", "previous_price", "change_percent"}


# --- POST ------------------------------------------------------------------


async def test_add_ticker(client):
    resp = await client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert resp.status_code == 200
    assert resp.json()["ticker"] == "PYPL"
    assert "PYPL" in await _tickers(client)


async def test_add_normalises_lowercase_and_whitespace(client):
    resp = await client.post("/api/watchlist", json={"ticker": "  pypl "})
    assert resp.status_code == 200
    assert resp.json()["ticker"] == "PYPL"

    tickers = await _tickers(client)
    assert "PYPL" in tickers
    assert "pypl" not in tickers


async def test_add_returns_cached_price(client):
    price_cache.update("PYPL", 60.0)
    price_cache.update("PYPL", 66.0)

    resp = await client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert resp.status_code == 200
    assert resp.json() == {
        "ticker": "PYPL",
        "price": 66.0,
        "previous_price": 60.0,
        "change_percent": 10.0,
    }


async def test_add_duplicate_returns_409(client):
    resp = await client.post("/api/watchlist", json={"ticker": "AAPL"})
    assert resp.status_code == 409
    assert "already" in resp.json()["detail"].lower()
    assert (await _tickers(client)).count("AAPL") == 1


async def test_add_duplicate_differing_only_in_case_returns_409(client):
    resp = await client.post("/api/watchlist", json={"ticker": "aapl"})
    assert resp.status_code == 409
    assert (await _tickers(client)).count("AAPL") == 1


async def test_add_accepts_class_share_symbols(client):
    for symbol in ("BRK.B", "BF-B"):
        resp = await client.post("/api/watchlist", json={"ticker": symbol})
        assert resp.status_code == 200, symbol
        assert resp.json()["ticker"] == symbol


@pytest.mark.parametrize("bad", ["", "   ", "123", "AA PL", "AAPL!", "$TSLA", "TOOLONGTICKER", "../x"])
async def test_add_invalid_ticker_returns_400(client, bad):
    before = await _tickers(client)
    resp = await client.post("/api/watchlist", json={"ticker": bad})
    assert resp.status_code == 400
    assert "detail" in resp.json()
    assert await _tickers(client) == before


async def test_add_missing_ticker_field_returns_422(client):
    resp = await client.post("/api/watchlist", json={})
    assert resp.status_code == 422


async def test_add_non_string_ticker_returns_422(client):
    resp = await client.post("/api/watchlist", json={"ticker": 123})
    assert resp.status_code == 422


# --- DELETE ----------------------------------------------------------------


async def test_remove_ticker(client):
    resp = await client.delete("/api/watchlist/AAPL")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert "AAPL" not in await _tickers(client)


async def test_remove_is_case_insensitive(client):
    resp = await client.delete("/api/watchlist/aapl")
    assert resp.status_code == 200
    assert "AAPL" not in await _tickers(client)


async def test_remove_missing_ticker_returns_404(client):
    resp = await client.delete("/api/watchlist/ZZZZ")
    assert resp.status_code == 404
    assert "not in watchlist" in resp.json()["detail"].lower()


async def test_remove_twice_returns_404_second_time(client):
    assert (await client.delete("/api/watchlist/TSLA")).status_code == 200
    assert (await client.delete("/api/watchlist/TSLA")).status_code == 404


async def test_add_after_remove_succeeds(client):
    assert (await client.delete("/api/watchlist/NFLX")).status_code == 200
    resp = await client.post("/api/watchlist", json={"ticker": "NFLX"})
    assert resp.status_code == 200
    assert "NFLX" in await _tickers(client)
