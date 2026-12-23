"use client";

import { useState } from "react";
import { ChartTooltip, DataTable, LegendKey, YAxis } from "./ChartParts";
import { niceTicks } from "./scale";
import { naira } from "@/lib/format";
import type { Insights } from "@/lib/types";

const THIS = "w-3 h-0.5 rounded bg-primary";
const LAST = "w-3 h-0.5 rounded bg-faint";

/** Running total of spending, day by day, against the month before. */
export default function PaceChart({ daily, names, forecast, days }: {
  daily: Insights["daily"];
  names: { current: string; previous: string };
  forecast: number | null;
  /** Days in the month shown; the forecast lands on the last one */
  days: number;
}) {
  const [active, setActive] = useState<number | null>(null);
  const last = daily.length - 1;
  const ticks = niceTicks(Math.max(forecast ?? 0, ...daily.flatMap((d) => [d.spent ?? 0, d.previous ?? 0])));
  const top = ticks[ticks.length - 1];
  const x = (i: number) => (i / last) * 100;
  const y = (v: number) => 100 - (v / top) * 100;

  const path = (key: "spent" | "previous") =>
    daily.flatMap((d, i) => (d[key] === null ? [] : [`${x(i).toFixed(2)},${y(d[key]!).toFixed(2)}`])).join(" ");
  const known = daily.filter((d) => d.spent !== null);
  const now = known[known.length - 1];
  const showForecast = forecast !== null && !!now && now.day < days;

  const pick = (e: React.PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    setActive(Math.max(0, Math.min(last, Math.round(((e.clientX - box.left) / box.width) * last))));
  };
  const onKey = (e: React.KeyboardEvent) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    setActive((a) => Math.max(0, Math.min(last, (a ?? (now?.day ?? 1) - 1) + step)));
  };
  const point = active === null ? null : daily[active];
  const dot = (value: number | null, colour: string) => value !== null && active !== null && (
    <span
      className={`absolute w-2.5 h-2.5 -ml-[5px] -mt-[5px] rounded-full ring-2 ring-surface ${colour}`}
      style={{ left: `${x(active)}%`, top: `${y(value)}%` }}
    />
  );

  return (
    <div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 mb-5">
        <LegendKey className={THIS} label={names.current} />
        <LegendKey className={LAST} label={names.previous} />
        {showForecast && <LegendKey className="w-3 border-t-2 border-dashed border-primary" label={`Forecast ${naira(forecast!, { compact: true })}`} />}
      </div>
      <div className="relative h-44">
        <YAxis ticks={ticks} />
        <div
          className="absolute inset-y-0 left-11 right-1.5 touch-pan-y"
          tabIndex={0}
          role="group"
          aria-label={`Spending by day in ${names.current} against ${names.previous}. Use the left and right arrow keys to read each day.`}
          onPointerMove={pick}
          onPointerDown={pick}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive((a) => a ?? (now?.day ?? 1) - 1)}
          onBlur={() => setActive(null)}
          onKeyDown={onKey}
        >
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="w-full h-full overflow-visible" aria-hidden fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round">
            <polyline points={path("previous")} stroke="rgb(var(--faint))" vectorEffect="non-scaling-stroke" />
            {showForecast && (
              <line
                x1={x(now.day - 1)} y1={y(now.spent!)} x2={x(days - 1)} y2={y(forecast!)}
                stroke="rgb(var(--primary))" strokeWidth={1.5} strokeDasharray="4 4" vectorEffect="non-scaling-stroke"
              />
            )}
            <polyline points={path("spent")} stroke="rgb(var(--primary))" vectorEffect="non-scaling-stroke" />
          </svg>
          {point && (
            <>
              <span className="absolute inset-y-0 w-px bg-muted/50" style={{ left: `${x(active!)}%` }} />
              {dot(point.previous, "bg-faint")}
              {dot(point.spent, "bg-primary")}
              <ChartTooltip
                left={x(active!)}
                title={`By day ${point.day}`}
                rows={[
                  ...(point.spent !== null ? [{ key: THIS, label: names.current, value: naira(point.spent) }] : []),
                  ...(point.previous !== null ? [{ key: LAST, label: names.previous, value: naira(point.previous) }] : []),
                ]}
              />
            </>
          )}
        </div>
      </div>
      <div aria-hidden className="relative h-4 ml-11 mr-1.5 mt-1.5 text-[11px] text-muted">
        {[1, 8, 15, 22, 29].map((d) => <span key={d} className="absolute -translate-x-1/2" style={{ left: `${x(d - 1)}%` }}>{d}</span>)}
      </div>
      <DataTable
        head={["Day", names.current, names.previous]}
        rows={daily.map((d) => [String(d.day), d.spent === null ? "–" : naira(d.spent), d.previous === null ? "–" : naira(d.previous)])}
      />
    </div>
  );
}
