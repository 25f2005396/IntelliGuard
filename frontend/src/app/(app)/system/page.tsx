"use client";
import { HostMeters } from "@/components/host-meters";
import { Facts, PageHeader, Panel, QueryView, Status } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { useSystemStatus } from "@/hooks/use-system-status";
import { describeDetectorError } from "@/lib/camera";
import { formatBytes, formatDateTime, formatDuration } from "@/lib/format";
import type { DetectorStatus } from "@/types/api";

function DetectorFacts({ detector: d }: { detector: DetectorStatus }) {
  const measured = (value: number | null, unit: string) => (value === null ? "None" : `${value} ${unit}`);
  const state = {
    idle: "Idle, no camera uses it",
    loading: "Loading the model",
    ready: "Running",
    failed: `Failed. ${describeDetectorError(d.error)}`,
  }[d.state];
  return (
    <Facts
      items={[
        ["State", state],
        ["Model", d.model ?? "None"],
        ["Runs on", d.device ?? "None"],
        ["Analysed", measured(d.frames_per_second, "frames per second")],
        ["Skipped to stay current", measured(d.skipped_per_second, "frames per second")],
        ["Time per batch", measured(d.inference_ms, "ms")],
        ["Frames per batch", d.batch_size ?? "None"],
        ["Time in use", measured(d.busy_percent, "%")],
      ]}
    />
  );
}

export default function SystemPage() {
  const { can, workspace } = useMe();
  const status = useSystemStatus(can("system.read"));
  return (
    <>
      <title>Observability · IntelliGuard X</title>
      <PageHeader
        title="Observability"
        description="Measured on this server every 5 seconds."
        actions={status.isError && status.data && <Status tone="critical">Not responding, showing the last reading</Status>}
      />
      <QueryView query={status}>
        {(s) => (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Panel title="Resources">
              <HostMeters status={s} />
            </Panel>
            <Panel title="Detector">
              <div className="p-4">
                <DetectorFacts detector={s.vision.detector} />
              </div>
            </Panel>
            <Panel title="Service">
              <div className="p-4">
                <Facts
                  items={[
                    ["Version", `${s.version} (${s.environment})`],
                    ["Running for", formatDuration(s.started_at, s.checked_at)],
                    ["Last checked", formatDateTime(s.checked_at, workspace.timezone)],
                    ["Database", s.database_engine === "sqlite" ? "SQLite" : "PostgreSQL"],
                    ["Database response", `${s.database_latency_ms.toFixed(2)} ms`],
                    ["Memory used by the API", formatBytes(s.process_memory_bytes)],
                    ["Graphics", s.gpus.map((g) => g.name).join(", ") || "No NVIDIA GPU detected"],
                    ["Vision process", { idle: "Idle, no cameras running", running: "Running", restarting: "Restarting" }[s.vision.state]],
                    ["Vision process restarts", s.vision.restarts],
                    ["Memory used by vision", s.vision.memory_bytes === null ? "None" : formatBytes(s.vision.memory_bytes)],
                    ["Cameras running", s.vision.active_cameras],
                    ["Live video viewers", s.vision.video_viewers],
                    ["Live connections", s.vision.live_connections],
                    ["Active accounts", s.active_users],
                    ["Open sessions", s.active_sessions],
                  ]}
                />
              </div>
            </Panel>
          </div>
        )}
      </QueryView>
    </>
  );
}
