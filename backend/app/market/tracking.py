"""Keep the active market data provider's tickers in step with the database.

The provider tracks the union of the user's watchlist and held positions:
watched tickers are what the UI streams, and held tickers still need prices to
value the portfolio and to be sold after they leave the watchlist.
"""

from app.market.interface import MarketDataProvider

_active_provider: MarketDataProvider | None = None


def set_active_provider(provider: MarketDataProvider | None) -> None:
    """Register the provider started by the app (``None`` on shutdown)."""
    global _active_provider
    _active_provider = provider


def get_active_provider() -> MarketDataProvider | None:
    """Return the running provider, or ``None`` if none is registered."""
    return _active_provider


async def load_tracked_tickers(db) -> list[str]:
    """Tickers that need prices: the watchlist plus held positions."""
    cursor = await db.execute(
        "SELECT ticker FROM watchlist WHERE user_id = 'default' "
        "UNION SELECT ticker FROM positions WHERE user_id = 'default'"
    )
    rows = await cursor.fetchall()
    return sorted({row[0].upper() for row in rows})


async def sync_tracked_tickers(db) -> None:
    """Point the active provider at the tickers the database says to track.

    Call after anything that changes the watchlist or positions. Newly tracked
    tickers start receiving prices; untracked ones stop streaming and are
    dropped from the price cache. No-op when no provider is running.
    """
    provider = get_active_provider()
    if provider is None:
        return
    provider.set_tickers(await load_tracked_tickers(db))
