import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/cn";
import { Button } from "./button";

export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-0.5 max-w-[70ch] text-muted">{description}</p>}
      </div>
      {actions}
    </header>
  );
}

export function Panel({ title, actions, children, className }: { title?: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={cn("rounded-md border border-line bg-panel", className)}>
      {title && (
        <div className="flex min-h-11 items-center justify-between gap-3 border-b border-line px-4">
          <h2 className="font-semibold">{title}</h2>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

const TONES = {
  ok: "bg-ok",
  info: "bg-info",
  medium: "bg-medium",
  high: "bg-high",
  critical: "bg-critical",
  off: "bg-line-strong",
} as const;
export type Tone = keyof typeof TONES;
export const TONE_TEXT: Record<Tone, string> = {
  ok: "text-ok",
  info: "text-info",
  medium: "text-medium",
  high: "text-high",
  critical: "text-critical",
  off: "text-muted",
};

/** The words carry the meaning; the dot only reinforces it. */
export function Status({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap align-top">
      <span aria-hidden className={cn("size-2 rounded-full", TONES[tone])} />
      {children}
    </span>
  );
}

export function Meter({ label, value, detail, warnAt = 85 }: { label: string; value: number; detail: string; warnAt?: number }) {
  const percent = Math.min(100, Math.max(0, value));
  const high = percent >= warnAt;
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between gap-3">
        <span>{label}</span>
        <span className="text-right text-[13px] text-muted">
          {detail}
          {high && <span className="ml-2 font-medium text-high">High</span>}
        </span>
      </div>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(percent)}
        aria-valuetext={detail}
        className="h-1.5 overflow-hidden rounded-full bg-raised"
      >
        <div className={cn("h-full rounded-full", high ? "bg-high" : "bg-info")} style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
      {items.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-muted">{name}</dt>
          <dd className="min-w-0 break-words text-right tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-[52ch] text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-3 p-4">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-5 animate-pulse rounded-sm bg-raised" />
      ))}
    </div>
  );
}

/** Loading, error and data states for one query, so no page can forget one. */
export function QueryView<T>({ query, rows, children }: {
  query: { data: T | undefined; error: Error | null; refetch: () => unknown };
  rows?: number;
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return children(query.data);
  if (query.error)
    return (
      <div role="alert">
        <Empty title="This could not be loaded" action={<Button onClick={() => query.refetch()}>Try again</Button>}>
          {query.error.message}
        </Empty>
      </div>
    );
  return <Loading rows={rows} />;
}

export function Table({ head, children }: { head: ReactNode[]; children: ReactNode }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-left">
        <thead>
          <tr className="border-b border-line">
            {head.map((cell, i) => (
              <th key={i} scope="col" className="whitespace-nowrap px-4 py-2.5 text-[13px] font-medium text-muted">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}

export function Cell({ className, ...props }: ComponentProps<"td">) {
  return <td className={cn("px-4 py-2.5 align-middle", className)} {...props} />;
}

export function Pagination({ page, pageSize, total, onChange }: { page: number; pageSize: number; total: number; onChange: (page: number) => void }) {
  const last = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  return (
    <nav aria-label="Pagination" className="flex items-center justify-between gap-3 border-t border-line px-4 py-2.5">
      <span className="text-[13px] text-muted tabular-nums">
        {from} to {Math.min(page * pageSize, total)} of {total}
      </span>
      <div className="flex gap-2">
        <Button disabled={page <= 1} onClick={() => onChange(page - 1)}>Previous</Button>
        <Button disabled={page >= last} onClick={() => onChange(page + 1)}>Next</Button>
      </div>
    </nav>
  );
}
