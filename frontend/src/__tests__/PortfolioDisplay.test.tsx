import { render, screen, within } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import PositionsTable from "@/components/PositionsTable";
import PortfolioHeatmap from "@/components/PortfolioHeatmap";
import { liveTotalValue } from "@/lib/portfolio";
import type { Position } from "@/lib/api";
import type { PriceMap } from "@/hooks/useMarketData";

function pos(
  ticker: string,
  quantity: number,
  avg_cost: number,
  current_price: number,
): Position {
  return {
    ticker,
    quantity,
    avg_cost,
    current_price,
    unrealized_pnl: (current_price - avg_cost) * quantity,
    pnl_percent: ((current_price - avg_cost) / avg_cost) * 100,
  };
}

function live(ticker: string, price: number): PriceMap {
  return {
    [ticker]: {
      ticker,
      price,
      previous_price: price,
      timestamp: "2026-01-01T00:00:00Z",
      direction: "flat",
      change_percent: 0,
    },
  };
}

function rowFor(ticker: string) {
  return screen.getByText(ticker).closest("tr")!;
}

function cells(row: HTMLElement) {
  return within(row)
    .getAllByRole("cell")
    .map((c) => c.textContent);
}

describe("PositionsTable calculations", () => {
  it("shows empty state with no positions", () => {
    render(<PositionsTable positions={[]} prices={{}} />);
    expect(screen.getByText("No positions")).toBeInTheDocument();
  });

  it("computes P&L and % change from the server price", () => {
    render(<PositionsTable positions={[pos("AAPL", 10, 100, 110)]} prices={{}} />);
    const row = rowFor("AAPL");
    expect(cells(row)).toEqual([
      "AAPL",
      "10",
      "$100.00",
      "$110.00",
      "+$100.00",
      "+10.0%",
    ]);
    expect(within(row).getByText("+$100.00")).toHaveClass("text-green");
    expect(within(row).getByText("+10.0%")).toHaveClass("text-green");
  });

  it("re-marks P&L to the live streamed price", () => {
    render(
      <PositionsTable
        positions={[pos("AAPL", 10, 100, 110)]}
        prices={live("AAPL", 125)}
      />,
    );
    const row = rowFor("AAPL");
    expect(cells(row)).toEqual([
      "AAPL",
      "10",
      "$100.00",
      "$125.00",
      "+$250.00",
      "+25.0%",
    ]);
  });

  it("formats a loss with a leading minus and red colour", () => {
    render(
      <PositionsTable
        positions={[pos("TSLA", 4, 250, 250)]}
        prices={live("TSLA", 237.5)}
      />,
    );
    const row = rowFor("TSLA");
    const pnl = within(row).getByText("-$50.00");
    const pct = within(row).getByText("-5.0%");
    expect(pnl).toHaveClass("text-red");
    expect(pct).toHaveClass("text-red");
  });

  it("handles fractional quantities", () => {
    render(
      <PositionsTable positions={[pos("NVDA", 0.5, 800, 820)]} prices={{}} />,
    );
    const row = rowFor("NVDA");
    expect(within(row).getByText("+$10.00")).toBeInTheDocument();
    expect(within(row).getByText("+2.5%")).toBeInTheDocument();
  });
});

describe("liveTotalValue", () => {
  const portfolio = {
    cash_balance: 5000,
    total_value: 5000 + 10 * 110 + 4 * 250,
    positions: [pos("AAPL", 10, 100, 110), pos("TSLA", 4, 250, 250)],
  };

  it("returns the server total when no live prices are known", () => {
    expect(liveTotalValue(portfolio, {})).toBeCloseTo(7100);
  });

  it("re-marks each position to its live price", () => {
    const prices = { ...live("AAPL", 120), ...live("TSLA", 240) };
    // 5000 cash + 10*120 + 4*240
    expect(liveTotalValue(portfolio, prices)).toBeCloseTo(7160);
  });

  it("ignores live prices for tickers not held", () => {
    expect(liveTotalValue(portfolio, live("MSFT", 999))).toBeCloseTo(7100);
  });

  it("equals cash when there are no positions", () => {
    expect(
      liveTotalValue(
        { cash_balance: 10000, total_value: 10000, positions: [] },
        live("AAPL", 200),
      ),
    ).toBe(10000);
  });
});

