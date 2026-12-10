import { renderHook, act } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { useMarketData } from "@/hooks/useMarketData";

class MockEventSource {
  static last: MockEventSource | null = null;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  close = vi.fn();
  private listeners: Record<string, ((e: MessageEvent) => void)[]> = {};
  constructor() {
    MockEventSource.last = this;
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    (this.listeners[type] ??= []).push(fn);
  }
  emit(type: string, data: unknown) {
    const event = new MessageEvent(type, { data: JSON.stringify(data) });
    for (const fn of this.listeners[type] ?? []) fn(event);
  }
}
vi.stubGlobal("EventSource", MockEventSource);

function tick(price: number, second: number) {
  act(() => {
    MockEventSource.last!.emit("price", {
      ticker: "AAPL",
      price,
      previous_price: price - 1,
      timestamp: `2026-01-01T00:00:${String(second).padStart(2, "0")}Z`,
      direction: "up",
    });
  });
}

describe("useMarketData price history", () => {
  it("keeps accumulating after a chart freezes the array it was given", () => {
    const { result } = renderHook(() => useMarketData());
    tick(100, 0);
    tick(101, 1);

    // Recharts 3 freezes its data prop (Immer); the hook must not mutate it.
    const shown = result.current.priceHistory.AAPL;
    Object.freeze(shown);
    tick(102, 2);

    expect(shown).toHaveLength(2);
    expect(result.current.priceHistory.AAPL.map((p) => p.price)).toEqual([
      100, 101, 102,
    ]);
  });

  it("gives priceHistory a new identity on every update", () => {
    const { result } = renderHook(() => useMarketData());
    tick(100, 0);
    const before = result.current.priceHistory;
    tick(101, 1);
    expect(result.current.priceHistory).not.toBe(before);
  });
});
