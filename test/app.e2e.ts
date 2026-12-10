import net from "node:net";
import { test, expect, type Locator, type Page } from "@playwright/test";

/*
 * E2E scenarios from SPEC.md §12. The app runs with LLM_MOCK=true and the
 * built-in market simulator. All scenarios share one backend database and run
 * serially in file order (see playwright.config.ts), so each trading scenario
 * uses its own ticker and stays well inside the $10k starting cash.
 */

const DEFAULT_WATCHLIST = [
  "AAPL",
  "GOOGL",
  "MSFT",
  "AMZN",
  "TSLA",
  "NVDA",
  "META",
  "JPM",
  "V",
  "NFLX",
];

// Heatmap tile colours (PortfolioHeatmap.tsx): green = profit, red = loss.
const GREEN_TILE = /^rgba\(63, 185, 80, [\d.]+\)$/;
const RED_TILE = /^rgba\(248, 81, 73, [\d.]+\)$/;

/** A dashboard panel, found by its heading. */
function panel(page: Page, title: string): Locator {
  return page
    .getByRole("heading", { name: title, exact: true })
    .locator("..");
}

/** The table row whose first cell is exactly `ticker`. */
function tickerRow(scope: Locator, ticker: string): Locator {
  return scope
    .getByRole("row")
    .filter({ has: scope.page().getByRole("cell", { name: ticker, exact: true }) });
}

function headerAmount(page: Page, label: "Cash" | "Portfolio"): Locator {
  // The value is the span right after its "Cash " / "Portfolio " label.
  return page
    .locator("header")
    .getByText(label, { exact: true })
    .locator("xpath=following-sibling::span[1]");
}

function parseMoney(text: string): number {
  return Number(text.replace(/[$,\s]/g, ""));
}

async function readCash(page: Page): Promise<number> {
  return parseMoney(await headerAmount(page, "Cash").innerText());
}

function statusText(page: Page): Locator {
  return page.locator("header").getByText(/^(connected|reconnecting|disconnected)$/);
}

function statusDot(page: Page): Locator {
  return page.locator("header div.rounded-full");
}

/** Load the page and wait until the portfolio and live prices have arrived. */
async function openApp(page: Page, priceTicker = "AAPL"): Promise<void> {
  await page.goto("/");
  await expect(statusText(page)).toHaveText("connected", { timeout: 15_000 });
  await expect.poll(() => readCash(page), { timeout: 10_000 }).toBeGreaterThan(0);
  const priceCell = tickerRow(panel(page, "Watchlist"), priceTicker).getByRole("cell").nth(1);
  await expect(priceCell).toHaveText(/^\d+\.\d{2}$/, { timeout: 15_000 });
}

/** Place a market order through the trade bar and wait for its confirmation. */
async function trade(
  page: Page,
  side: "buy" | "sell",
  ticker: string,
  quantity: number,
): Promise<void> {
  const bar = panel(page, "Trade");
  await bar.getByPlaceholder("Ticker").fill(ticker);
  await bar.getByPlaceholder("Qty").fill(String(quantity));
  const response = page.waitForResponse(
    (r) => r.url().endsWith("/api/portfolio/trade") && r.request().method() === "POST",
  );
  await bar.getByRole("button", { name: side.toUpperCase(), exact: true }).click();
  const res = await response;
  expect(res.ok(), `${side} ${quantity} ${ticker}: ${await res.text()}`).toBeTruthy();
  await expect(
    bar.getByText(new RegExp(`^${side.toUpperCase()} ${quantity} ${ticker} @ \\$\\d`)),
  ).toBeVisible();
}

function positionRow(page: Page, ticker: string): Locator {
  return tickerRow(panel(page, "Positions"), ticker);
}

function heatmapTile(page: Page, ticker: string): Locator {
  return panel(page, "Portfolio Heatmap")
    .locator("div[style]")
    .filter({ has: page.getByText(ticker, { exact: true }) });
}

