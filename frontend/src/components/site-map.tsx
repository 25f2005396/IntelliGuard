"use client";
import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { ProtectedImage } from "@/components/protected-image";
import { TONE_TEXT } from "@/components/ui/display";
import { STATES } from "@/lib/camera";
import { cn } from "@/lib/cn";
import { AREA_KINDS, coverage, EMPTY_PLAN } from "@/lib/plan";
import { SEVERITIES } from "@/lib/security";
import { addCorner, movePoint, toPath } from "@/lib/shapes";
import { useCameraLive } from "@/store/live";
import type { Camera, CameraLink, FloorArea, FloorPlan, MapState, Placement, Point, Severity } from "@/types/api";

export type Layout = { placements: Placement[]; areas: FloorArea[] };
/** The camera or the number of the area that is chosen. */
export type Chosen = { camera: string } | { area: number } | null;

const STEPS: Record<string, Point> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
const ORDER = Object.keys(SEVERITIES) as Severity[];
const worst = (incidents: MapState["incidents"]) => incidents.map((i) => i.priority).sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b))[0];

function CameraMarker({ camera, place, width, height, chosen, incidents, onChoose, onKey, onGrab }: {
  camera: Camera;
  place: Placement;
  width: number;
  height: number;
  chosen: boolean;
  incidents: MapState["incidents"];
  onChoose: () => void;
  onKey?: (e: KeyboardEvent) => void;
  onGrab?: (e: PointerEvent) => void;
}) {
  const live = useCameraLive(camera);
  const { label, tone } = STATES[live.status];
  const priority = worst(incidents);
  const r = width / 75;
  const [x, y] = [place.x * width, place.y * height];
  const open = incidents.length ? `, ${incidents.length} open ${incidents.length === 1 ? "incident" : "incidents"}` : "";
  return (
    <g
      role="button"
      tabIndex={0}
      aria-label={`${camera.name}, ${label}${open}`}
      aria-pressed={chosen}
      onClick={onChoose}
      onPointerDown={onGrab}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onChoose();
        } else onKey?.(e);
      }}
      className={cn("group outline-none", onGrab ? "cursor-move" : "cursor-pointer")}
    >
      {priority && <circle cx={x} cy={y} r={r * 1.75} fill="none" className={TONE_TEXT[SEVERITIES[priority].tone]} stroke="currentColor" strokeWidth={r / 3} />}
      <circle cx={x} cy={y} r={r * 1.35} className={cn("fill-ground stroke-black/60 group-focus-visible:stroke-info", chosen && "stroke-info")} strokeWidth={r / 4} />
      <circle cx={x} cy={y} r={r * 0.75} className={TONE_TEXT[tone]} fill="currentColor" />
      <text x={x} y={y + r * 3.3} textAnchor="middle" fontSize={r * 1.35} fontWeight={600} fill="#e6ebf3" stroke="#0b1018" strokeWidth={r / 3} paintOrder="stroke">{camera.name}{live.status !== "online" && ` (${label.toLowerCase()})`}</text>
    </g>
  );
}

