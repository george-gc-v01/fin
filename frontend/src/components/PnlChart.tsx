"use client";

import { useEffect, useState } from "react";
import { LineChart, Line, XAxis, YAxis, ResponsiveContainer, Tooltip } from "recharts";
import { api, type SnapshotResponse } from "@/lib/api";

const REFRESH_MS = 30_000;

// Precision follows the visible range so neighbouring ticks stay distinct.
function formatAxisValue(value: number, range: number): string {
  if (range >= 1000) return `$${(value / 1000).toFixed(1)}k`;
  const digits = range >= 10 ? 0 : 2;
  return `$${value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

interface PnlChartProps {
  /** Change this to refetch immediately, e.g. after a trade. */
  refreshKey?: number;
}

export default function PnlChart({ refreshKey = 0 }: PnlChartProps) {
  const [snapshots, setSnapshots] = useState<SnapshotResponse[]>([]);

  useEffect(() => {
    let mounted = true;

    async function fetchHistory() {
      try {
        const data = await api.getPortfolioHistory();
        if (mounted) setSnapshots(data);
      } catch {
        // silently retry on next interval
      }
    }

    fetchHistory();
    const interval = setInterval(fetchHistory, REFRESH_MS);
    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, [refreshKey]);

  if (snapshots.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-xs text-text-secondary">
        Waiting for data...
      </div>
    );
  }

  const chartData = snapshots.map((s) => ({
    time: new Date(s.recorded_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    value: s.total_value,
  }));

  const values = chartData.map((d) => d.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  // The floor keeps ticks at least a cent apart when values barely move.
  const padding = max === min ? 100 : Math.max((max - min) * 0.1, 0.05);
  const range = max - min + 2 * padding;

  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={chartData} margin={{ top: 4, right: 4, bottom: 4, left: 4 }}>
        <XAxis dataKey="time" tick={{ fontSize: 9, fill: "#8b949e" }} tickLine={false} axisLine={false} />
        <YAxis
          domain={[min - padding, max + padding]}
          tick={{ fontSize: 9, fill: "#8b949e" }}
          tickLine={false}
          axisLine={false}
          tickFormatter={(v: number) => formatAxisValue(v, range)}
          width={56}
        />
        <Tooltip
          contentStyle={{ background: "#161b22", border: "1px solid #30363d", fontSize: 11 }}
          labelStyle={{ color: "#8b949e" }}
          formatter={(v) => [`$${Number(v).toFixed(2)}`, "Value"]}
        />
        <Line
          type="monotone"
          dataKey="value"
          stroke="#209dd7"
          strokeWidth={1.5}
          // A line needs two points; show a lone snapshot as a dot.
          dot={chartData.length === 1}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
