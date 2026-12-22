"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Cell, Empty, Pagination, Panel, QueryView, Status, Table, type Tone } from "@/components/ui/display";
import { Select } from "@/components/ui/form";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { CLASSES, describeDetectorError } from "@/lib/camera";
import { formatDateTime, formatSeconds } from "@/lib/format";
import { useLive } from "@/store/live";
import { useOverlay } from "@/store/overlay";
import type { Camera, Page, Track } from "@/types/api";

/** Says so when pictures are shown without being analysed, which is easy to overlook. */
export function DetectorNotice({ cameras }: { cameras: Camera[] }) {
  const detector = useLive((s) => s.detector);
  if (!cameras.some((c) => c.is_enabled && c.detection.enabled)) return null;
  if (detector?.state === "failed")
    return (
      <p role="alert" className="mb-4 rounded-md border border-high/50 bg-high/10 px-3 py-2 text-[13px]">
        <strong className="font-semibold">Detection is not running.</strong> {describeDetectorError(detector.error)}
      </p>
    );
  if (detector?.state === "loading")
    return <p role="status" className="mb-4 text-[13px] text-muted">Loading the detection model…</p>;
  if (detector?.pose_error && cameras.some((c) => c.is_enabled && c.detection.pose))
    return (
      <p role="alert" className="mb-4 rounded-md border border-high/50 bg-high/10 px-3 py-2 text-[13px]">
        <strong className="font-semibold">Body joints are not estimated.</strong> {describeDetectorError(detector.pose_error)}
      </p>
    );
  return null;
}

export function OverlayButtons() {
  const { boxes, paths, zones, skeletons, toggle } = useOverlay();
  const style = "text-muted aria-pressed:border-ink aria-pressed:text-ink";
  return (
    <div role="group" aria-label="Show on video" className="flex gap-2">
      <Button aria-pressed={boxes} onClick={() => toggle("boxes")} className={style}>Boxes</Button>
      <Button aria-pressed={paths} disabled={!boxes} onClick={() => toggle("paths")} className={style}>Paths</Button>
      <Button aria-pressed={skeletons} disabled={!boxes} title="For cameras with body joints" onClick={() => toggle("skeletons")} className={style}>Skeletons</Button>
      <Button aria-pressed={zones} onClick={() => toggle("zones")} className={style}>Zones</Button>
    </div>
  );
}

const TRACK_STATES: Record<Track["status"], { label: string; tone: Tone }> = {
  active: { label: "In view", tone: "ok" },
  lost: { label: "Hidden", tone: "info" },
  ended: { label: "Left", tone: "off" },
};

/** The way an object moved through the picture. The dot marks where it was last. */
function PathMap({ path }: { path: Track["path"] }) {
  const last = path.at(-1);
  if (!last) return null;
  return (
    <svg viewBox="0 0 96 54" aria-hidden className="h-9 w-16 rounded-sm bg-ground text-ink">
      <polyline points={path.map(([, x, y]) => `${x * 96},${y * 54}`).join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
      <circle cx={last[1] * 96} cy={last[2] * 54} r="3" fill="currentColor" />
    </svg>
  );
}

export function TrackHistory({ camera }: { camera: Camera }) {
  const { workspace } = useMe();
  const [filters, setFilters] = useState({ class_name: "", page: 1 });
  const tracks = useQuery({
    queryKey: ["cameras", camera.id, "tracks", filters],
    queryFn: () => api<Page<Track>>(`/cameras/${camera.id}/tracks`, { query: { ...filters, page_size: 10 } }),
    placeholderData: keepPreviousData,
    refetchInterval: camera.is_enabled ? 3000 : false,
  });
  return (
    <Panel
      title="Tracking history"
      actions={
        <Select aria-label="Filter by type" value={filters.class_name} onChange={(e) => setFilters({ class_name: e.target.value, page: 1 })} className="h-8 w-36 text-[13px]">
          <option value="">All types</option>
          {CLASSES.map((name) => <option key={name} value={name}>{name}</option>)}
        </Select>
      }
    >
      <p className="border-b border-line px-4 py-2.5 text-[13px] text-muted">
        Numbers are temporary labels. The same person gets a new number after leaving the picture.
      </p>
      <QueryView query={tracks}>
        {(data) =>
          data.items.length ? (
            <>
              <Table head={["Object", "Status", "First seen", "Seen for", "Confidence", "Path"]}>
                {data.items.map((track) => (
                  <tr key={track.id}>
                    <Cell className="whitespace-nowrap font-medium">{track.class_name} {track.track_number}</Cell>
                    <Cell><Status tone={TRACK_STATES[track.status].tone}>{TRACK_STATES[track.status].label}</Status></Cell>
                    <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(track.first_seen_at, workspace.timezone)}</Cell>
                    <Cell className="whitespace-nowrap tabular-nums">{formatSeconds(track.first_seen_at, track.last_seen_at)}</Cell>
                    <Cell className="tabular-nums">{Math.round(track.mean_confidence * 100)}%</Cell>
                    <Cell><PathMap path={track.path} /></Cell>
                  </tr>
                ))}
              </Table>
              <Pagination page={data.page} pageSize={data.page_size} total={data.total} onChange={(page) => setFilters((f) => ({ ...f, page }))} />
            </>
          ) : (
            <Empty title={filters.class_name ? "Nothing of this type was seen" : "Nothing was tracked yet"}>
              {camera.detection.enabled ? undefined : "Detection is off for this camera."}
            </Empty>
          )
        }
      </QueryView>
    </Panel>
  );
}
