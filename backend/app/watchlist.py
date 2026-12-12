"""Watchlist API routes."""

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.database import get_db
from app.market.cache import price_cache
from app.market.tracking import sync_tracked_tickers

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])

# Letters first, then up to 9 more letters/digits/'.'/'-' (e.g. BRK.B, BF-B)
TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


class AddTickerRequest(BaseModel):
    ticker: str


class WatchlistItem(BaseModel):
    ticker: str
    price: float | None = None
    previous_price: float | None = None
    change_percent: float | None = None


def _item_with_price(ticker: str) -> WatchlistItem:
    """Build a watchlist item using the latest cached price, if any."""
    update = price_cache.get(ticker)
    if not update:
        return WatchlistItem(ticker=ticker)
    prev = update.previous_price
    change_pct = ((update.price - prev) / prev * 100) if prev else None
    return WatchlistItem(
        ticker=ticker,
        price=update.price,
        previous_price=prev,
        change_percent=round(change_pct, 2) if change_pct is not None else None,
    )


@router.get("", response_model=list[WatchlistItem])
async def get_watchlist():
    """Return watchlist tickers with latest prices from price cache."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT ticker FROM watchlist WHERE user_id = 'default' ORDER BY added_at"
        )
        rows = await cursor.fetchall()
        items = []
        for row in rows:
            ticker = row["ticker"]
            items.append(_item_with_price(ticker))
        return items
    finally:
        await db.close()


@router.post("", response_model=WatchlistItem)
async def add_ticker(body: AddTickerRequest):
    """Add a ticker to the watchlist."""
    ticker = body.ticker.upper().strip()
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker is required")
    if not TICKER_RE.match(ticker):
        raise HTTPException(status_code=400, detail=f"Invalid ticker symbol: {body.ticker!r}")

    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT id FROM watchlist WHERE user_id = 'default' AND ticker = ?",
            (ticker,),
        )
        if await cursor.fetchone():
            raise HTTPException(status_code=409, detail=f"{ticker} already in watchlist")

        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES (?, 'default', ?, ?)",
            (str(uuid.uuid4()), ticker, now),
        )
        await db.commit()
        await sync_tracked_tickers(db)
        return _item_with_price(ticker)
    finally:
        await db.close()


@router.delete("/{ticker}")
async def remove_ticker(ticker: str):
    """Remove a ticker from the watchlist."""
    ticker = ticker.upper().strip()
    db = await get_db()
    try:
        cursor = await db.execute(
            "DELETE FROM watchlist WHERE user_id = 'default' AND ticker = ?",
            (ticker,),
        )
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail=f"{ticker} not in watchlist")
        await sync_tracked_tickers(db)
        return {"ok": True}
    finally:
        await db.close()
