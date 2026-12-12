"""Tests for GET /api/stream/prices (Server-Sent Events).

httpx's ASGITransport buffers the whole response body, which never ends for
an SSE stream, so these tests drive the ASGI app directly: collect body
chunks until enough events have arrived, then send ``http.disconnect``.
"""

import asyncio
import json
from datetime import datetime

import pytest

from app.main import app
from app.market.cache import price_cache
from app.market.stream import _price_event_generator

SSE_FIELDS = {"ticker", "price", "previous_price", "timestamp", "direction", "change_percent"}


@pytest.fixture(autouse=True)
def seeded_prices():
    price_cache._prices.clear()
    price_cache.update("AAPL", 190.0)
    price_cache.update("AAPL", 191.5)  # up
    price_cache.update("MSFT", 420.0)
    price_cache.update("MSFT", 418.25)  # down
    price_cache.update("JPM", 195.0)  # flat (first observation)
    yield
    price_cache._prices.clear()


async def _read_stream(path: str, min_events: int, timeout: float = 5.0) -> tuple[dict, str]:
    """Run one GET against the ASGI app and return (response start message, body text)."""
    disconnect = asyncio.Event()
    messages: list[dict] = []
    body = bytearray()

    async def receive():
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)
        if message["type"] == "http.response.body":
            body.extend(message.get("body", b""))
            if body.count(b"\r\n\r\n") + body.count(b"\n\n") >= min_events:
                disconnect.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"test"), (b"accept", b"text/event-stream")],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }

    task = asyncio.create_task(app(scope, receive, send))
    try:
        await asyncio.wait_for(disconnect.wait(), timeout=timeout)
        await asyncio.wait_for(task, timeout=timeout)
    finally:
        disconnect.set()
        if not task.done():
            task.cancel()

    start = next(m for m in messages if m["type"] == "http.response.start")
    return start, body.decode()


def _parse_sse(text: str) -> list[dict]:
    """Parse an SSE body into a list of {field: value} dicts (comments dropped)."""
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            name, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            fields[name] = fields[name] + "\n" + value if name in fields else value
        if fields:
            events.append(fields)
    return events


async def test_stream_responds_with_event_stream_headers():
    start, _ = await _read_stream("/api/stream/prices", min_events=3)
    assert start["status"] == 200
    headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    assert headers["content-type"].startswith("text/event-stream")
    assert headers.get("cache-control") in {"no-cache", "no-store"}


async def test_stream_events_are_well_formed_price_events():
    _, body = await _read_stream("/api/stream/prices", min_events=3)
    events = [e for e in _parse_sse(body) if "data" in e]
    assert len(events) >= 3

    for event in events:
        assert event.get("event") == "price"
        payload = json.loads(event["data"])
        assert set(payload) == SSE_FIELDS
        assert isinstance(payload["ticker"], str) and payload["ticker"]
        assert isinstance(payload["price"], (int, float))
        assert isinstance(payload["previous_price"], (int, float))
        assert payload["direction"] in {"up", "down", "flat"}
        datetime.fromisoformat(payload["timestamp"])  # valid ISO-8601


async def test_stream_covers_every_cached_ticker_with_correct_values():
    _, body = await _read_stream("/api/stream/prices", min_events=3)
    by_ticker = {}
    for event in _parse_sse(body):
        if "data" in event:
            payload = json.loads(event["data"])
            by_ticker.setdefault(payload["ticker"], payload)

    assert set(by_ticker) == {"AAPL", "MSFT", "JPM"}
    assert by_ticker["AAPL"]["price"] == 191.5
    assert by_ticker["AAPL"]["previous_price"] == 190.0
    assert by_ticker["AAPL"]["direction"] == "up"
    assert by_ticker["MSFT"]["direction"] == "down"
    assert by_ticker["JPM"]["direction"] == "flat"
    assert by_ticker["JPM"]["price"] == by_ticker["JPM"]["previous_price"] == 195.0


async def test_stream_pushes_new_prices_on_next_tick():
    gen = _price_event_generator()
    try:
        first = [await anext(gen) for _ in range(3)]
        price_cache.update("AAPL", 200.0)
        later = [await anext(gen) for _ in range(3)]
    finally:
        await gen.aclose()

    def aapl(batch):
        return next(json.loads(e["data"]) for e in batch if json.loads(e["data"])["ticker"] == "AAPL")

    assert aapl(first)["price"] == 191.5
    assert aapl(later)["price"] == 200.0
    assert aapl(later)["previous_price"] == 191.5


async def test_generator_waits_quietly_while_cache_is_empty():
    price_cache._prices.clear()
    gen = _price_event_generator()
    try:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(anext(gen), timeout=0.2)
    finally:
        await gen.aclose()
