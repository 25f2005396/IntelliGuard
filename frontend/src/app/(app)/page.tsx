"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { AuditTable } from "@/components/audit-table";
import { CameraState } from "@/components/camera-view";
import { ColumnChart } from "@/components/charts";
import { HeatView } from "@/components/heat-view";
import { HostMeters } from "@/components/host-meters";
import { IncidentTable } from "@/components/incident-table";
import { Figures, percent, SeverityBars, type Figure } from "@/components/numbers";
import { SeverityLabel } from "@/components/security";
import { Cell, Empty, Facts, PageHeader, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useDayHeatmap, useOverview } from "@/hooks/use-analytics";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { useSystemStatus } from "@/hooks/use-system-status";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { EVENT_TYPES } from "@/lib/security";
import { useLive } from "@/store/live";
import type { AuditEntry, Camera, Incident, Overview, Page, SecurityEvent, SystemStatus } from "@/types/api";

const more = "text-[13px] text-info hover:underline";
const HOUR = 3_600_000;

function KeyFigures({ data }: { data: Overview }) {
  const live = useLive((s) => s.people);
  const connected = useLive((s) => s.state === "live");
  const people = Object.values({ ...data.people, ...live }).reduce<number>((sum, n) => sum + (n ?? 0), 0);
  const { cameras: c, incidents, events } = data;
  const items: Figure[] = [
    { label: "Cameras online", value: `${c.online} of ${c.total}`, note: `${c.total - c.enabled} switched off` },
    { label: "Cameras offline", value: c.not_connected, note: "Switched on, but no picture", tone: c.not_connected ? "high" : undefined },
    { label: "People in view", value: people, note: connected ? "Live" : "Not live at the moment" },
    { label: "Availability", value: percent(data.availability), note: "Last 24 hours" },
  ];
  if (incidents && events)
    items.splice(2, 0,
      { label: "Active incidents", value: incidents.open, note: "Not closed yet" },
      { label: "Critical incidents", value: incidents.critical, note: "Of the active ones", tone: incidents.critical ? "critical" : undefined },
      { label: "Events today", value: events.today, note: `${events.yesterday} by this time yesterday` },
    );
  return <Figures items={items} className={items.length > 4 ? "grid-cols-2 lg:grid-cols-4 2xl:grid-cols-7 [&>:last-child]:col-span-2 2xl:[&>:last-child]:col-span-1" : "grid-cols-2 lg:grid-cols-4"} />;
}

function OpenIncidents() {
  const incidents = useQuery({
    queryKey: ["incidents", "open"],
    queryFn: () => api<Page<Incident>>("/incidents", { query: { status: "open", page_size: 5 } }),
  });
  return (
    <Panel title="Active incidents" actions={<Link href="/incidents" className={more}>{incidents.data && incidents.data.total > 5 ? `See all ${incidents.data.total}` : "All incidents"}</Link>}>
      <QueryView query={incidents} rows={2}>
        {({ items }) => (items.length ? <IncidentTable incidents={items} compact /> : <Empty title="No active incidents" />)}
      </QueryView>
    </Panel>
  );
}

function RecentEvents() {
  const { workspace } = useMe();
  const events = useQuery({ queryKey: ["events", "recent"], queryFn: () => api<Page<SecurityEvent>>("/events", { query: { page_size: 6 } }) });
  return (
    <Panel title="Recent events" actions={<Link href="/events" className={more}>All events</Link>}>
      <QueryView query={events}>
        {({ items }) => items.length ? (
          <Table head={["Time", "Event", "Camera", "Severity"]}>
            {items.map((e) => (
              <tr key={e.id}>
                <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(e.occurred_at, workspace.timezone)}</Cell>
                <Cell>{e.incident_id ? <Link href={`/incidents/${e.incident_id}`} className="hover:underline">{EVENT_TYPES[e.type]}: {e.rule_name}</Link> : `${EVENT_TYPES[e.type]}: ${e.rule_name}`}</Cell>
                <Cell>{e.camera_name}</Cell>
                <Cell><SeverityLabel value={e.severity} /></Cell>
              </tr>
            ))}
          </Table>
        ) : <Empty title="No events yet">Events appear when something happens in a zone, at a boundary or by an activity rule.</Empty>}
      </QueryView>
    </Panel>
  );
}

function Hours({ events }: { events: NonNullable<Overview["events"]> }) {
  const { workspace } = useMe();
  const labels = events.hours.map((_, i) => formatDateTime(new Date(Date.parse(events.hours_from) + i * HOUR).toISOString(), workspace.timezone).slice(-8, -3));
  return (
    <Panel title="Events by hour">
      {events.hours.some(Boolean)
        ? <ColumnChart whole title="Events by hour" unit="Events in the last 24 hours" labels={labels} labelEvery={4} head="Hour" series={[{ name: "Events", values: events.hours }]} />
        : <Empty title="No events in the last 24 hours" />}
    </Panel>
  );
}

