"""Tests for the Massive (Polygon.io) client, using recorded fixtures only.

No test here touches the network: HTTP goes through ``httpx.MockTransport``.
"""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.market.cache import PriceCache
from app.market.massive import SNAPSHOT_PATH, MassiveClient, parse_snapshot
from app.market.models import PriceUpdate

FIXTURE = Path(__file__).parent / "fixtures" / "polygon_snapshot.json"


@pytest.fixture
def snapshot() -> dict:
    return json.loads(FIXTURE.read_text())


def _client_returning(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --- parse_snapshot --------------------------------------------------------


def test_parse_prefers_last_trade_price(snapshot):
    assert parse_snapshot(snapshot)["AAPL"] == 189.57


def test_parse_falls_back_to_minute_bar_without_last_trade(snapshot):
    assert parse_snapshot(snapshot)["MSFT"] == 418.1


def test_parse_falls_back_to_previous_close_before_open(snapshot):
    # Pre-market: today's aggregates are all zero, minute bar empty
    assert parse_snapshot(snapshot)["TSLA"] == 251.44


def test_parse_skips_ticker_with_no_usable_price(snapshot):
    assert "NODATA" not in parse_snapshot(snapshot)


def test_parse_returns_exactly_the_priced_tickers(snapshot):
    assert set(parse_snapshot(snapshot)) == {"AAPL", "MSFT", "TSLA"}


def test_parse_day_close_used_when_no_trade_or_minute():
    data = {"tickers": [{"ticker": "V", "day": {"c": 281.3}, "prevDay": {"c": 279.0}}]}
    assert parse_snapshot(data) == {"V": 281.3}


def test_parse_uppercases_tickers():
    data = {"tickers": [{"ticker": "aapl", "lastTrade": {"p": 190.0}}]}
    assert parse_snapshot(data) == {"AAPL": 190.0}


def test_parse_integer_price_becomes_float():
    result = parse_snapshot({"tickers": [{"ticker": "AAPL", "lastTrade": {"p": 190}}]})
    assert result == {"AAPL": 190.0}
    assert isinstance(result["AAPL"], float)


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "nope",
        {},
        {"status": "ERROR", "error": "Unknown API Key"},
        {"tickers": None},
        {"tickers": "AAPL"},
    ],
)
def test_parse_malformed_top_level_returns_empty(data):
    assert parse_snapshot(data) == {}


def test_parse_skips_malformed_entries_but_keeps_good_ones():
    data = {
        "tickers": [
            "garbage",
            {"lastTrade": {"p": 10.0}},  # no ticker
            {"ticker": "", "lastTrade": {"p": 10.0}},
            {"ticker": "BAD1", "lastTrade": {"p": "189.5"}},  # string price
            {"ticker": "BAD2", "lastTrade": {"p": True}},
            {"ticker": "BAD3", "lastTrade": {"p": -5}},
            {"ticker": "BAD4", "lastTrade": None},
            {"ticker": "GOOD", "lastTrade": {"p": 42.5}},
        ]
    }
    assert parse_snapshot(data) == {"GOOD": 42.5}


# --- MassiveClient polling -------------------------------------------------


async def test_poll_writes_shared_price_format(snapshot):
    """Polled prices land in the cache as the same PriceUpdate the simulator produces."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=snapshot)

    cache = PriceCache()
    client = MassiveClient(
        ["AAPL", "MSFT", "TSLA"],
        api_key="test-key",
        cache=cache,
        http_client=_client_returning(handler),
    )
    await client._poll()

    assert len(requests) == 1
    req = requests[0]
    assert req.url.path == SNAPSHOT_PATH
    assert req.url.params["tickers"] == "AAPL,MSFT,TSLA"
    assert req.url.params["apiKey"] == "test-key"

    aapl = cache.get("AAPL")
    assert isinstance(aapl, PriceUpdate)
    assert aapl.ticker == "AAPL"
    assert aapl.price == 189.57
    assert aapl.previous_price == 189.57
    assert aapl.direction == "flat"
    assert aapl.timestamp
    assert {p.ticker for p in cache.get_all()} == {"AAPL", "MSFT", "TSLA"}


async def test_change_percent_is_measured_from_previous_close(snapshot):
    cache = PriceCache()
    client = MassiveClient(
        ["AAPL", "MSFT"],
        api_key="k",
        cache=cache,
        http_client=_client_returning(lambda req: httpx.Response(200, json=snapshot)),
    )
    await client._poll()

    assert cache.get("AAPL").change_percent == 0.86  # 189.57 vs 187.95
    assert cache.get("MSFT").change_percent == -0.5  # 418.10 vs 420.22


async def test_second_poll_tracks_previous_price_and_direction(snapshot):
    responses = [snapshot, json.loads(json.dumps(snapshot))]
    responses[1]["tickers"][0]["lastTrade"]["p"] = 191.0  # AAPL up
    responses[1]["tickers"][1]["min"]["c"] = 417.0  # MSFT down

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=responses.pop(0))

    cache = PriceCache()
    client = MassiveClient(["AAPL", "MSFT"], api_key="k", cache=cache, http_client=_client_returning(handler))
    await client._poll()
    await client._poll()

    aapl, msft = cache.get("AAPL"), cache.get("MSFT")
    assert (aapl.previous_price, aapl.price, aapl.direction) == (189.57, 191.0, "up")
    assert (msft.previous_price, msft.price, msft.direction) == (418.1, 417.0, "down")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"status": "ERROR", "error": "Unknown API Key"}),
        httpx.Response(429, json={"status": "ERROR", "error": "Too many requests"}),
        httpx.Response(500, text="Internal Server Error"),
        httpx.Response(200, text="<html>not json</html>"),
    ],
)
async def test_poll_error_responses_leave_cache_untouched(response):
    cache = PriceCache()
    cache.update("AAPL", 100.0)

    client = MassiveClient(
        ["AAPL"], api_key="k", cache=cache, http_client=_client_returning(lambda req: response)
    )
    await client._poll()  # must not raise

    assert cache.get("AAPL").price == 100.0
    assert len(cache.get_all()) == 1


async def test_poll_network_error_does_not_raise():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    cache = PriceCache()
    client = MassiveClient(["AAPL"], api_key="k", cache=cache, http_client=_client_returning(handler))
    await client._poll()
    assert cache.get_all() == []


async def test_run_loop_survives_unexpected_poll_failure(monkeypatch, snapshot):
    """One bad poll must not kill the background task and freeze prices forever."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("unexpected")
        return httpx.Response(200, json=snapshot)

    monkeypatch.setenv("MASSIVE_POLL_INTERVAL", "0")
    cache = PriceCache()
    client = MassiveClient(["AAPL"], api_key="k", cache=cache, http_client=_client_returning(handler))
    await client.start()
    try:
        for _ in range(200):
            if cache.get("AAPL"):
                break
            await asyncio.sleep(0.005)
    finally:
        await client.stop()

    assert calls["n"] >= 2
    assert cache.get("AAPL").price == 189.57


def test_api_key_read_from_environment(monkeypatch):
    monkeypatch.setenv("MASSIVE_API_KEY", "env-key")
    assert MassiveClient(["AAPL"])._api_key == "env-key"


def test_poll_interval_read_from_environment(monkeypatch):
    monkeypatch.setenv("MASSIVE_POLL_INTERVAL", "5")
    assert MassiveClient(["AAPL"], api_key="k")._poll_interval == 5.0
