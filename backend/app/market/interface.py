"""Abstract market data provider interface."""

from abc import ABC, abstractmethod
from collections.abc import Iterable


def normalize_ticker(ticker: str) -> str:
    """Canonical form of a ticker symbol: stripped and upper-case."""
    return ticker.strip().upper()


class MarketDataProvider(ABC):
    """Abstract base for market data providers.

    A provider produces prices for a dynamic set of tickers. The set starts
    with the tickers given at construction and changes through
    ``add_ticker`` / ``remove_ticker`` (or ``set_tickers``) as the user's
    watchlist and positions change.
    """

    @abstractmethod
    async def start(self) -> None:
        """Start producing price updates."""

    @abstractmethod
    async def stop(self) -> None:
        """Stop producing price updates."""

    @abstractmethod
    def add_ticker(self, ticker: str) -> None:
        """Start producing prices for ``ticker``. No-op if already tracked."""

    @abstractmethod
    def remove_ticker(self, ticker: str) -> None:
        """Stop producing prices for ``ticker`` and drop it from the price cache.

        No-op if not tracked.
        """

    @abstractmethod
    def get_tickers(self) -> list[str]:
        """Return the tickers currently tracked."""

    def set_tickers(self, tickers: Iterable[str]) -> None:
        """Track exactly ``tickers``: add the missing ones, remove the rest."""
        wanted = {normalize_ticker(t) for t in tickers if t and t.strip()}
        current = set(self.get_tickers())
        for ticker in sorted(current - wanted):
            self.remove_ticker(ticker)
        for ticker in sorted(wanted - current):
            self.add_ticker(ticker)
