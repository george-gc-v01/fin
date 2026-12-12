"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

interface TradeBarProps {
  onTradeExecuted: () => void;
}

export default function TradeBar({ onTradeExecuted }: TradeBarProps) {
  const [ticker, setTicker] = useState("");
  const [quantity, setQuantity] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const statusTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => () => clearTimeout(statusTimer.current), []);

  // Each message gets its own full 3s: an older timer must not clear it.
  function showStatus(message: string) {
    clearTimeout(statusTimer.current);
    setStatus(message);
    statusTimer.current = setTimeout(() => setStatus(null), 3000);
  }

  async function executeTrade(side: "buy" | "sell") {
    const qty = Number(quantity);
    if (!ticker.trim() || !Number.isFinite(qty) || qty <= 0) return;

    try {
      const result = await api.trade({
        ticker: ticker.trim().toUpperCase(),
        quantity: qty,
        side,
      });
      showStatus(`${result.side.toUpperCase()} ${result.quantity} ${result.ticker} @ $${result.price.toFixed(2)}`);
      setTicker("");
      setQuantity("");
      onTradeExecuted();
    } catch (err) {
      showStatus(`Error: ${err instanceof Error ? err.message : "Trade failed"}`);
    }
  }

  return (
    <div className="flex h-full items-center gap-3 text-xs">
      <input
        type="text"
        placeholder="Ticker"
        value={ticker}
        onChange={(e) => setTicker(e.target.value)}
        className="w-24 rounded border border-border bg-bg-secondary px-2 py-1 text-text-primary outline-none focus:border-accent-blue"
      />
      <input
        type="number"
        placeholder="Qty"
        value={quantity}
        onChange={(e) => setQuantity(e.target.value)}
        min="0"
        step="any"
        className="w-20 rounded border border-border bg-bg-secondary px-2 py-1 text-text-primary outline-none focus:border-accent-blue"
      />
      <button
        onClick={() => executeTrade("buy")}
        className="rounded bg-green px-3 py-1 font-semibold text-bg-primary hover:brightness-110"
      >
        BUY
      </button>
      <button
        onClick={() => executeTrade("sell")}
        className="rounded bg-red px-3 py-1 font-semibold text-bg-primary hover:brightness-110"
      >
        SELL
      </button>
      {status && (
        <span className="text-text-secondary">{status}</span>
      )}
    </div>
  );
}
