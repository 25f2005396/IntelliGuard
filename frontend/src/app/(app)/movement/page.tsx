"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ColumnChart, type Series } from "@/components/charts";
import { HeatView, VIEWS, type View } from "@/components/heat-view";
import { Cell, Empty, PageHeader, Panel, QueryView, Table } from "@/components/ui/display";
import { Filter, Input } from "@/components/ui/form";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime, fromLocal, toLocal } from "@/lib/format";
import { duration } from "@/lib/heat";
import type { Camera, Heatmap, MovementTotals } from "@/types/api";

const HOUR = 3_600_000;
const PERIODS = [["today", "Today"], ["day", "Last 24 hours"], ["week", "Last 7 days"], ["month", "Last 30 days"], ["custom", "Choose dates"]] as const;

function Numbers({ current, previous, subject }: { current: MovementTotals; previous: MovementTotals | null; subject: string }) {
  const items: [string, string, string | null][] = [
    ["At the same time, on average", current.average?.toFixed(2) ?? "No data", previous?.average?.toFixed(2) ?? null],
    ["Most at the same time", String(current.peak), previous ? String(previous.peak) : null],
    [`${subject} seen`, String(current.tracks), previous ? String(previous.tracks) : null],
    ["Camera was watching", duration(current.observed_seconds), previous ? duration(previous.observed_seconds) : null],
  ];
  return (
    <dl className="grid gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-2 xl:grid-cols-4">
      {items.map(([name, value, before]) => (
        <div key={name} className="bg-panel px-4 py-3">
          <dt className="text-[13px] text-muted">{name}</dt>
          <dd className="mt-0.5 text-2xl font-semibold tabular-nums">{value}</dd>
          {before !== null && <dd className="text-[13px] text-muted">Before: {before}</dd>}
        </div>
      ))}
    </dl>
  );
}

function Report({ camera, data, view }: { camera: Camera; data: Heatmap; view: View }) {
  const { workspace } = useMe();
  const { current, previous } = data;
  const subject = data.subject === "person" ? "People" : "Vehicles";
  const name = (m: MovementTotals) => `${formatDateTime(m.since, workspace.timezone).slice(0, -3)} to ${formatDateTime(m.until, workspace.timezone).slice(0, -3)}`;
  if (!current.observed_seconds) return <Panel><Empty title="The camera was not watching">Nothing was tracked in this period. Movement is recorded while a camera runs with detection switched on.</Empty></Panel>;
  const series = (pick: (h: MovementTotals["hours"][number]) => number | null): Series[] =>
    [{ name: "This period", values: current.hours.map(pick) }, ...(previous?.observed_seconds ? [{ name: "Before", values: previous.hours.map(pick) }] : [])];
  const hours = current.hours.map((h) => `${String(h.hour).padStart(2, "0")}:00`);
  return (
    <div className="space-y-4">
      <p className="text-[13px] text-muted">{name(current)}{previous && `, compared with ${name(previous)}`}</p>
      <Numbers current={current} previous={previous} subject={subject} />
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <Panel title="Where in the picture">
          {current.too_few ? (
            <Empty title="Too few for a heatmap">Only {current.tracks} were seen. Below {data.min_tracks}, it would show the ways of single people.</Empty>
          ) : current.tracks ? (
            <HeatView camera={camera} data={data} view={view} />
          ) : (
            <Empty title="Nobody was seen">The camera was watching, but nothing of this kind passed.</Empty>
          )}
        </Panel>
        <div className="space-y-4">
          <Panel title="When, by hour of the day">
            <ColumnChart title="Average at the same time by hour" unit={`${subject} at the same time, on average`} labels={hours} labelEvery={4} head="Hour" format={(v) => v.toFixed(2)} series={series((h) => h.average)} />
          </Panel>
          <Panel title="Most at the same time, by hour">
            <ColumnChart title="Peak by hour" unit={`${subject} at the same time`} labels={hours} labelEvery={4} head="Hour" format={(v) => String(Math.round(v * 100) / 100)} series={series((h) => (h.observed_seconds ? h.peak : null))} />
          </Panel>
        </div>
      </div>
      <Panel title="Zones">
        {current.zones.length ? (
          <Table head={["Zone", "Inside on average", "Most at the same time", "Visits", "Time per visit", ...(previous ? ["Visits before"] : [])]}>
            {current.zones.map((z) => (
              <tr key={z.zone_id} className="tabular-nums">
                <Cell className="font-medium">{z.name}</Cell>
                <Cell>{z.average.toFixed(2)}</Cell>
                <Cell>{z.peak}</Cell>
                <Cell>{z.visits}</Cell>
                <Cell>{z.seconds_per_visit === null ? "None" : duration(z.seconds_per_visit)}</Cell>
                {previous && <Cell>{previous.zones.find((p) => p.zone_id === z.zone_id)?.visits ?? "No data"}</Cell>}
              </tr>
            ))}
          </Table>
        ) : (
          <Empty title="This camera has no zones">Draw zones to see how many people are in them.</Empty>
        )}
      </Panel>
      <p className="text-[13px] text-muted">Only totals are kept, for {data.retention_days} days. A person who leaves and returns, or is lost for a moment, counts again.</p>
    </div>
  );
}