/** The plan with cameras, their approximate view, areas and open incidents. With `onChange` everything can be moved. */
export function SiteMap({ plan, layout, cameras, links, state, chosen, onChoose, onChange }: {
  plan: FloorPlan;
  layout: Layout;
  cameras: Camera[];
  links: CameraLink[];
  state?: MapState;
  chosen: Chosen;
  onChoose: (chosen: Chosen) => void;
  onChange?: (layout: Layout) => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const [grabbed, setGrabbed] = useState<{ camera: string } | { corner: number } | null>(null);
  const { width, height } = plan.width && plan.height ? { width: plan.width, height: plan.height } : EMPTY_PLAN;
  const area = chosen && "area" in chosen ? chosen.area : null;
  const locate = (e: PointerEvent): Point => {
    const box = svg.current!.getBoundingClientRect();
    return [(e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height];
  };
  const clamp = (v: number) => Math.min(1, Math.max(0, Math.round(v * 10_000) / 10_000));
  const moveCamera = (id: string, [x, y]: Point) =>
    onChange?.({ ...layout, placements: layout.placements.map((p) => (p.camera_id === id ? { ...p, x: clamp(x), y: clamp(y) } : p)) });
  const reshape = (index: number, polygon: Point[]) => onChange?.({ ...layout, areas: layout.areas.map((a, i) => (i === index ? { ...a, polygon } : a)) });
  const grab = (e: PointerEvent, what: { camera: string } | { corner: number }) => {
    if (e.button !== 0) return;
    svg.current!.setPointerCapture(e.pointerId);
    setGrabbed(what);
  };
  const drag = (e: PointerEvent) => {
    if (!grabbed) return;
    if ("camera" in grabbed) moveCamera(grabbed.camera, locate(e));
    else if (area !== null) reshape(area, movePoint(layout.areas[area]!.polygon, grabbed.corner, locate(e)));
  };
  const by = (e: KeyboardEvent): Point | null => {
    const step = STEPS[e.key];
    if (!step) return null;
    e.preventDefault();
    const size = e.shiftKey ? 0.05 : 0.005;
    return [step[0] * size, step[1] * size];
  };
  const positions = new Map(layout.placements.map((p) => [p.camera_id, p]));
  const atArea = (id: string) => state?.incidents.filter((i) => i.area_id === id) ?? [];

  return (
    <div className="relative overflow-hidden rounded-md border border-line bg-panel" style={{ aspectRatio: `${width} / ${height}` }}>
      {plan.has_picture && <ProtectedImage path={`/floor-plans/${plan.id}/picture?v=${plan.width}-${Date.parse(plan.updated_at)}`} alt={`Floor plan ${plan.name}`} className="absolute inset-0 size-full opacity-60" />}
      <svg
        ref={svg}
        data-testid="map"
        viewBox={`0 0 ${width} ${height}`}
        onPointerMove={drag}
        onPointerUp={() => setGrabbed(null)}
        onPointerDown={(e) => {
          if (e.target !== svg.current) return;
          if (onChange && area !== null && e.button === 0) reshape(area, addCorner(layout.areas[area]!.polygon, locate(e), width / height));
          else onChoose(null);
        }}
        className={cn("absolute inset-0 size-full", onChange && "touch-none", onChange && area !== null && "cursor-crosshair")}
      >
        {layout.areas.map((a, i) => {
          const saved = plan.areas.find((p) => p.zone_id && p.zone_id === a.zone_id) ?? plan.areas.find((p) => p.name === a.name);
          const priority = saved && worst(atArea(saved.id));
          const top = a.polygon.reduce((p, q) => (q[1] < p[1] ? q : p));
          return (
            <g key={i} className={cn(priority ? TONE_TEXT[SEVERITIES[priority].tone] : "text-ink", !onChange && "pointer-events-none")} onClick={() => onChange && onChoose({ area: i })}>
              <polygon points={toPath(a.polygon, width, height)} fill="currentColor" fillOpacity={a.kind === "restricted" ? 0.22 : 0.08} stroke="#0b1018" strokeOpacity={0.6} strokeWidth={5} vectorEffect="non-scaling-stroke" className={onChange && "cursor-pointer"} />
              <polygon points={toPath(a.polygon, width, height)} fill="none" stroke="currentColor" strokeWidth={priority || area === i ? 3 : 2} strokeDasharray={a.kind === "restricted" ? undefined : "7 5"} vectorEffect="non-scaling-stroke" className="pointer-events-none" />
              <text x={top[0] * width + width / 120} y={top[1] * height + width / 45} fontSize={width / 60} fontWeight={600} fill="#e6ebf3" stroke="#0b1018" strokeWidth={width / 250} paintOrder="stroke" className="pointer-events-none">
                {a.name}{a.kind !== "other" && `, ${AREA_KINDS[a.kind].toLowerCase()}`}
              </text>
            </g>
          );
        })}
        <g className="pointer-events-none">
          {links.map((link) => {
            const [from, to] = [positions.get(link.from_camera_id), positions.get(link.to_camera_id)];
            return from && to && <line key={link.id} x1={from.x * width} y1={from.y * height} x2={to.x * width} y2={to.y * height} className="stroke-line-strong" strokeWidth={2} strokeDasharray="2 5" vectorEffect="non-scaling-stroke" />;
          })}
          {layout.placements.map((p) => <path key={p.camera_id} d={coverage(p, width, height)} className="fill-info/15 stroke-info/60" strokeWidth={1} vectorEffect="non-scaling-stroke" />)}
        </g>
        {onChange && area !== null && layout.areas[area]?.polygon.map(([x, y], i) => (
          <circle
            key={i}
            cx={x * width}
            cy={y * height}
            r={width / 90}
            role="button"
            tabIndex={0}
            aria-label={`Corner ${i + 1}, ${Math.round(x * 100)}% across, ${Math.round(y * 100)}% down`}
            onPointerDown={(e) => grab(e, { corner: i })}
            onKeyDown={(e) => {
              const move = by(e);
              const { polygon } = layout.areas[area]!;
              if (move) reshape(area, movePoint(polygon, i, [x + move[0], y + move[1]]));
              else if ((e.key === "Delete" || e.key === "Backspace") && polygon.length > 3) reshape(area, polygon.toSpliced(i, 1));
            }}
            className="cursor-move fill-ink stroke-black/70 stroke-2 outline-none focus-visible:fill-info"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        {layout.placements.map((place) => {
          const camera = cameras.find((c) => c.id === place.camera_id);
          return camera && (
            <CameraMarker
              key={camera.id}
              camera={camera}
              place={place}
              width={width}
              height={height}
              chosen={!!chosen && "camera" in chosen && chosen.camera === camera.id}
              incidents={state?.incidents.filter((i) => i.camera_id === camera.id) ?? []}
              onChoose={() => onChoose({ camera: camera.id })}
              onGrab={onChange && ((e) => { grab(e, { camera: camera.id }); onChoose({ camera: camera.id }); })}
              onKey={onChange && ((e) => {
                const move = by(e);
                if (move) moveCamera(camera.id, [place.x + move[0], place.y + move[1]]);
              })}
            />
          );
        })}
      </svg>
    </div>
  );
}
