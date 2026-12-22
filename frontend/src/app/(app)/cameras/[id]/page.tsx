"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { EditAndRemove, PowerButton } from "@/components/camera-actions";
import { CameraView } from "@/components/camera-view";
import { DetectorNotice, OverlayButtons, TrackHistory } from "@/components/detection";
import { Cell, Empty, Facts, PageHeader, Pagination, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { useVideoStream } from "@/hooks/use-video-stream";
import { api } from "@/lib/api";
import { describeError, describeSource, STATES } from "@/lib/camera";
import { formatDateTime } from "@/lib/format";
import { useCameraLive } from "@/store/live";
import type { Camera, HealthEntry, Page } from "@/types/api";

function History({ camera }: { camera: Camera }) {
  const { workspace } = useMe();
  const [page, setPage] = useState(1);
  const history = useQuery({
    queryKey: ["cameras", camera.id, "history", page],
    queryFn: () => api<Page<HealthEntry>>(`/cameras/${camera.id}/history`, { query: { page, page_size: 10 } }),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  });
  return (
    <Panel title="Connection history">
      <QueryView query={history}>
        {(data) =>
          data.items.length ? (
            <>
              <Table head={["Time", "Status", "Reason"]}>
                {data.items.map((entry) => (
                  <tr key={entry.observed_at}>
                    <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(entry.observed_at, workspace.timezone)}</Cell>
                    <Cell><Status tone={STATES[entry.status].tone}>{STATES[entry.status].label}</Status></Cell>
                    <Cell className="text-muted">{describeError(entry.error)}</Cell>
                  </tr>
                ))}
              </Table>
              <Pagination page={data.page} pageSize={data.page_size} total={data.total} onChange={setPage} />
            </>
          ) : (
            <Empty title="This camera has not been started yet" />
          )
        }
      </QueryView>
    </Panel>
  );
}

function CameraDetails({ camera }: { camera: Camera }) {
  const router = useRouter();
  const { can, workspace } = useMe();
  const live = useCameraLive(camera);
  const ids = useMemo(() => (camera.is_enabled ? [camera.id] : []), [camera.id, camera.is_enabled]);
  const { register, interrupted } = useVideoStream(ids, "full");
  const measured = (value: number | null, unit: string) => (value === null ? "None" : `${value.toFixed(1)} ${unit}`);
  return (
    <>
      <title>{`${camera.name} · IntelliGuard X`}</title>
      <PageHeader
        title={camera.name}
        description={[camera.location, camera.group?.name].filter(Boolean).join(", ") || undefined}
        actions={
          <div className="flex flex-wrap gap-2">
            {camera.detection.enabled && <OverlayButtons />}
            <PowerButton camera={camera} />
            <EditAndRemove camera={camera} onRemoved={() => router.replace("/cameras")} />
          </div>
        }
      />
      <DetectorNotice cameras={[camera]} />
      <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">
          <CameraView camera={camera} register={register} interrupted={interrupted} />
          <TrackHistory camera={camera} />
          <History camera={camera} />
        </div>
        <Panel title="Details">
          <div className="p-4">
            <Facts
              items={[
                ["Source", describeSource(camera)],
                ...(camera.source_type === "network" && can("cameras.manage")
                  ? ([["Login", camera.has_credentials ? "Saved, encrypted" : "None"]] as [string, string][])
                  : []),
                ["Picture size", live.width ? `${live.width}×${live.height}` : "None"],
                ["Received", measured(live.captured_fps, "fps")],
                ["Processed", `${measured(live.processed_fps, "fps")} (limit ${camera.target_fps})`],
                ["Processing time", measured(live.latency_ms, "ms per frame")],
                ["Detection", camera.detection.enabled ? camera.detection.classes.join(", ") : "Off"],
                ...(camera.detection.enabled
                  ? ([
                      ["Minimum confidence", `${Math.round(camera.detection.confidence * 100)}%`],
                      ["Analysed", `${measured(live.detection_fps, "fps")} (limit ${camera.detection.fps})`],
                      ["Detection delay", measured(live.detection_delay_ms, "ms")],
                    ] as [string, string][])
                  : []),
                ["Watched", <Link key="zones" href={`/zones?camera=${camera.id}`} className="text-info hover:underline">Zones and boundaries</Link>],
                ["Maximum width", `${camera.max_width} pixels`],
                ["Last connected", formatDateTime(camera.last_connected_at, workspace.timezone)],
              ]}
            />
          </div>
        </Panel>
      </div>
    </>
  );
}

export default function CameraPage() {
  const { id } = useParams<{ id: string }>();
  const camera = useQuery({ queryKey: ["cameras", id], queryFn: () => api<Camera>(`/cameras/${id}`) });
  return <QueryView query={camera}>{(data) => <CameraDetails camera={data} />}</QueryView>;
}