function Movement({ cameras }: { cameras: Camera[] }) {
  const [id, setId] = useState(cameras.find((c) => c.is_enabled)?.id ?? cameras[0]!.id);
  const camera = cameras.find((c) => c.id === id) ?? cameras[0]!;
  const heatmap = useDayHeatmap(camera.id);
  return (
    <Panel title="Movement" actions={<div className="flex items-center gap-3"><Filter label="Camera for movement" value={camera.id} options={cameras.map((c) => [c.id, c.name])} onChange={setId} className="w-36" /><Link href="/movement" className={more}>Details</Link></div>}>
      <QueryView query={heatmap}>
        {(data) => {
          const { current } = data;
          return current.tracks && !current.too_few ? <HeatView camera={camera} data={data} view="dwell" />
            : <Empty title={current.too_few ? "Too few people for a heatmap" : current.observed_seconds ? "Nobody was seen" : "No movement yet"}>{current.observed_seconds ? "In the last 24 hours at this camera." : "No movement was stored for this camera in the last 24 hours."}</Empty>;
        }}
      </QueryView>
    </Panel>
  );
}

function Cameras({ items, total }: Page<Camera>) {
  return (
    <Panel title="Cameras" actions={<Link href="/live" className={more}>Open live view</Link>}>
      <ul className="divide-y divide-line">
        {items.slice(0, 8).map((camera) => (
          <li key={camera.id} className="flex items-center justify-between gap-4 px-4 py-2">
            <Link href={`/cameras/${camera.id}`} className="truncate hover:underline">{camera.name}</Link>
            <CameraState camera={camera} />
          </li>
        ))}
      </ul>
      {total > 8 && <p className="border-t border-line px-4 py-2 text-[13px]"><Link href="/cameras" className="text-info hover:underline">See all {total} cameras</Link></p>}
    </Panel>
  );
}

function Performance({ status: s }: { status: SystemStatus }) {
  const d = s.vision.detector;
  return (
    <>
      {s.problems.length > 0 && (
        <ul className="space-y-2 border-b border-line p-4">
          {s.problems.map((p) => <li key={p.text}><Status tone={p.severity === "critical" ? "critical" : "medium"}>{p.text}</Status></li>)}
        </ul>
      )}
      <HostMeters status={s} />
      <div className="border-t border-line p-4">
      <Facts
        items={[
          ["Pictures analysed", d.frames_per_second === null ? "None" : `${d.frames_per_second} per second`],
          ["Time per batch", d.inference_ms === null ? "None" : `${d.inference_ms} ms`],
          ["Picture to alert, 95% below", s.alerts.p95_ms === null ? "No recent alert" : `${s.alerts.p95_ms} ms`],
        ]}
      />
      </div>
    </>
  );
}

export default function CommandCenter() {
  const { can } = useMe();
  const status = useSystemStatus(can("system.read"));
  const overview = useOverview(can("analytics.view"));
  const cameras = useAllCameras(can("cameras.view"));
  const activity = useQuery({
    queryKey: ["audit", "recent"],
    queryFn: () => api<Page<AuditEntry>>("/audit-logs", { query: { page_size: 5 } }),
    refetchInterval: 15_000,
    enabled: can("audit.read"),
  });
  const { incidents, events } = overview.data ?? {};
  const problems = status.data?.problems ?? [];
  return (
    <>
      <title>Command Center · IntelliGuard X</title>
      <PageHeader
        title="Command Center"
        actions={
          can("system.read") &&
          (status.isError ? <Status tone="critical">Server not responding</Status>
            : status.data && (problems.length
              ? <Link href="/system" className="hover:underline"><Status tone={problems[0]!.severity === "critical" ? "critical" : "medium"}>{problems.length === 1 ? "1 thing needs attention" : `${problems.length} things need attention`}</Status></Link>
              : <Status tone="ok">All systems working</Status>))
        }
      />
      <div className="space-y-4">
        {can("analytics.view") && <QueryView query={overview} rows={2}>{(data) => <KeyFigures data={data} />}</QueryView>}
        {cameras.data && !cameras.data.total && (
          <Panel><Empty title="No cameras yet" action={can("cameras.manage") && <Link href="/cameras" className="text-info hover:underline">Add a camera</Link>}>Everything on this page comes from cameras.</Empty></Panel>
        )}
        <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
          <div className="min-w-0 space-y-4">
            {can("incidents.view") && <OpenIncidents />}
            {can("incidents.view") && <RecentEvents />}
            {events && <Hours events={events} />}
            {can("audit.read") && (
              <Panel title="Recent activity" actions={<Link href="/audit" className={more}>Open audit log</Link>}>
                <QueryView query={activity} rows={5}>{(page) => <AuditTable entries={page.items} compact />}</QueryView>
              </Panel>
            )}
          </div>
          <div className="min-w-0 space-y-4">
            {incidents && <Panel title="Active incidents by priority"><SeverityBars counts={incidents.by_priority} /></Panel>}
            {events && <Panel title="Events today by severity"><SeverityBars counts={events.by_severity} /></Panel>}
            {!!cameras.data?.total && <Cameras {...cameras.data} />}
            {can("analytics.view") && !!cameras.data?.items.length && <Movement cameras={cameras.data.items} />}
            {can("system.read") && <Panel title="Performance" actions={<Link href="/system" className={more}>Details</Link>}><QueryView query={status}>{(s) => <Performance status={s} />}</QueryView></Panel>}
          </div>
        </div>
      </div>
    </>
  );
}
