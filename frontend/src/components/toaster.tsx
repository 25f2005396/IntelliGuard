"use client";
import { CircleAlert, CircleCheck, X } from "lucide-react";
import { useToasts } from "@/store/toasts";

export function Toaster() {
  const { toasts, dismiss } = useToasts();
  return (
    <div aria-live="polite" className="fixed bottom-4 right-4 z-[60] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2">
      {toasts.map(({ id, message, tone }) => (
        <div key={id} className="flex items-start gap-2.5 rounded-md border border-line-strong/60 bg-raised p-3 shadow-xl">
          {tone === "ok" ? (
            <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" />
          ) : (
            <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-critical" />
          )}
          <span className="flex-1">{message}</span>
          <button type="button" aria-label="Dismiss" onClick={() => dismiss(id)} className="text-muted hover:text-ink">
            <X className="size-4" />
          </button>
        </div>
      ))}
    </div>
  );
}
