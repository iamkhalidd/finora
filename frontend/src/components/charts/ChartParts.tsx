import { naira } from "@/lib/format";

export function LegendKey({ className, label }: { className: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5 text-xs text-muted font-semibold">
      <span className={`shrink-0 ${className}`} /> {label}
    </span>
  );
}

/** Hairlines and amounts behind a plot. Sits in a box the height of the plot, left of `pl-11`. */
export function YAxis({ ticks }: { ticks: number[] }) {
  const top = ticks[ticks.length - 1];
  return (
    <div aria-hidden className="absolute inset-0 pointer-events-none">
      {ticks.map((t) => (
        <div key={t} className="absolute inset-x-0 flex items-center" style={{ bottom: `${(t / top) * 100}%`, transform: "translateY(50%)" }}>
          <span className="w-11 pr-2 text-right text-[11px] text-muted tabular-nums">{naira(t, { compact: true })}</span>
          <span className="flex-1 h-px bg-line" />
        </div>
      ))}
    </div>
  );
}

export function ChartTooltip({ title, rows, left }: { title: string; rows: { key: string; label: string; value: string }[]; left: number }) {
  return (
    <div
      role="status"
      className="absolute top-0 z-10 pointer-events-none rounded-xl border border-line bg-surface px-3 py-2 text-xs shadow-lg whitespace-nowrap"
      // Slides from left-aligned to right-aligned across the plot, so it never leaves the card
      style={{ left: `${left}%`, transform: `translateX(-${left}%)` }}
    >
      <p className="font-bold mb-1">{title}</p>
      {rows.map((r) => (
        <p key={r.label} className="flex items-center gap-1.5">
          <span className={`shrink-0 ${r.key}`} />
          <span className="text-muted">{r.label}</span>
          <span className="ml-auto pl-3 font-bold tabular-nums">{r.value}</span>
        </p>
      ))}
    </div>
  );
}

export function DataTable({ head, rows }: { head: string[]; rows: string[][] }) {
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer w-fit text-xs font-bold text-primary py-1">Show the numbers</summary>
      <div className="max-h-64 overflow-auto mt-2">
        <table className="w-full tabular-nums">
          <thead>
            <tr className="text-xs text-muted border-b border-line">
              {head.map((h, i) => <th key={h} scope="col" className={`font-semibold py-2 ${i ? "text-right" : "text-left"}`}>{h}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((r) => (
              <tr key={r[0]}>
                {r.map((c, i) => <td key={i} className={`py-2 ${i ? "text-right font-semibold" : "text-muted"}`}>{c}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
