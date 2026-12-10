"""Massive (Polygon.io) REST API client for real market data."""

import asyncio
import logging
import os
from typing import Any

import httpx

from app.market.cache import PriceCache, price_cache
from app.market.interface import MarketDataProvider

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


class MassiveClient(MarketDataProvider):
    """Polls Polygon.io REST API for live market data."""

    def __init__(
        self,
        tickers: list[str],
        *,
        api_key: str | None = None,
        cache: PriceCache | None = None,
        http_client: httpx.AsyncClient | None = None,
    ):
        self._api_key = api_key if api_key is not None else os.environ["MASSIVE_API_KEY"]
        self._tickers = tickers
        self._poll_interval = float(os.environ.get("MASSIVE_POLL_INTERVAL", DEFAULT_POLL_INTERVAL))
        self._cache = cache if cache is not None else price_cache
        self._task: asyncio.Task | None = None
        self._client: httpx.AsyncClient | None = http_client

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
        """Fetch latest prices for all tickers from Polygon.io snapshot endpoint."""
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

        for ticker, price in parse_snapshot(data).items():
            self._cache.update(ticker, price)