/** Background colour and P&L label of a heatmap tile, read in one go. */
async function readTile(tile: Locator): Promise<{ bg: string; pct: string; pctClass: string }> {
  return tile.evaluate((el) => {
    const label = el.querySelectorAll("span")[1];
    return {
      bg: getComputedStyle(el).backgroundColor,
      pct: label?.textContent ?? "",
      pctClass: label?.className ?? "",
    };
  });
}

test.describe("Fresh start", () => {
  test("shows default watchlist, $10k balance and streaming prices", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("FinAlly");

    // $10k cash and $10k total value before any trade.
    await expect(headerAmount(page, "Cash")).toHaveText("$10,000.00");
    await expect(headerAmount(page, "Portfolio")).toHaveText("$10,000.00");

    // All ten default tickers are listed.
    const watchlist = panel(page, "Watchlist");
    for (const ticker of DEFAULT_WATCHLIST) {
      await expect(tickerRow(watchlist, ticker)).toBeVisible();
    }

    // Prices arrive over SSE and keep changing.
    await expect(statusText(page)).toHaveText("connected", { timeout: 15_000 });
    const priceCell = tickerRow(watchlist, "AAPL").getByRole("cell").nth(1);
    await expect(priceCell).toHaveText(/^\d+\.\d{2}$/, { timeout: 15_000 });
    const firstPrice = await priceCell.innerText();
    await expect(priceCell).not.toHaveText(firstPrice, { timeout: 15_000 });
  });
});

test.describe("Watchlist CRUD", () => {
  test("add and remove a ticker", async ({ page }) => {
    await openApp(page);
    const watchlist = panel(page, "Watchlist");

    const input = watchlist.getByPlaceholder("Add ticker");
    const added = page.waitForResponse(
      (r) => r.url().endsWith("/api/watchlist") && r.request().method() === "POST",
    );
    await input.fill("SNAP");
    await input.press("Enter");
    expect((await added).ok()).toBeTruthy();
    await expect(tickerRow(watchlist, "SNAP")).toBeVisible();

    // The addition is persisted by the backend.
    await page.reload();
    await expect(tickerRow(panel(page, "Watchlist"), "SNAP")).toBeVisible();

    const removed = page.waitForResponse(
      (r) => r.url().endsWith("/api/watchlist/SNAP") && r.request().method() === "DELETE",
    );
    await tickerRow(panel(page, "Watchlist"), "SNAP").getByTitle("Remove").click();
    expect((await removed).ok()).toBeTruthy();
    await expect(tickerRow(panel(page, "Watchlist"), "SNAP")).toHaveCount(0);

    await page.reload();
    await expect(tickerRow(panel(page, "Watchlist"), "AAPL")).toBeVisible();
    await expect(tickerRow(panel(page, "Watchlist"), "SNAP")).toHaveCount(0);
  });
});

test.describe("Trading", () => {
  test("buy shares: cash decreases, position appears, portfolio updates", async ({ page }) => {
    await openApp(page);
    await expect(positionRow(page, "AAPL")).toHaveCount(0);
    const cashBefore = await readCash(page);

    await trade(page, "buy", "AAPL", 5);

    await expect.poll(() => readCash(page)).toBeLessThan(cashBefore);
    const row = positionRow(page, "AAPL");
    await expect(row).toBeVisible();
    await expect(row.getByRole("cell").nth(1)).toHaveText("5");
    await expect(heatmapTile(page, "AAPL")).toBeVisible();

    // Cash spent ≈ 5 × fill price; total value stays close to $10k.
    const spent = cashBefore - (await readCash(page));
    expect(spent).toBeGreaterThan(5 * 50);
    expect(spent).toBeLessThan(5 * 1000);
    const total = parseMoney(await headerAmount(page, "Portfolio").innerText());
    expect(total).toBeGreaterThan(9_000);
    expect(total).toBeLessThan(11_000);
  });

  test("sell shares: cash increases, position updates then disappears", async ({ page }) => {
    await openApp(page, "MSFT");
    await trade(page, "buy", "MSFT", 4);
    const row = positionRow(page, "MSFT");
    await expect(row.getByRole("cell").nth(1)).toHaveText("4");

    // Partial sell: cash goes up, quantity goes down.
    const cashAfterBuy = await readCash(page);
    await trade(page, "sell", "MSFT", 1);
    await expect.poll(() => readCash(page)).toBeGreaterThan(cashAfterBuy);
    await expect(row.getByRole("cell").nth(1)).toHaveText("3");

    // Selling the rest closes the position.
    const cashAfterPartial = await readCash(page);
    await trade(page, "sell", "MSFT", 3);
    await expect.poll(() => readCash(page)).toBeGreaterThan(cashAfterPartial);
    await expect(positionRow(page, "MSFT")).toHaveCount(0);
    await expect(heatmapTile(page, "MSFT")).toHaveCount(0);
  });
});

