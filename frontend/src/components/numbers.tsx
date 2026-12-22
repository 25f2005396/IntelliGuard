import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { SEVERITIES } from "@/lib/security";
import { TONE_TEXT, type Tone } from "@/components/ui/display";
import type { Severity } from "@/types/api";

export type Figure = { label: string; value: ReactNode; note?: ReactNode; tone?: Tone };

/** The most important numbers in one row. */
export function Figures({ items, className }: { items: Figure[]; className?: string }) {
  return (
    <dl className={cn("grid gap-px overflow-hidden rounded-md border border-line bg-line", className)}>
      {items.map(({ label, value, note, tone }) => (
        <div key={label} className="bg-panel px-4 py-3">
          <dt className="text-[13px] text-muted">{label}</dt>
          <dd className={cn("mt-0.5 text-2xl font-semibold tabular-nums", tone && TONE_TEXT[tone])}>{value}</dd>
          {note && <dd className="text-[13px] text-muted">{note}</dd>}
        </div>
      ))}
    </dl>
  );
}

const FILL = { ok: "bg-ok", info: "bg-info", medium: "bg-medium", high: "bg-high", critical: "bg-critical", off: "bg-line-strong" };

/** How many of each severity, as bars with their numbers. */
export function SeverityBars({ counts }: { counts: Record<Severity, number> }) {
  const rows = Object.entries(counts) as [Severity, number][];
  const most = Math.max(1, ...rows.map(([, n]) => n));
  return (
    <ul className="space-y-2 p-4">
      {rows.map(([severity, n]) => (
        <li key={severity} className="grid grid-cols-[7rem_1fr_3rem] items-center gap-3">
          <span>{SEVERITIES[severity].label}</span>
          <span aria-hidden className="h-2 overflow-hidden rounded-full bg-raised"><span className={cn("block h-full rounded-full", FILL[SEVERITIES[severity].tone])} style={{ width: `${(n / most) * 100}%` }} /></span>
          <span className="text-right tabular-nums">{n}</span>
        </li>
      ))}
    </ul>
  );
}

export const percent = (share: number | null) => (share === null ? "No data" : `${(share * 100).toFixed(share > 0.999 && share < 1 ? 2 : 1)}%`);
