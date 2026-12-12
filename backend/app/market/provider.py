"""Environment-driven market data provider selection."""

import os
from collections.abc import Iterable

from app.market.interface import MarketDataProvider


def create_provider(tickers: Iterable[str] | None = None) -> MarketDataProvider:
    """Create the appropriate provider based on environment.

    ``tickers`` is the initial set to track (normally the watchlist plus held
    positions). When omitted each provider uses its defaults.
    """
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()
    initial = list(tickers) if tickers is not None else None

    if api_key:
        from app.market.massive import MassiveClient
        from app.database import DEFAULT_TICKERS

        return MassiveClient(tickers=initial if initial is not None else DEFAULT_TICKERS)

    from app.market.simulator import Simulator

    return Simulator(tickers=initial)
