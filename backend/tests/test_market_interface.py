"""Both market data providers conform to the abstract MarketDataProvider interface."""

import asyncio
import inspect
import json
from pathlib import Path

import httpx
import pytest

from app.market.cache import PriceCache
from app.market.interface import MarketDataProvider
from app.market.massive import MassiveClient
from app.market.models import PriceUpdate
from app.market.provider import create_provider
from app.market.simulator import TICKER_CONFIG, Simulator

FIXTURE = Path(__file__).parent / "fixtures" / "polygon_snapshot.json"
FIXTURE_TICKERS = ["AAPL", "MSFT", "TSLA"]


def _make_simulator(cache: PriceCache) -> MarketDataProvider:
    return Simulator(cache=cache)


def _make_massive(cache: PriceCache) -> MarketDataProvider:
    snapshot = json.loads(FIXTURE.read_text())
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=snapshot)))
    return MassiveClient(FIXTURE_TICKERS, api_key="test-key", cache=cache, http_client=http)


PROVIDERS = {
    "simulator": (_make_simulator, set(TICKER_CONFIG)),
    "massive": (_make_massive, set(FIXTURE_TICKERS)),
}


def test_interface_is_abstract():
    with pytest.raises(TypeError):
        MarketDataProvider()  # type: ignore[abstract]


def test_interface_declares_lifecycle_and_ticker_hooks():
    assert MarketDataProvider.__abstractmethods__ == frozenset(
        {"start", "stop", "add_ticker", "remove_ticker", "get_tickers"}
    )


def test_incomplete_provider_cannot_be_instantiated():
    class StartOnly(MarketDataProvider):
        async def start(self) -> None: ...

    with pytest.raises(TypeError):
        StartOnly()  # type: ignore[abstract]


@pytest.mark.parametrize("cls", [Simulator, MassiveClient])
def test_provider_subclasses_interface(cls):
    assert issubclass(cls, MarketDataProvider)
    assert not inspect.isabstract(cls)


@pytest.mark.parametrize("cls", [Simulator, MassiveClient])
@pytest.mark.parametrize("method", ["start", "stop"])
def test_provider_methods_are_coroutines_with_interface_signature(cls, method):
    impl = getattr(cls, method)
    assert inspect.iscoroutinefunction(impl)
    assert list(inspect.signature(impl).parameters) == ["self"]


@pytest.mark.parametrize("name", PROVIDERS)
async def test_provider_lifecycle_populates_cache_with_price_updates(name):
    factory, expected_tickers = PROVIDERS[name]
    cache = PriceCache()
    provider = factory(cache)
    assert isinstance(provider, MarketDataProvider)

    await provider.start()
    try:
        for _ in range(200):
            if {p.ticker for p in cache.get_all()} >= expected_tickers:
                break
            await asyncio.sleep(0.005)
    finally:
        await provider.stop()

    updates = cache.get_all()
    assert {u.ticker for u in updates} == expected_tickers
    for u in updates:
        assert isinstance(u, PriceUpdate)
        assert u.price > 0
        assert u.previous_price > 0
        assert u.timestamp
        assert u.direction in {"up", "down", "flat"}


@pytest.mark.parametrize("name", PROVIDERS)
async def test_provider_stop_halts_updates(name):
    factory, _ = PROVIDERS[name]
    cache = PriceCache()
    provider = factory(cache)
    await provider.start()
    await asyncio.sleep(0.01)
    await provider.stop()

    snapshot = {u.ticker: u.timestamp for u in cache.get_all()}
    await asyncio.sleep(0.05)
    assert {u.ticker: u.timestamp for u in cache.get_all()} == snapshot


@pytest.mark.parametrize("name", PROVIDERS)
async def test_provider_stop_without_start_is_safe(name):
    factory, _ = PROVIDERS[name]
    await factory(PriceCache()).stop()


def test_create_provider_defaults_to_simulator(monkeypatch):
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    assert isinstance(create_provider(), Simulator)


def test_create_provider_blank_key_uses_simulator(monkeypatch):
    monkeypatch.setenv("MASSIVE_API_KEY", "   ")
    assert isinstance(create_provider(), Simulator)


def test_create_provider_with_key_uses_massive(monkeypatch):
    monkeypatch.setenv("MASSIVE_API_KEY", "real-key")
    provider = create_provider()
    assert isinstance(provider, MassiveClient)
    assert isinstance(provider, MarketDataProvider)
