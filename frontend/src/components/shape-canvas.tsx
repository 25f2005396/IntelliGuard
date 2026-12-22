"use client";
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { RuleShape } from "@/components/security";
import { useVideoStream } from "@/hooks/use-video-stream";
import { addCorner, movePoint } from "@/lib/shapes";
import { useCameraLive } from "@/store/live";
import type { Boundary, Camera, Point, Zone } from "@/types/api";

export type Draft = { kind: "zone" | "boundary"; points: Point[]; direction: Boundary["direction"] };

const STEPS: Record<string, Point> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/** The live picture with the saved shapes, or with the one that is being drawn. */
export function ShapeCanvas({ camera, zones, boundaries, draft, onChange }: {
  camera: Camera;
  zones: Zone[];
  boundaries: Boundary[];
  draft: Draft | null;
  onChange: (points: Point[]) => void;
}) {
  const live = useCameraLive(camera);
  const canvas = useRef<HTMLCanvasElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ width: live.width ?? 960, height: live.height ?? 540 });
  const [hasPicture, setHasPicture] = useState(false);
  const [dragged, setDragged] = useState<number | null>(null);
  const { register } = useVideoStream(camera.is_enabled ? [camera.id] : [], "full");

  useEffect(
    () =>
      register(camera.id, (image, { width, height }) => {
        const target = canvas.current;
        if (!target) return;
        if (target.width !== width || target.height !== height) {
          target.width = width;
          target.height = height;
          setSize({ width, height });
        }
        target.getContext("2d")?.drawImage(image, 0, 0);
        setHasPicture(true);
      }),
    [camera.id, register],
  );

  const locate = (e: PointerEvent): Point => {
    const area = svg.current!.getBoundingClientRect();
    return [(e.clientX - area.left) / area.width, (e.clientY - area.top) / area.height];
  };
  const add = (e: PointerEvent) => {
    if (!draft || e.button !== 0 || e.target instanceof SVGCircleElement) return;
    if (draft.kind === "zone") onChange(addCorner(draft.points, locate(e), size.width / size.height));
    else if (draft.points.length < 2) onChange([...draft.points, locate(e)]);
  };
  const nudge = (e: KeyboardEvent, index: number) => {
    const step = STEPS[e.key];
    const [x, y] = draft!.points[index]!;
    if (step) {
      e.preventDefault();
      const by = e.shiftKey ? 0.05 : 0.005;
      onChange(movePoint(draft!.points, index, [x + step[0] * by, y + step[1] * by]));
    } else if ((e.key === "Delete" || e.key === "Backspace") && draft!.kind === "zone" && draft!.points.length > 3) {
      e.preventDefault();
      onChange(draft!.points.toSpliced(index, 1));
    }
  };

  const { width, height } = size;
  return (
    <div className="relative overflow-hidden rounded-md border border-line bg-black" style={{ aspectRatio: `${width} / ${height}` }}>
      <canvas ref={canvas} role="img" aria-label={`Live video from ${camera.name}`} className="absolute inset-0 size-full" />
      {!hasPicture && (
        <p className="absolute inset-x-0 top-4 px-4 text-center text-[13px]">
          {camera.is_enabled ? "Waiting for the first picture…" : "This camera is off. Start it to draw on its picture."}
        </p>
      )}
      <svg
        ref={svg}
        data-testid="shapes"
        viewBox={`0 0 ${width} ${height}`}
        onPointerDown={add}
        onPointerMove={(e) => dragged !== null && draft && onChange(movePoint(draft.points, dragged, locate(e)))}
        onPointerUp={() => setDragged(null)}
        className={draft ? "absolute inset-0 size-full cursor-crosshair touch-none" : "absolute inset-0 size-full"}
      >
        {draft ? (
          <>
            <RuleShape points={draft.points} direction={draft.kind === "boundary" ? draft.direction : undefined} width={width} height={height} />
            {draft.points.map(([x, y], i) => (
              <circle
                key={i}
                cx={x * width}
                cy={y * height}
                r={height / 55}
                tabIndex={0}
                role="button"
                aria-label={`${draft.kind === "zone" ? "Corner" : "End"} ${i + 1}, ${Math.round(x * 100)}% across, ${Math.round(y * 100)}% down`}
                onKeyDown={(e) => nudge(e, i)}
                onPointerDown={(e) => {
                  if (e.button !== 0) return;
                  // The picture keeps receiving the movement, even outside its edges.
                  svg.current!.setPointerCapture(e.pointerId);
                  setDragged(i);
                }}
                className="cursor-move fill-ink stroke-black/70 stroke-2 outline-none focus-visible:fill-info"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </>
        ) : (
          <SavedShapes zones={zones} boundaries={boundaries} width={width} height={height} />
        )}
      </svg>
    </div>
  );
}

/** Zones and lines with their names, as they apply now. */
export function SavedShapes({ zones, boundaries, width, height }: { zones: Zone[]; boundaries: Boundary[]; width: number; height: number }) {
  const label = (name: string, [x, y]: Point) => (
    <text x={x * width + height / 60} y={y * height + height / 22} fontSize={height / 30} fontWeight={500} fill="#e6ebf3" stroke="rgb(0 0 0 / 0.7)" strokeWidth={height / 200} paintOrder="stroke">
      {name}
    </text>
  );
  /** The corner at the top left, so names of neighbouring zones stay apart. */
  const topLeft = (points: Point[]) => points.reduce((a, b) => (b[0] + b[1] < a[0] + a[1] ? b : a));
  return (
    <>
      {zones.filter((z) => z.is_enabled).map((zone) => (
        <g key={zone.id}>
          <RuleShape points={zone.polygon} width={width} height={height} />
          {label(zone.name, topLeft(zone.polygon))}
        </g>
      ))}
      {boundaries.filter((b) => b.is_enabled).map((boundary) => (
        <g key={boundary.id}>
          <RuleShape points={boundary.line} direction={boundary.direction} width={width} height={height} />
          {label(boundary.name, boundary.line[0])}
        </g>
      ))}
    </>
  );
}
