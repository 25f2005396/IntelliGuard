"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { TimeChart } from "@/components/charts";
import { HostMeters } from "@/components/host-meters";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Cell, Empty, Facts, PageHeader, Pagination, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useHistory } from "@/hooks/use-analytics";
import { useMe } from "@/hooks/use-me";
import { useSystemStatus } from "@/hooks/use-system-status";
import { api } from "@/lib/api";
import { describeDetectorError } from "@/lib/camera";
import { formatBytes, formatDateTime, formatDuration } from "@/lib/format";
import { useLive } from "@/store/live";
import type { DetectorStatus, HistoryPoint, Page, SystemError, SystemStatus } from "@/types/api";

const TASKS: Record<string, string> = {
  health: "Camera history", tracks: "Tracks and movement", security: "Events and incidents", anomalies: "Unusual movement", people: "Comparing people", research: "Experiments", mail: "Emails", monitor: "System history",
};
const CONNECTION = { live: "Connected", waiting: "Connecting", interrupted: "Interrupted, trying again" };
const milliseconds = (value: number | null) => (value === null ? "None" : `${value} ms`);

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

function Problems({ problems }: Pick<SystemStatus, "problems">) {
  if (!problems.length) return <Panel><p className="px-4 py-3"><Status tone="ok">Nothing needs attention</Status></p></Panel>;
  return (
    <Panel title="Needs attention">
      <ul className="divide-y divide-line">
        {problems.map((p) => <li key={p.text} className="px-4 py-2.5"><Status tone={p.severity === "critical" ? "critical" : "medium"}>{p.severity === "critical" ? "Critical" : "Warning"}</Status> <span className="ml-2">{p.text}</span></li>)}
      </ul>
    </Panel>
  );
}

