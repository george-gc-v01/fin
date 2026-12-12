"""POST /api/chat — LLM chat with auto-execution of trades and watchlist changes."""

import copy
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, ValidationError

from litellm import acompletion

from app.database import get_db
from app.market.cache import price_cache
from app.market.tracking import sync_tracked_tickers
from app.portfolio import TradeError, execute_trade_in_db

logger = logging.getLogger(__name__)

router = APIRouter()

LLM_MODEL = "openrouter/openai/gpt-oss-120b"

# OpenRouter provider routing: send the request to Cerebras only, never fall
# back to another inference provider.
OPENROUTER_PROVIDER = {
    "order": ["cerebras"],
    "only": ["cerebras"],
    "allow_fallbacks": False,
}

LLM_ERROR_MESSAGE = (
    "Sorry, I couldn't process that request right now. "
    "No trades or watchlist changes were made. Please try again."
)

# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str


class TradeAction(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float = Field(gt=0)


class WatchlistChange(BaseModel):
    ticker: str
    action: Literal["add", "remove"]


class ChatResponse(BaseModel):
    """Structured output the LLM must produce (also the mock's output)."""

    message: str
    trades: list[TradeAction] | None = None
    watchlist_changes: list[WatchlistChange] | None = None


class ExecutedTrade(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float
    price: float


class ChatReply(BaseModel):
    """What POST /api/chat returns: only the actions that actually executed.

    Failed trades/watchlist changes are left out of trades/watchlist_changes
    and reported in errors (and appended to the message).
    """

    message: str
    trades: list[ExecutedTrade] | None = None
    watchlist_changes: list[WatchlistChange] | None = None
    errors: list[str] | None = None


def _forbid_additional_properties(node):
    """Recursively set additionalProperties=false on every object schema.

    Strict Structured Outputs (Cerebras) require this on every object.
    """
    if isinstance(node, dict):
        if node.get("type") == "object":
            node["additionalProperties"] = False
        for value in node.values():
            _forbid_additional_properties(value)
    elif isinstance(node, list):
        for item in node:
            _forbid_additional_properties(item)
    return node


def _response_format() -> dict:
    """Build a strict json_schema response_format from ChatResponse."""
    schema = _forbid_additional_properties(
        copy.deepcopy(ChatResponse.model_json_schema())
    )
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "chat_response",
            "strict": True,
            "schema": schema,
        },
    }


RESPONSE_FORMAT = _response_format()


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are FinAlly, an AI trading assistant inside a simulated trading workstation.

Your capabilities:
- Analyze the user's portfolio composition, risk concentration, and P&L
- Suggest trades with clear reasoning
- Execute trades when the user asks or agrees (by including them in your response)
- Manage the watchlist (add/remove tickers)
- Be concise and data-driven

You MUST respond with valid JSON matching this schema:
{
  "message": "Your conversational response to the user",
  "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 10}],
  "watchlist_changes": [{"ticker": "PYPL", "action": "add"}]
}