test.describe("Portfolio visualization", () => {
  test("heatmap tile after a buy is coloured by its P&L", async ({ page }) => {
    await openApp(page, "JPM");
    await trade(page, "buy", "JPM", 2);

    const tile = heatmapTile(page, "JPM");
    await expect(tile).toBeVisible();
    const { bg, pct, pctClass } = await readTile(tile);
    expect(pct).toMatch(/^[+-]\d+\.\d%$/);
    if (pct.startsWith("+")) {
      expect(bg).toMatch(GREEN_TILE);
      expect(pctClass).toContain("text-green");
    } else {
      expect(bg).toMatch(RED_TILE);
      expect(pctClass).toContain("text-red");
    }
  });

  test("heatmap shows profit tiles green and loss tiles red", async ({ page }) => {
    // Pin the positions so one is far in profit and one far in loss; the live
    // SSE price still drives the P&L, as it does in the real app.
    await page.route("**/api/portfolio", (route) =>
      route.fulfill({
        json: {
          cash_balance: 5_000,
          total_value: 10_000,
          positions: [
            { ticker: "GOOGL", quantity: 10, avg_cost: 1, current_price: 175,
              unrealized_pnl: 1740, pnl_percent: 17400 },
            { ticker: "AMZN", quantity: 10, avg_cost: 100_000, current_price: 185,
              unrealized_pnl: -998_150, pnl_percent: -99.8 },
          ],
        },
      }),
    );
    await openApp(page, "AMZN");

    const winner = await readTile(heatmapTile(page, "GOOGL"));
    expect(winner.bg).toMatch(GREEN_TILE);
    expect(winner.pct).toMatch(/^\+/);
    expect(winner.pctClass).toContain("text-green");

    const loser = await readTile(heatmapTile(page, "AMZN"));
    expect(loser.bg).toMatch(RED_TILE);
    expect(loser.pct).toMatch(/^-/);
    expect(loser.pctClass).toContain("text-red");
  });

  test("P&L chart plots portfolio snapshots", async ({ page, request }) => {
    await openApp(page);
    // Every trade records a snapshot, so this guarantees at least two points.
    await trade(page, "buy", "AAPL", 1);
    await trade(page, "sell", "AAPL", 1);

    const history = await (await request.get("/api/portfolio/history")).json();
    expect(Array.isArray(history)).toBeTruthy();
    expect(history.length).toBeGreaterThanOrEqual(2);

    // The chart fetches history on mount.
    await page.reload();
    const pnl = panel(page, "P&L");
    await expect(pnl.getByText("Waiting for data...")).toHaveCount(0, { timeout: 15_000 });
    const line = pnl.locator("path.recharts-line-curve");
    await expect(line).toBeVisible();
    const d = (await line.getAttribute("d")) ?? "";
    // "M x,y" then at least one more segment: two or more plotted points.
    expect(d).toMatch(/^M\s*[-\d.]+[ ,][-\d.]+.*[LC]/);
  });
});