function History() {
  const { workspace } = useMe();
  const [hours, setHours] = useState("6");
  const query = useHistory(Number(hours));
  const label = (iso: string) => { const text = formatDateTime(iso, workspace.timezone).slice(0, -3); return Number(hours) > 24 ? text : text.slice(-5); };
  const percent = (v: number) => `${Math.round(v)}%`;
  const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Number(v.toFixed(v < 10 ? 1 : 0))} ms`);
  const whole = (v: number) => String(Number(v.toFixed(1)));
  return (
    <Panel title="History" actions={<Filter label="Length of the history" value={hours} options={[["1", "Last hour"], ["6", "Last 6 hours"], ["24", "Last 24 hours"], ["168", "Last 7 days"], ["720", "Last 30 days"]]} onChange={setHours} className="w-40" />}>
      <QueryView query={query}>
        {(points) => {
          const chart = (title: string, unit: string, format: (v: number) => string, series: [string, keyof Omit<HistoryPoint, "at">][], top?: number) => (
            <div key={title} className="bg-panel">
              <h3 className="px-4 pt-3 font-medium">{title}</h3>
              <TimeChart title={title} unit={unit} format={format} top={top} timeLabel={label} times={points.map((p) => p.at)} series={series.map(([name, key]) => ({ name, values: points.map((p) => p[key]) }))} />
            </div>
          );
          return (
            <div className="grid gap-px bg-line lg:grid-cols-2">
              {chart("Processors", "Use", percent, [["CPU", "cpu_percent"], ["GPU", "gpu_percent"]], 100)}
              {chart("Memory", "Use", percent, [["Memory", "memory_percent"], ["GPU memory", "gpu_memory_percent"]], 100)}
              {chart("Cameras", "Number", whole, [["Switched on", "cameras_enabled"], ["Online", "cameras_online"]])}
              {chart("Pictures", "Per second", whole, [["Analysed", "analysed_fps"], ["Skipped", "skipped_fps"]])}
              {chart("Time for a batch", "Detector", ms, [["Time", "inference_ms"]])}
              {chart("From the picture to the alert", "95% are faster", ms, [["Time", "alert_p95_ms"]])}
              {chart("Answers of the server", "95% are faster", ms, [["Time", "request_p95_ms"]])}
              {chart("Errors", "Written to the log", whole, [["Errors", "errors"]])}
            </div>
          );
        }}
      </QueryView>
    </Panel>
  );
}

function Errors() {
  const { can, workspace } = useMe();
  const [page, setPage] = useState(1);
  const [asking, setAsking] = useState(false);
  const errors = useQuery({ queryKey: ["system-errors", page], queryFn: () => api<Page<SystemError>>("/system/errors", { query: { page, page_size: 10 } }), refetchInterval: 30_000 });
  const clear = useAction({ run: () => api("/system/errors", { method: "DELETE" }), refresh: ["system-errors", "audit"], success: "List cleared", onSuccess: () => { setAsking(false); setPage(1); } });
  return (
    <Panel title="Errors" actions={!!errors.data?.total && can("settings.manage") && <Button onClick={() => setAsking(true)}>Clear list</Button>}>
      <QueryView query={errors}>
        {({ items, total, page_size }) => items.length ? (
          <>
            <Table head={["Last", "Message", "Kind", "Place in the code", "Times"]}>
              {items.map((e) => (
                <tr key={e.id}>
                  <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(e.last_seen_at, workspace.timezone)}</Cell>
                  <Cell className="break-words">{e.message}</Cell><Cell>{e.exception ?? "None"}</Cell><Cell><code className="text-[13px]">{e.location}</code></Cell><Cell className="tabular-nums">{e.count}</Cell>
                </tr>
              ))}
            </Table>
            <Pagination page={page} pageSize={page_size} total={total} onChange={setPage} />
          </>
        ) : <Empty title="No errors">Errors of the API appear here, grouped by where they happen. Details are in the log of the server.</Empty>}
      </QueryView>
      <ConfirmDialog open={asking} title="Clear the list of errors?" description="The log of the server stays as it is." confirm="Clear list" busy={clear.isPending} onConfirm={() => clear.mutate()} onClose={() => setAsking(false)} />
    </Panel>
  );
}

function Now({ status: s }: { status: SystemStatus }) {
  const { workspace } = useMe();
  const connection = useLive((l) => l.state);
  return (
    <>
      <Problems problems={s.problems} />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Panel title="Resources"><HostMeters status={s} /></Panel>
        <Panel title="Detector"><div className="p-4"><DetectorFacts detector={s.vision.detector} /></div></Panel>
        <Panel title="Background tasks">
          <Table head={["Task", "State", "Waiting"]}>
            <tr><Cell className="font-medium">Vision process</Cell><Cell><Status tone={{ idle: "off", running: "ok", restarting: "critical" }[s.vision.state] as "ok"}>{{ idle: "Idle, no cameras running", running: "Running", restarting: "Restarting" }[s.vision.state]}</Status></Cell><Cell>{s.vision.restarts} restarts</Cell></tr>
            {s.workers.map((w) => <tr key={w.name}><Cell className="font-medium">{TASKS[w.name] ?? w.name}</Cell><Cell><Status tone={w.alive ? "ok" : "critical"}>{w.alive ? "Running" : "Stopped"}</Status></Cell><Cell className="tabular-nums">{w.queued === null ? "No queue" : w.capacity ? `${w.queued} of at most ${w.capacity}` : w.queued}</Cell></tr>)}
          </Table>
        </Panel>
        <Panel title="Speed">
          <div className="p-4">
            <Facts
              items={[
                ["Picture to alert, half below", milliseconds(s.alerts.p50_ms)],
                ["Picture to alert, 95% below", milliseconds(s.alerts.p95_ms)],
                ["Alerts in the last 5 minutes", s.alerts.count],
                ["Answers, half below", milliseconds(s.requests.p50_ms)],
                ["Answers, 95% below", milliseconds(s.requests.p95_ms)],
                ["Requests in the last 5 minutes", s.requests.count],
                ["Failed requests since the start", s.failed_requests],
                ["Database response", `${s.database_latency_ms.toFixed(2)} ms`],
              ]}
            />
          </div>
        </Panel>
        <Panel title="Service" className="lg:col-span-2">
          <div className="grid gap-x-10 gap-y-2 p-4 lg:grid-cols-2">
            <Facts
              items={[
                ["Version", `${s.version} (${s.environment})`],
                ["Running for", formatDuration(s.started_at, s.checked_at)],
                ["Last checked", formatDateTime(s.checked_at, workspace.timezone)],
                ["Database", s.database_engine === "sqlite" ? "SQLite" : "PostgreSQL"],
                ["Memory used by the API", formatBytes(s.process_memory_bytes)],
                ["Memory used by vision", s.vision.memory_bytes === null ? "None" : formatBytes(s.vision.memory_bytes)],
                ["Evidence", formatBytes(s.evidence_bytes)],
              ]}
            />
            <Facts
              items={[
                ["Your live connection", CONNECTION[connection]],
                ["Live connections", s.vision.live_connections],
                ["Live video viewers", s.vision.video_viewers],
                ["Cameras online", `${s.cameras_online} of ${s.cameras_enabled} switched on`],
                ["Graphics", s.gpus.map((g) => g.name).join(", ") || "No NVIDIA GPU detected"],
                ["Active accounts", s.active_users],
                ["Open sessions", s.active_sessions],
              ]}
            />
          </div>
        </Panel>
      </div>
    </>
  );
}

export default function SystemPage() {
  const { can } = useMe();
  const status = useSystemStatus(can("system.read"));
  return (
    <>
      <title>Observability · IntelliGuard X</title>
      <PageHeader
        title="Observability"
        description="Measured on this server every 5 seconds, and kept once a minute."
        actions={status.isError && status.data && <Status tone="critical">Not responding, showing the last reading</Status>}
      />
      <div className="space-y-4">
        <QueryView query={status}>{(s) => <Now status={s} />}</QueryView>
        <History />
        <Errors />
      </div>
    </>
  );
}