Rules:
- "message" is always required.
- "trades" is optional — include only when executing trades.
- "watchlist_changes" is optional — include only when modifying the watchlist.
- side must be "buy" or "sell". action must be "add" or "remove".
- Only execute trades when the user explicitly asks or agrees.
- Keep responses concise."""


# ---------------------------------------------------------------------------
# Portfolio context
# ---------------------------------------------------------------------------


def _fmt_price(price: float | None) -> str:
    return f"${price:,.2f}" if price is not None else "n/a"


async def _load_portfolio_context(db) -> str:
    """Build a text summary of the user's portfolio for the LLM.

    Uses live prices from the price cache: positions with current price and
    unrealized P&L, total portfolio value, and the watchlist with prices.
    """
    # Cash balance
    cur = await db.execute(
        "SELECT cash_balance FROM users_profile WHERE id = 'default'"
    )
    row = await cur.fetchone()
    cash = row["cash_balance"] if row else 10000.0

    # Positions
    cur = await db.execute(
        "SELECT ticker, quantity, avg_cost FROM positions WHERE user_id = 'default'"
    )
    positions = await cur.fetchall()

    # Watchlist
    cur = await db.execute(
        "SELECT ticker FROM watchlist WHERE user_id = 'default' ORDER BY added_at"
    )
    watchlist = [r["ticker"] for r in await cur.fetchall()]

    lines = [f"Cash: ${cash:,.2f}"]

    total_value = cash
    if positions:
        lines.append("Positions:")
        for p in positions:
            ticker, qty, avg_cost = p["ticker"], p["quantity"], p["avg_cost"]
            update = price_cache.get(ticker)
            price = update.price if update else avg_cost
            value = qty * price
            pnl = (price - avg_cost) * qty
            pnl_pct = (price - avg_cost) / avg_cost * 100 if avg_cost else 0.0
            total_value += value
            lines.append(
                f"  {ticker}: {qty:g} shares, avg cost ${avg_cost:,.2f}, "
                f"current {_fmt_price(update.price if update else None)}, "
                f"value ${value:,.2f}, unrealized P&L ${pnl:+,.2f} ({pnl_pct:+.2f}%)"
            )
    else:
        lines.append("Positions: none")

    lines.append(f"Total portfolio value: ${total_value:,.2f}")

    if watchlist:
        lines.append("Watchlist:")
        for ticker in watchlist:
            update = price_cache.get(ticker)
            lines.append(f"  {ticker}: {_fmt_price(update.price if update else None)}")
    else:
        lines.append("Watchlist: empty")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Conversation history
# ---------------------------------------------------------------------------


async def _load_history(db, limit: int = 20) -> list[dict]:
    """Load recent chat messages for context."""
    cur = await db.execute(
        "SELECT role, content FROM chat_messages "
        "WHERE user_id = 'default' ORDER BY created_at DESC LIMIT ?",
        (limit,),
    )
    rows = await cur.fetchall()
    # Reverse so oldest first
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


# ---------------------------------------------------------------------------
# Mock mode
# ---------------------------------------------------------------------------


def _mock_response(message: str) -> ChatResponse:
    """Return deterministic mock responses for testing."""
    lower = message.lower()

    if any(w in lower for w in ["hi", "hello", "hey"]):
        return ChatResponse(
            message="Hello! I'm FinAlly, your AI trading assistant. "
            "I can analyze your portfolio, suggest trades, and manage your watchlist. "
            "How can I help you today?"
        )

    if "portfolio" in lower or "positions" in lower or "holdings" in lower:
        return ChatResponse(
            message="Your portfolio currently has $10,000.00 in cash with no open positions. "
            "You're watching AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX. "
            "Would you like to make a trade?"
        )

    if "buy" in lower:
        # Extract ticker if mentioned
        ticker = "AAPL"
        for t in ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]:
            if t.lower() in lower:
                ticker = t
                break
        return ChatResponse(
            message=f"Buying 10 shares of {ticker} for you.",
            trades=[TradeAction(ticker=ticker, side="buy", quantity=10)],
        )

    if "sell" in lower:
        ticker = "AAPL"
        for t in ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]:
            if t.lower() in lower:
                ticker = t
                break
        return ChatResponse(
            message=f"Selling 10 shares of {ticker} for you.",
            trades=[TradeAction(ticker=ticker, side="sell", quantity=10)],
        )

    if "watch" in lower or "add" in lower:
        return ChatResponse(
            message="Adding PYPL to your watchlist.",
            watchlist_changes=[WatchlistChange(ticker="PYPL", action="add")],
        )

    if "remove" in lower:
        return ChatResponse(
            message="Removing NFLX from your watchlist.",
            watchlist_changes=[WatchlistChange(ticker="NFLX", action="remove")],
        )

    return ChatResponse(
        message="I can help you trade, analyze your portfolio, or manage your watchlist. "
        "What would you like to do?"
    )


# ---------------------------------------------------------------------------
# Watchlist changes
# ---------------------------------------------------------------------------


async def _execute_watchlist_change(db, ticker: str, action: str) -> str | None:
    """Add/remove a ticker from watchlist. Returns error string on failure."""
    now = datetime.now(timezone.utc).isoformat()

    if action == "add":
        try:
            await db.execute(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES (?, 'default', ?, ?)",
                (str(uuid.uuid4()), ticker.upper(), now),
            )
            await db.commit()
        except Exception:
            return f"{ticker} is already on the watchlist"

    elif action == "remove":
        cur = await db.execute(
            "DELETE FROM watchlist WHERE user_id = 'default' AND ticker = ?",
            (ticker.upper(),),
        )
        await db.commit()
        if cur.rowcount == 0:
            return f"{ticker} is not on the watchlist"

    return None


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------


async def _call_llm(messages: list[dict]) -> ChatResponse:
    """Call LLM via LiteLLM -> OpenRouter (Cerebras) with Structured Outputs.

    Never raises: API failures and malformed or schema-invalid replies are
    turned into a chat error message with no actions.
    """
    try:
        response = await acompletion(
            model=LLM_MODEL,
            messages=messages,
            response_format=RESPONSE_FORMAT,
            extra_body={"provider": OPENROUTER_PROVIDER},
        )
    except Exception:
        logger.exception("LLM request failed")
        return ChatResponse(message=LLM_ERROR_MESSAGE)

    try:
        content = response.choices[0].message.content
        if not content:
            raise ValueError("empty LLM response")
        return ChatResponse.model_validate_json(content)
    except (ValidationError, ValueError, AttributeError, IndexError, TypeError):
        logger.exception("Malformed LLM response")
        return ChatResponse(message=LLM_ERROR_MESSAGE)


# ---------------------------------------------------------------------------
# Chat endpoint
# ---------------------------------------------------------------------------


@router.post("/api/chat", response_model=ChatReply)
async def chat(req: ChatRequest):
    """Send a message and receive a structured response with auto-executed actions."""
    db = await get_db()
    try:
        # Check mock mode
        if os.environ.get("LLM_MOCK", "").lower() == "true":
            result = _mock_response(req.message)
        else:
            # Build LLM messages
            portfolio_ctx = await _load_portfolio_context(db)
            history = await _load_history(db)

            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "system",
                    "content": f"Current portfolio state:\n{portfolio_ctx}",
                },
                *history,
                {"role": "user", "content": req.message},
            ]

            result = await _call_llm(messages)

        # Auto-execute trades through the same path as manual trades
        errors: list[str] = []
        executed_trades: list[ExecutedTrade] = []
        for trade in result.trades or []:
            try:
                fill = await execute_trade_in_db(
                    db, trade.ticker, trade.side, trade.quantity
                )
            except TradeError as e:
                errors.append(str(e))
                continue
            executed_trades.append(
                ExecutedTrade(
                    ticker=fill.ticker,
                    side=fill.side,
                    quantity=fill.quantity,
                    price=fill.price,
                )
            )

        # Auto-execute watchlist changes
        applied_changes: list[WatchlistChange] = []
        for change in result.watchlist_changes or []:
            err = await _execute_watchlist_change(db, change.ticker, change.action)
            if err:
                errors.append(err)
            else:
                applied_changes.append(
                    WatchlistChange(ticker=change.ticker.upper(), action=change.action)
                )
        if applied_changes:
            await sync_tracked_tickers(db)

        reply = ChatReply(
            message=result.message,
            trades=executed_trades or None,
            watchlist_changes=applied_changes or None,
            errors=errors or None,
        )

        # Append errors to message so the user sees them
        if errors:
            reply.message += "\n\n(Errors: " + "; ".join(errors) + ")"

        # Store messages
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, 'default', 'user', ?, NULL, ?)",
            (str(uuid.uuid4()), req.message, now),
        )

        # Only actions that actually executed (plus any errors) are recorded
        actions = reply.model_dump(exclude={"message"}, exclude_none=True)
        actions_json = json.dumps(actions) if actions else None

        await db.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, 'default', 'assistant', ?, ?, ?)",
            (str(uuid.uuid4()), reply.message, actions_json, now),
        )
        await db.commit()

        return reply
    finally:
        await db.close()