test.describe("AI Chat", () => {
  test("mocked reply shows the executed trade inline", async ({ page }) => {
    await openApp(page, "TSLA");
    await expect(positionRow(page, "TSLA")).toHaveCount(0);

    // Heading -> its header bar -> the chat panel.
    const chat = page.getByRole("heading", { name: "AI Chat" }).locator("../..");
    await expect(chat.getByText("Ask about stocks, trade, or manage your watchlist.")).toBeVisible();

    await chat.getByPlaceholder("Message...").fill("Buy TSLA");
    await chat.getByRole("button", { name: "Send" }).click();

    await expect(chat.getByText("Buy TSLA", { exact: true })).toBeVisible();
    await expect(chat.getByText("Buying 10 shares of TSLA for you.")).toBeVisible({
      timeout: 15_000,
    });
    // Inline trade confirmation badge inside the assistant reply.
    await expect(chat.getByText("Bought 10 TSLA", { exact: true })).toBeVisible();

    // The trade really executed: the positions table picks it up.
    await expect(positionRow(page, "TSLA").getByRole("cell").nth(1)).toHaveText("10");
  });

  test("chat panel collapses and expands", async ({ page }) => {
    await page.goto("/");

    await page.getByLabel("Collapse chat").click();
    await expect(page.getByRole("heading", { name: "AI Chat" })).toHaveCount(0);

    await page.getByLabel("Expand chat").click();
    await expect(page.getByRole("heading", { name: "AI Chat" })).toBeVisible();
  });
});

/**
 * A TCP proxy in front of the app. drop() resets every open connection and
 * refuses new ones until restore(), which is what a server restart or network
 * blip looks like to the browser. (Chromium's offline emulation does not cut
 * an EventSource stream that is already open, so it cannot test this.)
 */
async function startProxy(target: string) {
  const { hostname, port } = new URL(target);
  const sockets = new Set<net.Socket>();
  let accepting = true;
  const server = net.createServer((client) => {
    if (!accepting) {
      client.destroy();
      return;
    }
    const upstream = net.connect(Number(port || 80), hostname);
    sockets.add(client);
    sockets.add(upstream);
    const cleanup = () => {
      client.destroy();
      upstream.destroy();
      sockets.delete(client);
      sockets.delete(upstream);
    };
    client.on("error", cleanup).on("close", cleanup);
    upstream.on("error", cleanup).on("close", cleanup);
    client.pipe(upstream);
    upstream.pipe(client);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port: proxyPort } = server.address() as net.AddressInfo;
  return {
    url: `http://127.0.0.1:${proxyPort}`,
    drop() {
      accepting = false;
      for (const s of sockets) s.destroy();
    },
    restore() {
      accepting = true;
    },
    async close() {
      this.drop();
      await new Promise((resolve) => server.close(resolve));
    },
  };
}

test.describe("SSE resilience", () => {
  test("status dot goes yellow on disconnect and green on reconnect", async ({
    page,
    baseURL,
  }) => {
    const proxy = await startProxy(baseURL ?? "http://localhost:8000");
    try {
      await page.goto(proxy.url);
      await expect(statusText(page)).toHaveText("connected", { timeout: 15_000 });
      await expect(statusDot(page)).toHaveClass(/\bbg-green\b/);
      const priceCell = tickerRow(panel(page, "Watchlist"), "AAPL").getByRole("cell").nth(1);
      await expect(priceCell).toHaveText(/^\d+\.\d{2}$/, { timeout: 15_000 });

      // Cut the live stream and refuse reconnects.
      proxy.drop();
      await expect(statusText(page)).toHaveText("reconnecting", { timeout: 15_000 });
      await expect(statusDot(page)).toHaveClass(/\bbg-accent-yellow\b/);

      // While the server is unreachable, no new prices arrive.
      const frozen = await priceCell.innerText();
      await page.waitForTimeout(2_000);
      await expect(priceCell).toHaveText(frozen);
      await expect(statusText(page)).toHaveText("reconnecting");

      // EventSource retries on its own once the server is reachable again.
      proxy.restore();
      await expect(statusText(page)).toHaveText("connected", { timeout: 20_000 });
      await expect(statusDot(page)).toHaveClass(/\bbg-green\b/);

      // And prices flow again.
      await expect(priceCell).not.toHaveText(frozen, { timeout: 15_000 });
    } finally {
      await proxy.close();
    }
  });
});
