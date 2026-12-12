import { render, screen, waitFor } from "@testing-library/react";
import { cloneElement, type ReactElement } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";

// Real recharts, but with a fixed size: jsdom has no layout.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: ReactElement<{ width: number; height: number }> }) =>
    cloneElement(children, { width: 288, height: 200 }),
}));

vi.mock("@/lib/api", () => ({ api: { getPortfolioHistory: vi.fn() } }));

import { api } from "@/lib/api";
import PnlChart from "@/components/PnlChart";

function history(...values: number[]) {
  return values.map((total_value, i) => ({
    total_value,
    recorded_at: new Date(Date.UTC(2026, 0, 1, 12, i)).toISOString(),
  }));
}

function yTicks(container: HTMLElement) {
  return Array.from(container.querySelectorAll(".recharts-yAxis-tick-labels text")).map(
    (t) => t.textContent,
  );
}

describe("PnlChart", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows the waiting state with no snapshots", async () => {
    vi.mocked(api.getPortfolioHistory).mockResolvedValue([]);
    render(<PnlChart />);
    await waitFor(() => expect(api.getPortfolioHistory).toHaveBeenCalled());
    expect(screen.getByText("Waiting for data...")).toBeInTheDocument();
  });

  it("refetches when refreshKey changes and plots a lone snapshot", async () => {
    vi.mocked(api.getPortfolioHistory)
      .mockResolvedValueOnce([])
      .mockResolvedValue(history(10000));
    const { container, rerender } = render(<PnlChart refreshKey={0} />);
    await waitFor(() => expect(api.getPortfolioHistory).toHaveBeenCalledTimes(1));

    rerender(<PnlChart refreshKey={1} />);

    await waitFor(() => expect(container.querySelector(".recharts-line-dot")).not.toBeNull());
    expect(api.getPortfolioHistory).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["identical values", [10000, 10000]],
    ["one cent", [10000, 10000.01]],
    ["a few cents", [10000, 10000.03]],
    ["just under the whole-dollar cutoff", [10000, 10008]],
    ["just over the k cutoff", [9600, 10450]],
    ["a few dollars", [9998.5, 10001.2]],
    ["tens of dollars", [9990, 10040]],
    ["hundreds of dollars", [9700, 10450]],
    ["thousands of dollars", [8000, 14000]],
  ])("gives distinct y-axis labels for %s", async (_name, values) => {
    vi.mocked(api.getPortfolioHistory).mockResolvedValue(history(...values));
    const { container } = render(<PnlChart />);
    await waitFor(() => expect(yTicks(container).length).toBeGreaterThan(1));
    const ticks = yTicks(container);
    expect(new Set(ticks).size).toBe(ticks.length);
  });
});
