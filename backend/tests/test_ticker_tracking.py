"""Providers track a dynamic ticker set: the watchlist plus held positions (fin-uqd.9)."""

import json

import httpx
import pytest
import pytest_asyncio

from app.database import DEFAULT_TICKERS, get_db
from app.market.cache import PriceCache, price_cache
from app.market.massive import MassiveClient
from app.market.provider import create_provider
from app.market.simulator import (
    TICKER_CONFIG,
    UNKNOWN_SEED_MAX,
    UNKNOWN_SEED_MIN,
    Simulator,
    ticker_params,
)
from app.market.stream import _price_event_generator
from app.market.tracking import (
    get_active_provider,
    load_tracked_tickers,
    set_active_provider,
    sync_tracked_tickers,
)


def _cached(cache: PriceCache = price_cache) -> set[str]:
    return {u.ticker for u in cache.get_all()}


# --- Simulator -------------------------------------------------------------


def test_unknown_ticker_gets_plausible_deterministic_params():
    params = ticker_params("PYPL")
    assert UNKNOWN_SEED_MIN <= params["seed"] <= UNKNOWN_SEED_MAX
    assert 0 < params["vol"] < 1
    assert ticker_params("PYPL") == params
    assert ticker_params("AAPL") == TICKER_CONFIG["AAPL"]


def test_simulator_accepts_initial_tickers_including_unknown():
    sim = Simulator(cache=PriceCache(), tickers=["aapl", "PYPL"])
    assert sim.get_tickers() == ["AAPL", "PYPL"]
    sim._step()  # correlation matrix sized for both tickers


def test_simulator_defaults_to_ticker_config():
    assert set(Simulator(cache=PriceCache()).get_tickers()) == set(TICKER_CONFIG)


async def test_simulator_add_ticker_prices_it_immediately_and_steps_it():
    cache = PriceCache()
    sim = Simulator(cache=cache, tickers=["AAPL"])
    await sim.start()
    try:
        sim.add_ticker("pypl")
        assert "PYPL" in sim.get_tickers()
        assert cache.get("PYPL").price == round(ticker_params("PYPL")["seed"], 2)
        sim._step()
        assert cache.get("PYPL").price > 0
    finally:
        await sim.stop()


def test_simulator_add_before_start_waits_for_start_to_cache():
    cache = PriceCache()
    sim = Simulator(cache=cache, tickers=[])
    sim.add_ticker("PYPL")
    assert cache.get("PYPL") is None
    assert sim.get_tickers() == ["PYPL"]


async def test_simulator_add_existing_ticker_is_noop():
    cache = PriceCache()
    sim = Simulator(cache=cache, tickers=["AAPL"])
    await sim.start()
    try:
        sim._prices["AAPL"] = 123.0
        sim.add_ticker("AAPL")
        assert sim.get_tickers() == ["AAPL"]
        assert sim._prices["AAPL"] == 123.0
    finally:
        await sim.stop()


async def test_simulator_remove_ticker_stops_updates_and_prunes_cache():
    cache = PriceCache()
    sim = Simulator(cache=cache, tickers=["AAPL", "NFLX"])
    await sim.start()
    try:
        sim.remove_ticker("nflx")
        assert sim.get_tickers() == ["AAPL"]
        assert cache.get("NFLX") is None
        sim._step()
        assert _cached(cache) == {"AAPL"}
        sim.remove_ticker("NFLX")  # second removal is a no-op
    finally:
        await sim.stop()


def test_simulator_with_no_tickers_steps_safely():
    cache = PriceCache()
    sim = Simulator(cache=cache, tickers=["AAPL"])
    sim.remove_ticker("AAPL")
    sim._step()
    assert cache.get_all() == []


def test_set_tickers_adds_missing_and_removes_extra():
    sim = Simulator(cache=PriceCache(), tickers=["AAPL", "NFLX"])
    sim.set_tickers(["aapl", "PYPL", " "])
    assert sorted(sim.get_tickers()) == ["AAPL", "PYPL"]


# --- Massive ---------------------------------------------------------------


