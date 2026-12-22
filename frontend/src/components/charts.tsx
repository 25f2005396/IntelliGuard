"use client";
import { useState } from "react";
import { Cell, Table } from "@/components/ui/display";
import { cn } from "@/lib/cn";

export type Series = { name: string; values: (number | null)[] };
const COLORS = ["var(--color-series-1)", "var(--color-series-2)"];

/** A round number at or above the largest value, that divides into four. */
export function niceTop(largest: number): number {
  if (largest <= 0) return 1;
  const size = 10 ** Math.floor(Math.log10(largest));
  return [1, 2, 4, 8, 10].map((n) => n * size).find((n) => n >= largest)!;
}

/** Columns for one or two series over the same labels, with the numbers as a table for those who prefer it. */
export function ColumnChart({ title, unit, labels, series, format = String, labelEvery = 1, head = "Time" }: {
  title: string;
  unit: string;
  labels: string[];
  series: Series[];
  format?: (value: number) => string;
  labelEvery?: number;
  head?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const top = niceTop(Math.max(0, ...series.flatMap((s) => s.values.map((v) => v ?? 0))));
  const text = (value: number | null) => (value === null ? "No data" : format(value));
  return (
    <figure>
      <figcaption className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3 text-[13px] text-muted">
        <span className="flex flex-wrap items-center gap-x-4">
          {unit}
          {series.length > 1 &&
            series.map((s, i) => (
              <span key={s.name} className="inline-flex items-center gap-1.5 text-ink">
                <span aria-hidden className="size-2.5 rounded-sm" style={{ background: COLORS[i] }} />
                {s.name}
              </span>
            ))}
        </span>
        <button type="button" onClick={() => setAsTable(!asTable)} className="text-info hover:underline">{asTable ? "Show chart" : "Show table"}</button>
      </figcaption>
      {asTable ? (
        <div className="max-h-72 overflow-y-auto">
          <Table head={[head, ...series.map((s) => s.name)]}>
            {labels.map((label, i) => (
              <tr key={label}>
                <Cell className="py-1.5">{label}</Cell>
                {series.map((s) => <Cell key={s.name} className="py-1.5 tabular-nums">{text(s.values[i]!)}</Cell>)}
              </tr>
            ))}
          </Table>
        </div>
      ) : (
        <div role="img" aria-label={`${title}. Use “Show table” for the numbers.`} className="p-4 pl-14" onPointerLeave={() => setActive(null)}>
          <div className="relative h-48">
            {[0, 0.25, 0.5, 0.75, 1].map((part) => (
              <div key={part} className={cn("absolute inset-x-0 border-t", part ? "border-line/70" : "border-line-strong")} style={{ bottom: `${part * 100}%` }}>
                <span className="absolute -left-2 -translate-x-full -translate-y-1/2 text-[12px] text-muted tabular-nums">{format(top * part)}</span>
              </div>
            ))}
            <div className="absolute inset-0 flex">
              {labels.map((label, i) => (
                <div key={label} data-column={label} onPointerEnter={() => setActive(i)} className={cn("relative flex h-full flex-1 items-end justify-center gap-0.5 px-0.5", active === i && "bg-raised/60")}>
                  {series.map((s, j) => (
                    <div key={s.name} className="w-full max-w-6 rounded-t-[4px]" style={{ height: `${((s.values[i] ?? 0) / top) * 100}%`, background: COLORS[j] }} />
                  ))}
                </div>
              ))}
            </div>
            {active !== null && (
              <div className="pointer-events-none absolute bottom-full z-10 mb-1 -translate-x-1/2 whitespace-nowrap rounded-md border border-line-strong/60 bg-raised px-2.5 py-1.5 text-[13px] shadow-xl" style={{ left: `${Math.min(88, Math.max(12, ((active + 0.5) / labels.length) * 100))}%` }}>
                <span className="block text-muted">{labels[active]}</span>
                {series.map((s) => <span key={s.name} className="block tabular-nums">{series.length > 1 && `${s.name}: `}{text(s.values[active]!)}</span>)}
              </div>
            )}
          </div>
          <div className="mt-1.5 flex text-[12px] text-muted tabular-nums">
            {labels.map((label, i) => <span key={label} className="relative h-4 flex-1">{i % labelEvery === 0 && <span className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap">{label}</span>}</span>)}
          </div>
        </div>
      )}
    </figure>
  );
}
