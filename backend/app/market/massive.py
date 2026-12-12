"""Massive (Polygon.io) REST API client for real market data."""

import asyncio
import logging
import os
from collections.abc import Iterable
from typing import Any

import httpx

from app.market.cache import PriceCache, price_cache
from app.market.interface import MarketDataProvider, normalize_ticker

logger = logging.getLogger(__name__)

POLYGON_BASE_URL = "https://api.polygon.io"
SNAPSHOT_PATH = "/v2/snapshot/locale/us/markets/stocks/tickers"
DEFAULT_POLL_INTERVAL = 15  # seconds (free tier: 5 calls/min)


def _positive_number(value: Any) -> float | None:
    """Return value as a float if it is a positive number, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value > 0 else None


def _extract_price(item: dict) -> float | None:
    """Pick the best available price from one snapshot ticker entry.

    Preference: last trade, then the latest minute bar close, then today's
    close, then the previous day's close (e.g. before the market opens, when
    today's aggregates are still zero).
    """
    for section, key in (("lastTrade", "p"), ("min", "c"), ("day", "c"), ("prevDay", "c")):
        block = item.get(section)
        if isinstance(block, dict):
            price = _positive_number(block.get(key))
            if price is not None:
                return price
    return None


def parse_snapshot(data: Any) -> dict[str, float]:
    """Parse a Polygon snapshot response into ``{ticker: price}``.

    Entries without a ticker or without any usable price are skipped, so a
    partially malformed response still yields the prices it does contain.
    """
    if not isinstance(data, dict):
        return {}
    tickers = data.get("tickers")
    if not isinstance(tickers, list):
        return {}

    prices: dict[str, float] = {}
    for item in tickers:
        if not isinstance(item, dict):
            continue
        ticker = item.get("ticker")
        if not isinstance(ticker, str) or not ticker:
            continue
        price = _extract_price(item)
        if price is not None:
            prices[ticker.upper()] = price
    return prices


def parse_prev_closes(data: Any) -> dict[str, float]:
    """Parse a Polygon snapshot response into ``{ticker: previous day close}``.

    This is the baseline for the daily change. Entries without a ticker or a
    usable ``prevDay.c`` are skipped.
    """
    if not isinstance(data, dict):
        return {}
    tickers = data.get("tickers")
    if not isinstance(tickers, list):
        return {}

    closes: dict[str, float] = {}
    for item in tickers:
        if not isinstance(item, dict):
            continue
        ticker = item.get("ticker")
        prev_day = item.get("prevDay")
        if not isinstance(ticker, str) or not ticker or not isinstance(prev_day, dict):
            continue
        close = _positive_number(prev_day.get("c"))
        if close is not None:
            closes[ticker.upper()] = close
    return closes


class MassiveClient(MarketDataProvider):
    """Polls Polygon.io REST API for live market data."""

    def __init__(
        self,
        tickers: Iterable[str],
        *,
        api_key: str | None = None,
        cache: PriceCache | None = None,
        http_client: httpx.AsyncClient | None = None,
    ):
        self._api_key = api_key if api_key is not None else os.environ["MASSIVE_API_KEY"]
        self._tickers: list[str] = []
        for ticker in tickers:
            self.add_ticker(ticker)
        self._poll_interval = float(os.environ.get("MASSIVE_POLL_INTERVAL", DEFAULT_POLL_INTERVAL))
        self._cache = cache if cache is not None else price_cache
        self._task: asyncio.Task | None = None
        self._client: httpx.AsyncClient | None = http_client

    def get_tickers(self) -> list[str]:
        return list(self._tickers)

    def add_ticker(self, ticker: str) -> None:
        """Include ``ticker`` in the next poll."""
        ticker = normalize_ticker(ticker)
        if ticker and ticker not in self._tickers:
            self._tickers.append(ticker)

    def remove_ticker(self, ticker: str) -> None:
        """Stop polling ``ticker`` and drop it from the cache."""
        ticker = normalize_ticker(ticker)
        if ticker in self._tickers:
            self._tickers.remove(ticker)
        self._cache.remove(ticker)

    async def start(self) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0)
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _run(self) -> None:
        """Poll loop. A failed poll is logged and retried on the next tick."""
        while True:
            try:
                await self._poll()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Massive API poll raised unexpectedly")
            await asyncio.sleep(self._poll_interval)

    async def _poll(self) -> None:
        """Fetch latest prices for all tracked tickers from the snapshot endpoint."""
        if not self._tickers:
            # An empty ``tickers`` param would make Polygon return every symbol.
            return
        url = f"{POLYGON_BASE_URL}{SNAPSHOT_PATH}"
        params = {"tickers": ",".join(self._tickers), "apiKey": self._api_key}

        try:
            resp = await self._client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            logger.error("Massive API poll failed: %s", e)
            return
        except ValueError as e:
            logger.error("Massive API returned invalid JSON: %s", e)
            return

        # Skip tickers removed while the request was in flight.
        tracked = set(self._tickers)
        prev_closes = parse_prev_closes(data)
        for ticker, price in parse_snapshot(data).items():
            if ticker in tracked:
                self._cache.update(ticker, price, reference_price=prev_closes.get(ticker))
