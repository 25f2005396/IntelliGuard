"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ColumnChart } from "@/components/charts";
import { Figures, percent, SeverityBars } from "@/components/numbers";
import { Button } from "@/components/ui/button";
import { Cell, Empty, PageHeader, Panel, QueryView, Table } from "@/components/ui/display";
import { Filter, Input } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api, fetchFile, saveFile } from "@/lib/api";
import { formatDateTime, fromLocal, toLocal } from "@/lib/format";
import { duration } from "@/lib/heat";
import { EVENT_TYPES } from "@/lib/security";
import type { Count, EventType, Report } from "@/types/api";

const DAY = 86_400_000;
const PERIODS = [["1", "Last 24 hours"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["custom", "Choose dates"]] as const;

const minutes = (value: number | null) => (value === null ? "No data" : value < 90 ? `${value} min` : `${(value / 60).toFixed(1)} h`);
const change = (now: number, before: number) => (now === before ? "Same as before" : `${before} before`);

function Ranking({ title, head, rows }: { title: string; head: string; rows: Count[] }) {
  return (
    <Panel title={title}>
      {rows.length ? (
        <Table head={[head, "Events", "Before"]}>
          {rows.map((r) => <tr key={r.name} className="tabular-nums"><Cell className="font-medium">{r.name}</Cell><Cell>{r.count}</Cell><Cell className="text-muted">{r.before}</Cell></tr>)}
        </Table>
      ) : <Empty title="No events" />}
    </Panel>
  );
}

function Content({ report }: { report: Report }) {
  const { events: e, cameras } = report;
  const time = (iso: string) => formatDateTime(iso, report.timezone).slice(0, -3);
  const labels = e.points.map((p) => (e.bucket === "hour" ? time(p.at).slice(-5) : time(p.at).slice(0, 6)));
  // Two days hold every hour twice, so the position keeps the labels apart.
  const unique = labels.map((l, i) => (labels.indexOf(l) === i ? l : `${l} (${i})`));
  const { incidents } = e;
  const shorter = Date.parse(cameras.history_from) - Date.parse(cameras.since) > 60_000;
  return (
    <div className="space-y-4">
      <p className="text-muted">
        {report.organization}: {time(e.since)} to {time(e.until)}, {report.timezone.replaceAll("_", " ")}. “Before” is the same length of time just before. Created {time(report.created_at)} by {report.created_by}.
      </p>
      <Figures
        className="grid-cols-2 lg:grid-cols-4"
        items={[
          { label: "Events", value: e.total, note: change(e.total, e.before) },
          { label: "Incidents opened", value: incidents.opened, note: `${incidents.closed} closed, ${incidents.still_open} still active` },
          { label: "Time to acknowledge", value: minutes(incidents.minutes_to_acknowledge), note: "Half were faster" },
          { label: "Time to close", value: minutes(incidents.minutes_to_close), note: `${incidents.false_positive} were false alarms` },
        ]}
      />
      {e.total > 0 ? (
        <>
          <Panel title={e.bucket === "hour" ? "Events by hour" : "Events by day"}>
            <ColumnChart whole title="Events over time" unit="Events" labels={unique} labelEvery={Math.ceil(unique.length / 8)} head={e.bucket === "hour" ? "Hour" : "Day"} series={[{ name: "Events", values: e.points.map((p) => Object.values(p.by_severity).reduce((a, b) => a + b, 0)) }]} />
          </Panel>
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Panel title="By severity"><SeverityBars counts={e.by_severity} /></Panel>
            <Panel title="By hour of the day"><ColumnChart whole title="Events by hour of the day" unit="Events" labels={e.by_hour.map((_, i) => `${String(i).padStart(2, "0")}:00`)} labelEvery={4} head="Hour" series={[{ name: "Events", values: e.by_hour }]} /></Panel>
            <Ranking title="By camera" head="Camera" rows={e.by_camera} />
            <Ranking title="By rule" head="Rule" rows={e.by_rule} />
            <Panel title="By type">
              <Table head={["Type", "Events"]}>
                {(Object.entries(e.by_type) as [EventType, number][]).map(([type, n]) => <tr key={type} className="tabular-nums"><Cell className="font-medium">{EVENT_TYPES[type]}</Cell><Cell>{n}</Cell></tr>)}
              </Table>
            </Panel>
          </div>
        </>
      ) : <Panel><Empty title="No events in this period" /></Panel>}
      <Panel title="Reliability of the cameras">
        {cameras.cameras.length ? (
          <Table head={["Camera", "Available", "Watched", "Outages", "Longest outage", "Pictures per second", "Delay", "Events"]}>
            {cameras.cameras.map((c) => (
              <tr key={c.camera_id} className="tabular-nums">
                <Cell className="font-medium">{c.name}{c.location && <span className="block text-[13px] font-normal text-muted">{c.location}</span>}</Cell>
                <Cell>{percent(c.availability)}</Cell><Cell>{c.watched_seconds ? duration(c.watched_seconds) : "Not at all"}</Cell><Cell>{c.outages}</Cell>
                <Cell>{c.outages ? duration(c.longest_outage_seconds) : "None"}</Cell><Cell>{c.average_fps ?? "No data"}</Cell><Cell>{c.average_latency_ms === null ? "No data" : `${c.average_latency_ms} ms`}</Cell><Cell>{c.events}</Cell>
              </tr>
            ))}
          </Table>
        ) : <Empty title="No cameras" />}
        <p className="border-t border-line px-4 py-2.5 text-[13px] text-muted">
          Available is the share of the time in which a camera was switched on and delivered pictures. Time while the server was off is not counted.
          {shorter && ` Connections are known only since ${time(cameras.history_from)}.`}
        </p>
      </Panel>
    </div>
  );
}

function Reports() {
  const { workspace } = useMe();
  const zone = workspace.timezone;
  const [period, setPeriod] = useState("7");
  const [from, setFrom] = useState(() => toLocal(new Date(Date.now() - 7 * DAY), zone).slice(0, 10));
  const [to, setTo] = useState(() => toLocal(new Date(), zone).slice(0, 10));
  const custom = period === "custom";
  const valid = !custom || (!!from && !!to && from <= to && Date.parse(to) - Date.parse(from) < 365 * DAY);
  const range = () => {
    if (!custom) return { since: new Date(Date.now() - Number(period) * DAY).toISOString(), until: new Date().toISOString() };
    const after = new Date(Date.parse(to) + DAY).toISOString().slice(0, 10);
    return { since: fromLocal(`${from}T00:00:00`, zone), until: fromLocal(`${after}T00:00:00`, zone) };
  };
  const report = useQuery({
    queryKey: ["report", period, custom && from, custom && to],
    queryFn: () => api<Report>("/reports/summary", { query: range() }),
    enabled: valid,
    placeholderData: keepPreviousData,
  });
  const save = useAction<string, { blob: Blob; name: string }>({ run: (table) => fetchFile(`/reports/export?${new URLSearchParams({ table, ...range() })}`), refresh: ["audit"], onSuccess: saveFile });
  return (
    <>
      <PageHeader title="Reports" description="Events, incidents and cameras over a period, from stored records." actions={<Button onClick={() => window.print()} disabled={!report.data} className="print:hidden">Print or save as PDF</Button>} />
      <div className="mb-4 flex flex-wrap items-center gap-2 print:hidden">
        <Filter label="Period" value={period} options={PERIODS} onChange={setPeriod} />
        {custom && (
          <>
            <Input type="date" aria-label="From" value={from} onChange={(e) => setFrom(e.target.value)} className="w-40" />
            <Input type="date" aria-label="To" value={to} onChange={(e) => setTo(e.target.value)} className="w-40" />
          </>
        )}
        <span className="ml-auto text-[13px] text-muted">Export</span>
        {[["events", "Events"], ["incidents", "Incidents"], ["cameras", "Cameras"]].map(([key, label]) => <Button key={key} disabled={!valid || save.isPending} onClick={() => save.mutate(key!)}>{label} as CSV</Button>)}
      </div>
      {valid ? <QueryView query={report} rows={10}>{(data) => <Content report={data} />}</QueryView> : <p role="alert" className="text-critical">Choose a start before the end, and at most a year.</p>}
    </>
  );
}

export default function ReportsPage() {
  const { can } = useMe();
  return (
    <>
      <title>Reports · IntelliGuard X</title>
      {can("incidents.view") && can("cameras.view") ? <Reports /> : <Panel><Empty title="Your role does not include reports">They need the permissions to view cameras and incidents.</Empty></Panel>}
    </>
  );
}