describe("PortfolioHeatmap", () => {
  function tile(ticker: string) {
    return screen.getByText(ticker).parentElement as HTMLElement;
  }

  it("shows empty state with no positions", () => {
    render(<PortfolioHeatmap positions={[]} prices={{}} />);
    expect(screen.getByText("No positions")).toBeInTheDocument();
  });

  it("sizes tiles by portfolio weight", () => {
    // AAPL worth 3000 (75%), TSLA worth 1000 (25%)
    render(
      <PortfolioHeatmap
        positions={[pos("TSLA", 4, 250, 250), pos("AAPL", 30, 100, 100)]}
        prices={{}}
      />,
    );
    const aapl = tile("AAPL");
    const tsla = tile("TSLA");
    expect(aapl.style.flexBasis).toBe("75%");
    expect(tsla.style.flexBasis).toBe("25%");
    expect(Number(aapl.style.flexGrow)).toBeCloseTo(0.75);
    expect(Number(tsla.style.flexGrow)).toBeCloseTo(0.25);
    // Largest position is laid out first
    const order = Array.from(aapl.parentElement!.children);
    expect(order.indexOf(aapl)).toBeLessThan(order.indexOf(tsla));
  });

  it("uses live prices for weights", () => {
    // Equal at server price; AAPL triples live -> 75% / 25%
    render(
      <PortfolioHeatmap
        positions={[pos("AAPL", 10, 100, 100), pos("TSLA", 10, 100, 100)]}
        prices={live("AAPL", 300)}
      />,
    );
    expect(tile("AAPL").style.flexBasis).toBe("75%");
    expect(tile("TSLA").style.flexBasis).toBe("25%");
  });

  it("keeps a minimum tile size for tiny positions", () => {
    render(
      <PortfolioHeatmap
        positions={[pos("AAPL", 99, 100, 100), pos("TSLA", 1, 100, 100)]}
        prices={{}}
      />,
    );
    expect(tile("TSLA").style.flexBasis).toBe("15%");
  });

  it("colours profit green and loss red", () => {
    render(
      <PortfolioHeatmap
        positions={[pos("AAPL", 10, 100, 110), pos("TSLA", 10, 100, 90)]}
        prices={{}}
      />,
    );
    const aapl = tile("AAPL");
    const tsla = tile("TSLA");
    expect(aapl.style.backgroundColor).toMatch(/^rgba\(63, 185, 80,/);
    expect(tsla.style.backgroundColor).toMatch(/^rgba\(248, 81, 73,/);
    expect(within(aapl).getByText("+10.0%")).toHaveClass("text-green");
    expect(within(tsla).getByText("-10.0%")).toHaveClass("text-red");
  });

  it("flips colour when the live price crosses cost basis", () => {
    render(
      <PortfolioHeatmap
        positions={[pos("AAPL", 10, 100, 110)]}
        prices={live("AAPL", 95)}
      />,
    );
    const aapl = tile("AAPL");
    expect(aapl.style.backgroundColor).toMatch(/^rgba\(248, 81, 73,/);
    expect(within(aapl).getByText("-5.0%")).toHaveClass("text-red");
  });

  it("scales colour intensity with P&L magnitude", () => {
    render(
      <PortfolioHeatmap
        positions={[pos("AAPL", 10, 100, 101), pos("MSFT", 10, 100, 120)]}
        prices={{}}
      />,
    );
    const alpha = (el: HTMLElement) =>
      Number(el.style.backgroundColor.match(/,\s*([\d.]+)\)$/)![1]);
    expect(alpha(tile("MSFT"))).toBeGreaterThan(alpha(tile("AAPL")));
  });
});
