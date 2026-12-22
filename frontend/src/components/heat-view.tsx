"use client";
import { useEffect, useRef, useState } from "react";
import { SavedShapes } from "@/components/shape-canvas";
import { Empty } from "@/components/ui/display";
import { useRules } from "@/hooks/use-rules";
import { useVideoStream } from "@/hooks/use-video-stream";
import { CHANGE, changeColor, changes, duration, HEAT, heatColor, heatLimits } from "@/lib/heat";
import type { Camera, Heatmap } from "@/types/api";

export const VIEWS = [["dwell", "Time spent"], ["visits", "People passing"], ["stay", "Time per visit"], ["change", "Change from before"]] as const;
export type View = (typeof VIEWS)[number][0];

/** Cells over the picture of the camera, or over a plain sheet when it is off. */
export function HeatView({ camera, data, view }: { camera: Camera; data: Heatmap; view: View }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const { register } = useVideoStream(camera.is_enabled ? [camera.id] : [], "preview");
  useEffect(() => register(camera.id, (image, header) => {
    const target = canvas.current;
    if (!target) return;
    if (target.width !== header.width) [target.width, target.height] = [header.width, header.height];
    target.getContext("2d")?.drawImage(image, 0, 0);
  }), [camera.id, register]);
  const zones = useRules().data?.zones.filter((z) => z.camera_id === camera.id) ?? [];
  const { columns, rows, dwell, visits } = data.current;
  const before = data.previous;
  const values = view === "visits" ? visits : view === "stay" ? dwell.map((s, i) => (visits[i] ? s / visits[i] : 0)) : dwell;
  const change = view === "change" && before?.dwell.length ? changes(dwell, before.dwell) : null;
  const largest = change ? Math.max(...change.map(Math.abs)) : 0;
  const limits = heatLimits(values);
  const color = (i: number) => (change ? changeColor(change[i]!, largest) : heatColor(values[i]!, limits));
  const describe = (i: number) =>
    change
      ? `${change[i]! >= 0 ? "+" : ""}${(change[i]! * 100).toFixed(1)} points of all time spent`
      : view === "visits" ? `${visits[i]} passed` : `${duration(values[i]!)} ${view === "stay" ? "per visit" : "in total"}`;
  const [w, h] = [1600, 900];
  if (view === "change" && !change) return <Empty title="Nothing to compare with">The period before has no data, or too few tracks.</Empty>;
  return (
    <figure>
      <div className="relative aspect-video overflow-hidden bg-black" onPointerLeave={() => setHover(null)}>
        <canvas ref={canvas} aria-hidden className="absolute inset-0 size-full opacity-60" />
        <svg role="img" aria-label={`${VIEWS.find(([key]) => key === view)![1]} at ${camera.name}`} data-testid="heatmap" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="absolute inset-0 size-full">
          {values.map((_, i) => {
            const fill = color(i);
            return <rect key={i} x={(i % columns) * (w / columns)} y={Math.floor(i / columns) * (h / rows)} width={w / columns} height={h / rows} fill={fill ?? "transparent"} fillOpacity={0.7} onPointerEnter={() => setHover(i)} stroke={hover === i ? "#e6ebf3" : "none"} strokeWidth={2} />;
          })}
          <g className="pointer-events-none"><SavedShapes zones={zones} boundaries={[]} width={w} height={h} /></g>
        </svg>
        {hover !== null && color(hover) && (
          <div className="pointer-events-none absolute z-10 -translate-x-1/2 whitespace-nowrap rounded-md border border-line-strong/60 bg-raised px-2.5 py-1.5 text-[13px] shadow-xl" style={{ left: `${Math.min(85, Math.max(15, ((hover % columns) / columns) * 100))}%`, top: `${Math.min(80, ((Math.floor(hover / columns) + 1.4) / rows) * 100)}%` }}>
            {describe(hover)}
          </div>
        )}
      </div>
      <figcaption className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-[13px] text-muted">
        <span>{change ? "Less than before" : "Less"}</span>
        <span aria-hidden className="flex">{(change ? CHANGE : HEAT).map((c) => <span key={c} className="h-3 w-7" style={{ background: c }} />)}</span>
        <span>{change ? "More than before" : view === "visits" ? `More, up to ${Math.max(...values)}` : `More, up to ${duration(Math.max(...values))}`}</span>
        <span className="ml-auto">Counted where the feet are</span>
      </figcaption>
    </figure>
  );
}
