"use client";

import { useState } from "react";
import { DataTable, LegendKey, YAxis } from "./ChartParts";
import { niceTicks } from "./scale";
import { monthLabel, naira } from "@/lib/format";
import type { Insights } from "@/lib/types";

const IN = "bg-primary";
const OUT = "bg-faint";
const short = (month: string) => monthLabel(month).slice(0, 3);

/**
 * Money in against money out, month by month. Green against grey stays readable with any colour vision.
 * The figures for the month on screen are always written out, so they can be read without a mouse.
 */
export default function TrendChart({ data, month, onPick }: { data: Insights["trend"]; month: string; onPick: (month: string) => void }) {
  const [hovered, setHovered] = useState<string | null>(null);
  const shown = data.find((d) => d.month === hovered) ?? data.find((d) => d.month === month) ?? data[data.length - 1];
  const ticks = niceTicks(Math.max(...data.flatMap((d) => [d.income, d.spent])));
  const top = ticks[ticks.length - 1];
  const bar = (value: number, colour: string) => (
    <span className={`flex-1 max-w-[24px] rounded-t ${colour}`} style={{ height: `${(value / top) * 100}%`, minHeight: value > 0 ? 2 : 0 }} />
  );

  return (
    <div>
      <p className="text-sm font-bold">{monthLabel(shown.month)}</p>
      <div className="flex flex-wrap gap-x-4 gap-y-1 mt-1 mb-5">
        <LegendKey className={`w-2.5 h-2.5 rounded-sm ${IN}`} label={`Money in ${naira(shown.income)}`} />
        <LegendKey className={`w-2.5 h-2.5 rounded-sm ${OUT}`} label={`Money out ${naira(shown.spent)}`} />
      </div>
      <div className="relative h-44">
        <YAxis ticks={ticks} />
        <div className="absolute inset-0 pl-11 flex">
          {data.map((d) => (
            <button
              key={d.month}
              onClick={() => onPick(d.month)}
              // Nothing was logged, so there is nothing to open
              disabled={!d.income && !d.spent && d.month !== month}
              aria-pressed={d.month === month}
              onPointerEnter={(e) => e.pointerType === "mouse" && setHovered(d.month)}
              onPointerLeave={() => setHovered(null)}
              onFocus={() => setHovered(d.month)}
              onBlur={() => setHovered(null)}
              aria-label={`${monthLabel(d.month)}: ${naira(d.income)} in, ${naira(d.spent)} out. Show this month`}
              className={`flex-1 h-full flex items-end justify-center gap-0.5 px-1.5 rounded-t-lg ${d.month === month ? "bg-surface-2" : hovered === d.month ? "bg-surface-2/50" : ""}`}
            >
              {bar(d.income, IN)}
              {bar(d.spent, OUT)}
            </button>
          ))}
        </div>
      </div>
      <div aria-hidden className="pl-11 flex mt-1.5">
        {data.map((d) => (
          <span key={d.month} className={`flex-1 text-center text-[11px] ${d.month === month ? "font-bold text-ink" : "text-muted"}`}>{short(d.month)}</span>
        ))}
      </div>
      <DataTable
        head={["Month", "In", "Out", "Kept"]}
        rows={data.map((d) => [monthLabel(d.month), naira(d.income), naira(d.spent), naira(d.income - d.spent)])}
      />
    </div>
  );
}
