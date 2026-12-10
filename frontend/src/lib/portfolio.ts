import type { PortfolioResponse } from "@/lib/api";
import type { PriceMap } from "@/hooks/useMarketData";

/**
 * Portfolio total value marked to the latest streamed prices.
 *
 * Starts from the server's total_value and adjusts each position by the
 * difference between its live SSE price and the current_price the server
 * valued it at, so the header updates live between portfolio refreshes.
 */
export function liveTotalValue(
  portfolio: PortfolioResponse,
  prices: PriceMap,
): number {
  let total = portfolio.total_value;
  for (const pos of portfolio.positions) {
    const live = prices[pos.ticker]?.price;
    if (live != null) {
      total += (live - pos.current_price) * pos.quantity;
    }
  }
  return total;
}
