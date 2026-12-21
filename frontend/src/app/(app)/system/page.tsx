"use client";
import { HostMeters } from "@/components/host-meters";
import { Facts, PageHeader, Panel, QueryView, Status } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { useSystemStatus } from "@/hooks/use-system-status";
import { formatBytes, formatDateTime, formatDuration } from "@/lib/format";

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