function Movement({ cameras }: { cameras: Camera[] }) {
  const { workspace } = useMe();
  const zone = workspace.timezone;
  const [camera, setCamera] = useState(cameras.find((c) => c.is_enabled) ?? cameras[0]!);
  const [subject, setSubject] = useState("person");
  const [period, setPeriod] = useState<string>("day");
  const [view, setView] = useState<View>("dwell");
  const [from, setFrom] = useState(() => toLocal(new Date(Date.now() - 24 * HOUR), zone).slice(0, 16));
  const [to, setTo] = useState(() => toLocal(new Date(), zone).slice(0, 16));
  const compare = view === "change";
  const custom = period === "custom";
  const valid = !custom || (!!from && !!to && from < to);
  const query = useQuery({
    queryKey: ["heatmap", camera.id, subject, period, compare, custom && from, custom && to],
    queryFn: () => {
      const now = Date.now();
      const length = { day: 24, week: 168, month: 720 }[period];
      const since = custom ? fromLocal(`${from}:00`, zone) : length ? new Date(now - length * HOUR).toISOString() : fromLocal(`${toLocal(new Date(now), zone).slice(0, 10)}T00:00:00`, zone);
      const until = custom ? fromLocal(`${to}:00`, zone) : new Date(now).toISOString();
      return api<Heatmap>("/analytics/heatmaps", { query: { camera_id: camera.id, subject, since, until, compare } });
    },
    enabled: valid,
    placeholderData: keepPreviousData,
    refetchInterval: custom ? false : 60_000,
  });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Filter label="Camera" value={camera.id} options={cameras.map((c) => [c.id, c.name])} onChange={(id) => setCamera(cameras.find((c) => c.id === id)!)} />
        <Filter label="Period" value={period} options={PERIODS} onChange={setPeriod} />
        {custom && (
          <>
            <Input type="datetime-local" aria-label="From" value={from} onChange={(e) => setFrom(e.target.value)} className="w-52" />
            <Input type="datetime-local" aria-label="To" value={to} onChange={(e) => setTo(e.target.value)} className="w-52" />
          </>
        )}
        <Filter label="What moved" value={subject} options={[["person", "People"], ["vehicle", "Vehicles"]]} onChange={setSubject} />
        <Filter label="Heatmap" value={view} options={VIEWS} onChange={(v) => setView(v as View)} />
      </div>
      {valid ? (
        <QueryView query={query} rows={10}>{(data) => <Report camera={cameras.find((c) => c.id === data.camera_id) ?? camera} data={data} view={view} />}</QueryView>
      ) : (
        <p role="alert" className="text-critical">The start must be before the end.</p>
      )}
    </>
  );
}

export default function MovementPage() {
  const cameras = useAllCameras();
  return (
    <>
      <title>Movement Analytics · IntelliGuard X</title>
      <PageHeader title="Movement Analytics" description="How busy places are, where people stay and when. Built from totals, not from single people." />
      <QueryView query={cameras}>{({ items }) => (items.length ? <Movement cameras={items} /> : <Panel><Empty title="No cameras yet" /></Panel>)}</QueryView>
    </>
  );
}