def _massive(cache: PriceCache, tickers: list[str], requests: list, payload: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return MassiveClient(tickers, api_key="k", cache=cache, http_client=http)


def _snapshot(prices: dict[str, float]) -> dict:
    return {"tickers": [{"ticker": t, "lastTrade": {"p": p}} for t, p in prices.items()]}


async def test_massive_polls_added_ticker_and_drops_removed_one():
    cache = PriceCache()
    requests: list[httpx.Request] = []
    payload = _snapshot({"AAPL": 190.0, "NFLX": 630.0, "PYPL": 66.0})
    client = _massive(cache, ["AAPL", "NFLX"], requests, payload)

    await client._poll()
    assert _cached(cache) == {"AAPL", "NFLX"}

    client.add_ticker("pypl")
    client.remove_ticker("NFLX")
    assert cache.get("NFLX") is None

    await client._poll()
    assert requests[-1].url.params["tickers"] == "AAPL,PYPL"
    assert _cached(cache) == {"AAPL", "PYPL"}


async def test_massive_ignores_prices_for_untracked_tickers():
    cache = PriceCache()
    requests: list[httpx.Request] = []
    client = _massive(cache, ["AAPL"], requests, _snapshot({"AAPL": 190.0, "NFLX": 630.0}))
    await client._poll()
    assert _cached(cache) == {"AAPL"}


async def test_massive_with_no_tickers_does_not_poll():
    requests: list[httpx.Request] = []
    client = _massive(PriceCache(), ["AAPL"], requests, _snapshot({}))
    client.remove_ticker("AAPL")
    await client._poll()
    assert requests == []


# --- Provider construction ---------------------------------------------------


def test_create_provider_uses_given_tickers(monkeypatch):
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    assert create_provider(["PYPL", "AAPL"]).get_tickers() == ["PYPL", "AAPL"]

    monkeypatch.setenv("MASSIVE_API_KEY", "real-key")
    assert create_provider(["PYPL"]).get_tickers() == ["PYPL"]
    assert create_provider().get_tickers() == DEFAULT_TICKERS


# --- App integration ---------------------------------------------------------


@pytest_asyncio.fixture
async def provider(db):
    """A running simulator on the shared cache, registered as the app's provider."""
    price_cache._prices.clear()
    conn = await get_db()
    try:
        tickers = await load_tracked_tickers(conn)
    finally:
        await conn.close()
    sim = Simulator(tickers=tickers)
    await sim.start()
    set_active_provider(sim)
    yield sim
    set_active_provider(None)
    await sim.stop()
    price_cache._prices.clear()


async def test_load_tracked_tickers_is_watchlist_plus_positions(db):
    conn = await get_db()
    try:
        await conn.execute(
            "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
            "VALUES ('p1', 'default', 'PYPL', 1, 60, 'now')"
        )
        await conn.commit()
        assert await load_tracked_tickers(conn) == sorted({*DEFAULT_TICKERS, "PYPL"})
    finally:
        await conn.close()


async def test_sync_without_active_provider_is_noop(db):
    assert get_active_provider() is None
    conn = await get_db()
    try:
        await sync_tracked_tickers(conn)
    finally:
        await conn.close()


async def test_added_watchlist_ticker_gets_price_and_can_be_traded(client, provider):
    resp = await client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert resp.status_code == 200
    assert resp.json()["price"] is not None

    watchlist = {i["ticker"]: i for i in (await client.get("/api/watchlist")).json()}
    assert watchlist["PYPL"]["price"] > 0

    resp = await client.post(
        "/api/portfolio/trade", json={"ticker": "PYPL", "side": "buy", "quantity": 1}
    )
    assert resp.status_code == 200, resp.text


async def test_added_ticker_appears_in_sse_stream(client, provider):
    await client.post("/api/watchlist", json={"ticker": "PYPL"})
    gen = _price_event_generator()
    try:
        tickers = set()
        for _ in range(len(price_cache.get_all())):
            event = await anext(gen)
            tickers.add(json.loads(event["data"])["ticker"])
    finally:
        await gen.aclose()
    assert "PYPL" in tickers


async def test_removed_watchlist_ticker_stops_streaming(client, provider):
    assert price_cache.get("NFLX") is not None
    resp = await client.delete("/api/watchlist/NFLX")
    assert resp.status_code == 200
    assert "NFLX" not in provider.get_tickers()
    assert price_cache.get("NFLX") is None


async def test_held_ticker_keeps_price_after_leaving_watchlist(client, provider):
    trade = {"ticker": "AAPL", "side": "buy", "quantity": 2}
    assert (await client.post("/api/portfolio/trade", json=trade)).status_code == 200

    await client.delete("/api/watchlist/AAPL")
    assert price_cache.get("AAPL") is not None  # still needed to value/sell the position

    trade["side"] = "sell"
    assert (await client.post("/api/portfolio/trade", json=trade)).status_code == 200
    assert price_cache.get("AAPL") is None  # neither watched nor held any more


@pytest.mark.parametrize(
    ("message", "ticker", "tracked"),
    [("add PYPL to watchlist", "PYPL", True), ("remove NFLX", "NFLX", False)],
)
async def test_chat_watchlist_changes_update_provider(
    client, provider, monkeypatch, message, ticker, tracked
):
    monkeypatch.setenv("LLM_MOCK", "true")
    resp = await client.post("/api/chat", json={"message": message})
    assert resp.json()["watchlist_changes"] == [
        {"ticker": ticker, "action": "add" if tracked else "remove"}
    ]
    assert (ticker in provider.get_tickers()) is tracked
    assert (price_cache.get(ticker) is not None) is tracked
