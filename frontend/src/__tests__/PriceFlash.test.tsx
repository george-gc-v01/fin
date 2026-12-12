import { render, screen, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import Watchlist, { FLASH_HOLD_MS, FLASH_FADE_MS } from "@/components/Watchlist";
import type { PriceMap, PriceUpdate } from "@/hooks/useMarketData";

vi.mock("recharts", () => ({
  LineChart: ({ children }: { children: React.ReactNode }) => <svg>{children}</svg>,
  Line: () => null,
  YAxis: () => null,
}));

vi.mock("@/lib/api", () => ({
  api: {
    getWatchlist: vi.fn(),
    addTicker: vi.fn(),
    removeTicker: vi.fn(),
  },
  apiFetch: vi.fn(),
}));

import { api } from "@/lib/api";

function tick(
  price: number,
  previous_price: number,
  direction: PriceUpdate["direction"],
): PriceMap {
  return {
    AAPL: {
      ticker: "AAPL",
      price,
      previous_price,
      timestamp: new Date().toISOString(),
      direction,
      change_percent: 0,
    },
  };
}

async function renderRow(prices: PriceMap) {
  const utils = render(
    <Watchlist
      prices={prices}
      priceHistory={{}}
      selectedTicker={null}
      onSelectTicker={vi.fn()}
    />,
  );
  const cell = await screen.findByText("AAPL");
  const row = cell.closest("tr")!;
  const rerender = (next: PriceMap) =>
    utils.rerender(
      <Watchlist
        prices={next}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />,
    );
  return { row, rerender };
}

function hasAnyFlash(el: HTMLElement) {
  return ["flash-up", "flash-down", "flash-fade"].some((c) =>
    el.classList.contains(c),
  );
}

describe("Watchlist price flash", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("applies the green flash class on an uptick", async () => {
    const { row, rerender } = await renderRow({});
    expect(hasAnyFlash(row)).toBe(false);

    rerender(tick(101, 100, "up"));

    expect(row).toHaveClass("flash-up");
    expect(row).not.toHaveClass("flash-down");
  });

  it("applies the red flash class on a downtick", async () => {
    const { row, rerender } = await renderRow({});

    rerender(tick(99, 100, "down"));

    expect(row).toHaveClass("flash-down");
    expect(row).not.toHaveClass("flash-up");
  });

  it("does not flash on a flat tick", async () => {
    const { row, rerender } = await renderRow({});

    rerender(tick(100, 100, "flat"));

    expect(hasAnyFlash(row)).toBe(false);
  });

  it("fades and then removes the flash class", async () => {
    const { row, rerender } = await renderRow({});
    vi.useFakeTimers();

    rerender(tick(101, 100, "up"));
    expect(row).toHaveClass("flash-up");

    // Highlight is swapped for the fading transition class
    act(() => {
      vi.advanceTimersByTime(FLASH_HOLD_MS);
    });
    expect(row).not.toHaveClass("flash-up");
    expect(row).toHaveClass("flash-fade");

    // After the fade completes, every flash class is gone
    act(() => {
      vi.advanceTimersByTime(FLASH_FADE_MS);
    });
    expect(hasAnyFlash(row)).toBe(false);
  });

  it("flashes again on consecutive upticks", async () => {
    const { row, rerender } = await renderRow({});
    vi.useFakeTimers();

    rerender(tick(101, 100, "up"));
    act(() => {
      vi.advanceTimersByTime(FLASH_HOLD_MS + FLASH_FADE_MS);
    });
    expect(hasAnyFlash(row)).toBe(false);

    rerender(tick(102, 101, "up"));
    expect(row).toHaveClass("flash-up");
  });

  it("switches colour when direction reverses mid-flash", async () => {
    const { row, rerender } = await renderRow({});
    vi.useFakeTimers();

    rerender(tick(101, 100, "up"));
    expect(row).toHaveClass("flash-up");

    rerender(tick(100.5, 101, "down"));
    expect(row).toHaveClass("flash-down");
    expect(row).not.toHaveClass("flash-up");

    act(() => {
      vi.advanceTimersByTime(FLASH_HOLD_MS + FLASH_FADE_MS);
    });
    expect(hasAnyFlash(row)).toBe(false);
  });
});
