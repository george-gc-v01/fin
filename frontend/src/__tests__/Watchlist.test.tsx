import { render, screen, fireEvent, within, waitFor, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import Watchlist from "@/components/Watchlist";

// Mock recharts to avoid canvas rendering issues
vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => children,
  LineChart: ({ children }: { children: React.ReactNode }) => <svg>{children}</svg>,
  Line: () => null,
}));

// Mock api
vi.mock("@/lib/api", () => ({
  api: {
    getWatchlist: vi.fn().mockResolvedValue([]),
    addTicker: vi.fn().mockResolvedValue({ ticker: "TEST" }),
    removeTicker: vi.fn().mockResolvedValue(undefined),
  },
  apiFetch: vi.fn(),
}));

import { api } from "@/lib/api";

const basePrices = {
  AAPL: {
    ticker: "AAPL",
    price: 150.25,
    previous_price: 149.0,
    timestamp: "2026-01-01T00:00:00Z",
    direction: "up" as const,
    change_percent: -2.5,
  },
};

describe("Watchlist", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getWatchlist).mockResolvedValue([]);
  });

  it("renders add ticker input", () => {
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    expect(screen.getByPlaceholderText("Add ticker")).toBeInTheDocument();
  });

  it("renders the add button", () => {
    const { container } = render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    const btn = within(container).getByRole("button", { name: "+" });
    expect(btn).toBeInTheDocument();
  });

  it("renders price data when available", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);

    render(
      <Watchlist
        prices={basePrices}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );

    expect(await screen.findByText("AAPL")).toBeInTheDocument();
    expect(screen.getByText("150.25")).toBeInTheDocument();
    // The server's daily change, not the (positive) tick-over-tick move
    expect(screen.getByText("-2.50%")).toBeInTheDocument();
  });

  it("adds a ticker via input", async () => {
    const { container } = render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );

    const input = screen.getByPlaceholderText("Add ticker");
    fireEvent.change(input, { target: { value: "tsla" } });
    // Wait for React to re-render with updated state before clicking
    await waitFor(() => expect(input).toHaveValue("tsla"));
    const addBtn = within(container).getByRole("button", { name: "+" });
    fireEvent.click(addBtn);

    expect(await screen.findByText("TSLA")).toBeInTheDocument();
    expect(api.addTicker).toHaveBeenCalledWith("TSLA");
  });

  it("loads the watchlist from the API on mount", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([
      { ticker: "AAPL" },
      { ticker: "MSFT" },
    ]);
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    expect(await screen.findByText("AAPL")).toBeInTheDocument();
    expect(screen.getByText("MSFT")).toBeInTheDocument();
    expect(api.getWatchlist).toHaveBeenCalledTimes(1);
  });

  it("adds a ticker on Enter and clears the input", async () => {
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    // Let the initial watchlist load settle so it cannot overwrite the add
    await act(async () => {});
    const input = screen.getByPlaceholderText("Add ticker");
    fireEvent.change(input, { target: { value: " nvda " } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(await screen.findByText("NVDA")).toBeInTheDocument();
    expect(api.addTicker).toHaveBeenCalledWith("NVDA");
    expect(input).toHaveValue("");
  });

  it("does not re-add a ticker already in the list", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    await screen.findByText("AAPL");
    const input = screen.getByPlaceholderText("Add ticker");
    fireEvent.change(input, { target: { value: "aapl" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(api.addTicker).not.toHaveBeenCalled();
    expect(screen.getAllByText("AAPL")).toHaveLength(1);
  });

  it("rolls back an add the API rejects", async () => {
    vi.mocked(api.addTicker).mockRejectedValueOnce(new Error("400"));
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    // Let the initial watchlist load settle so it cannot overwrite the add
    await act(async () => {});
    const input = screen.getByPlaceholderText("Add ticker");
    fireEvent.change(input, { target: { value: "BAD" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(api.addTicker).toHaveBeenCalledWith("BAD");
    await waitFor(() => expect(screen.queryByText("BAD")).not.toBeInTheDocument());
  });

  it("removes a ticker via the API without selecting the row", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([
      { ticker: "AAPL" },
      { ticker: "MSFT" },
    ]);
    const onSelect = vi.fn();
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={onSelect}
      />
    );
    const row = (await screen.findByText("AAPL")).closest("tr")!;
    fireEvent.click(within(row).getByTitle("Remove"));

    expect(api.removeTicker).toHaveBeenCalledWith("AAPL");
    expect(screen.queryByText("AAPL")).not.toBeInTheDocument();
    expect(screen.getByText("MSFT")).toBeInTheDocument();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("restores a ticker whose removal the API rejects", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);
    vi.mocked(api.removeTicker).mockRejectedValueOnce(new Error("500"));
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    const row = (await screen.findByText("AAPL")).closest("tr")!;
    fireEvent.click(within(row).getByTitle("Remove"));

    expect(api.removeTicker).toHaveBeenCalledWith("AAPL");
    expect(await screen.findByText("AAPL")).toBeInTheDocument();
  });

  it("calls onSelectTicker when clicking a row", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);
    const onSelect = vi.fn();

    render(
      <Watchlist
        prices={basePrices}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={onSelect}
      />
    );

    const row = await screen.findByText("AAPL");
    fireEvent.click(row);
    expect(onSelect).toHaveBeenCalledWith("AAPL");
  });

  it("renders table column headers", () => {
    const { container } = render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    const thead = container.querySelector("thead")!;
    expect(within(thead).getByText("Ticker")).toBeInTheDocument();
    expect(within(thead).getByText("Price")).toBeInTheDocument();
    expect(within(thead).getByText("Chg%")).toBeInTheDocument();
  });
});
