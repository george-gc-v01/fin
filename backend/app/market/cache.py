"""Shared in-memory price cache."""

import asyncio
from datetime import datetime, timezone

from app.market.models import PriceUpdate


class PriceCache:
    """Thread-safe in-memory cache of latest prices per ticker."""

    def __init__(self):
        self._prices: dict[str, PriceUpdate] = {}
        self._reference: dict[str, float] = {}
        self._event = asyncio.Event()

    def update(
        self, ticker: str, price: float, reference_price: float | None = None
    ) -> PriceUpdate:
        """Update price for a ticker and return the PriceUpdate.

        ``reference_price`` is the baseline for the daily ``change_percent``
        (e.g. the previous day's close). When omitted, the ticker keeps its
        current baseline, which defaults to the first price cached for it.
        """
        prev = self._prices.get(ticker)
        previous_price = prev.price if prev else price

        if price > previous_price:
            direction = "up"
        elif price < previous_price:
            direction = "down"
        else:
            direction = "flat"

        if reference_price is None:
            reference_price = self._reference.get(ticker, round(price, 2))
        self._reference[ticker] = reference_price
        change_percent = (
            (round(price, 2) - reference_price) / reference_price * 100
            if reference_price
            else 0.0
        )

        update = PriceUpdate(
            ticker=ticker,
            price=round(price, 2),
            previous_price=round(previous_price, 2),
            timestamp=datetime.now(timezone.utc).isoformat(),
            direction=direction,
            change_percent=round(change_percent, 2),
        )
        self._prices[ticker] = update
        self._event.set()
        self._event.clear()
        return update

    def get_all(self) -> list[PriceUpdate]:
        """Return latest prices for all tickers."""
        return list(self._prices.values())

    def get(self, ticker: str) -> PriceUpdate | None:
        """Return latest price for a single ticker."""
        return self._prices.get(ticker)

    def remove(self, ticker: str) -> None:
        """Forget a ticker so it is no longer served or streamed."""
        self._prices.pop(ticker, None)
        self._reference.pop(ticker, None)

    def clear(self) -> None:
        """Forget every ticker, including daily-change baselines."""
        self._prices.clear()
        self._reference.clear()

    async def wait_for_update(self, timeout: float = 1.0) -> bool:
        """Wait for any price update. Returns True if update received."""
        try:
            await asyncio.wait_for(self._event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False


# Singleton cache instance
price_cache = PriceCache()
