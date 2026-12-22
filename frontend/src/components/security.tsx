"use client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { Empty, Loading, Status } from "@/components/ui/display";
import { fetchFile } from "@/lib/api";
import { cn } from "@/lib/cn";
import { SEVERITIES, STATUSES } from "@/lib/security";
import { arrow, toPath } from "@/lib/shapes";
import { BONES, VISIBLE_JOINT } from "@/lib/tracks";
import type { Boundary, Evidence, IncidentStatus, Point, SecurityEvent, Severity } from "@/types/api";

export const SeverityLabel = ({ value }: { value: Severity }) => <Status tone={SEVERITIES[value].tone}>{SEVERITIES[value].label}</Status>;

export const isClosed = (status: IncidentStatus) => status === "resolved" || status === "false_positive";

export const StatusLabel = ({ value }: { value: IncidentStatus }) => (
  <span className={cn("whitespace-nowrap", value === "new" && "font-semibold", isClosed(value) && "text-muted")}>{STATUSES[value]}</span>
);

/** A light line with a dark edge is visible on every picture. Its width does not depend on the zoom. */
function Outline({ points, closed, width, height, dashed }: { points: Point[]; closed: boolean; width: number; height: number; dashed?: boolean }) {
  const Shape = closed ? "polygon" : "polyline";
  const path = toPath(points, width, height);
  return (
    <>
      <Shape points={path} fill="none" stroke="rgb(0 0 0 / 0.6)" strokeWidth={4} vectorEffect="non-scaling-stroke" />
      <Shape points={path} fill={closed ? "rgb(230 235 243 / 0.1)" : "none"} stroke="#e6ebf3" strokeWidth={2} strokeDasharray={dashed ? "6 4" : undefined} vectorEffect="non-scaling-stroke" />
    </>
  );
}

/** A zone, or a line with arrows for the crossings that are reported. */
export function RuleShape({ points, direction, width, height }: {
  points: Point[];
  /** Only for lines. */
  direction?: Boundary["direction"];
  width: number;
  height: number;
}) {
  const tips = [];
  if (direction && points.length === 2) {
    const size = height / 14;
    const { x, y, dx, dy } = arrow(points as [Point, Point], width, height, size);
    for (const way of direction === "both" ? [1, -1] : direction === "forward" ? [1] : [-1]) {
      const [tx, ty] = [x + dx * way, y + dy * way];
      const [bx, by] = [x + dx * way * 0.55, y + dy * way * 0.55];
      const [sx, sy] = [(-dy * way) / 3, (dx * way) / 3];
      tips.push(
        <g key={way}>
          <line x1={x} y1={y} x2={bx} y2={by} stroke="#e6ebf3" strokeWidth={2} vectorEffect="non-scaling-stroke" />
          <polygon points={`${tx},${ty} ${bx + sx},${by + sy} ${bx - sx},${by - sy}`} fill="#e6ebf3" stroke="rgb(0 0 0 / 0.6)" strokeWidth={1} vectorEffect="non-scaling-stroke" />
        </g>,
      );
    }
  }
  return (
    <>
      <Outline points={points} closed={!direction} width={width} height={height} dashed />
      {tips}
    </>
  );
}

/** A picture or clip that only people with permission receive. */
export function EvidenceMedia({ item, alt, className }: { item: Evidence; alt: string; className?: string }) {
  const image = useRef<HTMLImageElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const file = useQuery({
    queryKey: ["evidence-file", item.id],
    queryFn: () => fetchFile(`/evidence/${item.id}/content`),
    staleTime: Infinity,
    retry: false,
  });
  const blob = file.data?.blob;
  useEffect(() => {
    const target = image.current ?? video.current;
    if (!blob || !target) return;
    const url = URL.createObjectURL(blob);
    target.src = url;
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  if (file.error) return <div role="alert" className="grid h-full place-items-center"><Empty title="This file could not be loaded">{file.error.message}</Empty></div>;
  if (!blob) return <Loading rows={3} />;
  if (item.kind === "clip") return <video ref={video} controls muted aria-label={alt} className={cn("size-full object-contain", className)} />;
  // A blob URL, which next/image cannot improve.
  // eslint-disable-next-line @next/next/no-img-element
  return <img ref={image} alt={alt} className={cn("size-full object-contain", className)} />;
}

/** The way of one object, for events without a picture. */
export function PathView({ path }: { path: [number, number, number][] }) {
  const points = path.map(([, x, y]): Point => [x, y]);
  const [end, start] = [points[points.length - 1]!, points[0]!];
  return (
    <figure>
      <svg role="img" aria-label="The way through the picture" viewBox="0 0 320 180" className="block w-full bg-ground">
        <polyline points={toPath(points, 320, 180)} fill="none" className="stroke-info" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        <circle cx={start[0] * 320} cy={start[1] * 180} r={4} className="fill-ground stroke-info" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        <circle cx={end[0] * 320} cy={end[1] * 180} r={4} className="fill-info" />
      </svg>
      <figcaption className="border-t border-line px-4 py-2 text-[13px] text-muted">The way through the picture, from the empty circle to the full one.</figcaption>
    </figure>
  );
}

/** The snapshot with what the rule saw: the zone or line, the object, and the way it came. */
export function Snapshot({ event, item, marks = true }: { event: SecurityEvent; item: Evidence; marks?: boolean }) {
  const { width, height } = item;
  const { shape = [], box, point, path = [], skeleton } = event.details;
  const [x1, y1, x2, y2] = box ?? [0, 0, 0, 0];
  const corners: Point[] = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
  return (
    <div className="absolute inset-0">
      <EvidenceMedia item={item} alt={`Snapshot: ${event.summary}`} />
      {marks && box && point && (
        <svg aria-hidden viewBox={`0 0 ${width} ${height}`} className="pointer-events-none absolute inset-0 size-full">
          {shape.length > 0 && <RuleShape points={shape} direction={event.type === "boundary_crossing" ? "both" : undefined} width={width} height={height} />}
          {skeleton &&
            BONES.map(([a, b]) => [skeleton[a]!, skeleton[b]!]).map(
              ([a, b], i) => a![2] >= VISIBLE_JOINT && b![2] >= VISIBLE_JOINT && <Outline key={i} points={[[a![0], a![1]], [b![0], b![1]]]} closed={false} width={width} height={height} />,
            )}
          {path.length > 1 && <Outline points={path.map(([, x, y]) => [x, y])} closed={false} width={width} height={height} />}
          <polygon points={toPath(corners, width, height)} fill="none" stroke="var(--color-high)" strokeWidth={2} vectorEffect="non-scaling-stroke" />
          <circle cx={point[0] * width} cy={point[1] * height} r={height / 90} fill="var(--color-high)" stroke="rgb(0 0 0 / 0.6)" vectorEffect="non-scaling-stroke" />
        </svg>
      )}
    </div>
  );
}
