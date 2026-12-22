"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { EventView } from "@/components/event-view";
import { SeverityLabel, StatusLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Cell, Empty, Loading, PageHeader, Panel, QueryView, Table } from "@/components/ui/display";
import { Select } from "@/components/ui/form";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime, formatSeconds } from "@/lib/format";
import { EVENT_TYPES } from "@/lib/security";
import type { Analysis, Incident, Page, SecurityEvent, Source, Statement } from "@/types/api";

type Open = (source: Source) => void;

/** The records behind a statement. Events open here, others are named with their time. */
function Sources({ sources, onOpen }: { sources: Source[]; onOpen: Open }) {
  const { can, workspace } = useMe();
  return (
    <span className="mt-0.5 flex flex-wrap gap-x-3 text-[13px] text-muted">
      {sources.map((s) =>
        s.kind === "event" ? (
          <button key={s.id + s.label} type="button" onClick={() => onOpen(s)} className="text-info hover:underline">{s.label}</button>
        ) : s.kind === "incident" ? (
          <Link key={s.id} href={`/incidents/${s.id}`} className="text-info hover:underline">{s.label}</Link>
        ) : s.kind === "movement" && can("evidence.view") ? (
          <Link key={s.id} href="/movements" className="text-info hover:underline">{s.label}</Link>
        ) : (
          <span key={s.id + s.at}>{s.label}{s.at && `, ${formatDateTime(s.at, workspace.timezone)}`}</span>
        ),
      )}
    </span>
  );
}

function Statements({ title, items, onOpen, ordered }: { title: string; items: Statement[]; onOpen: Open; ordered?: boolean }) {
  if (!items.length) return null;
  const List = ordered ? "ol" : "ul";
  return (
    <Panel title={title}>
      <List className="divide-y divide-line">
        {items.map((s, i) => (
          <li key={i} className="px-4 py-2.5">
            {ordered && <span className="mr-2 text-muted tabular-nums">{i + 1}.</span>}
            {s.text}
            <Sources sources={s.sources} onOpen={onOpen} />
          </li>
        ))}
      </List>
    </Panel>
  );
}

function Report({ data }: { data: Analysis }) {
  const { workspace } = useMe();
  const [source, setSource] = useState<Source | null>(null);
  const event = useQuery({ queryKey: ["events", source?.id], queryFn: () => api<SecurityEvent>(`/events/${source!.id}`), enabled: !!source });
  const time = (iso: string) => formatDateTime(iso, workspace.timezone);
  const guesses = [...data.interpretations, ...data.observations.filter((s) => s.basis === "interpretation")];
  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1fr_26rem]">
      <div className="min-w-0 space-y-4">
        <Statements title="Summary" items={data.summary} onOpen={setSource} />
        <Panel title="Timeline">
          <ol className="max-h-[32rem] divide-y divide-line overflow-y-auto">
            {data.timeline.map((t, i) => (
              <li key={i} className="grid gap-x-4 px-4 py-2 sm:grid-cols-[11rem_1fr]">
                <span className="font-mono text-[13px] text-muted">{time(t.at)}</span>
                <span className={t.kind === "event" ? undefined : "text-muted"}>
                  {t.text}
                  {t.kind === "event" && <button type="button" onClick={() => setSource(t.source)} className="ml-2 text-[13px] text-info hover:underline">Show</button>}
                </span>
              </li>
            ))}
          </ol>
          {!data.timeline.length && <Empty title="Nothing is recorded" />}
        </Panel>
        <Statements title="What was seen" items={data.observations.filter((s) => s.basis === "fact")} onOpen={setSource} />
        <Statements title="Rules that reported it" items={data.rules} onOpen={setSource} />
        <Statements title="How sure the detector was" items={data.confidence} onOpen={setSource} />
      </div>
      <div className="min-w-0 space-y-4">
        <Statements title="What a person should do next" items={data.review_steps} onOpen={setSource} ordered />
        <Statements title="Interpretations, not facts" items={guesses} onOpen={setSource} />
        <Panel title="Cameras">
          <ul className="divide-y divide-line">
            {data.cameras.map((c) => (
              <li key={c.name} className="px-4 py-2.5">
                <span className="font-medium">{c.name}</span>, {c.events} {c.events === 1 ? "event" : "events"}
                {c.interruptions.length ? c.interruptions.map((s) => <p key={s.text} className="text-[13px] text-muted">{s.text}</p>) : <p className="text-[13px] text-muted">No interruption is recorded.</p>}
              </li>
            ))}
          </ul>
          {!data.cameras.length && <Empty title="No camera is involved" />}
        </Panel>
        {data.evidence && (
          <Panel title={`Evidence, ${data.evidence.length} files`}>
            <ul className="max-h-72 divide-y divide-line overflow-y-auto">
              {data.evidence.map((e) => (
                <li key={e.evidence_id} className="px-4 py-2">
                  <button type="button" onClick={() => setSource({ kind: "event", id: e.event_id, label: "", at: null })} className="text-info hover:underline">
                    {e.kind === "clip" ? `Clip, ${formatSeconds(e.starts_at, e.ends_at)}` : "Snapshot"}
                  </button>
                  <span className="block text-[13px] text-muted">{time(e.starts_at)}</span>
                  <span className="block truncate font-mono text-[12px] text-muted" title={e.sha256}>SHA-256 {e.sha256}</span>
                </li>
              ))}
            </ul>
            {!data.evidence.length && <Empty title="No files are stored" />}
          </Panel>
        )}
        <Panel title="Related incidents">
          {data.related.length ? (
            <Table head={["Priority", "Incident", "Status"]}>
              {data.related.map((r) => (
                <tr key={r.incident_id}>
                  <Cell><SeverityLabel value={r.priority} /></Cell>
                  <Cell><Link href={`/incidents/${r.incident_id}`} className="hover:underline">{r.number}: {r.title}</Link><span className="block text-[13px] text-muted">{r.reason}</span></Cell>
                  <Cell><StatusLabel value={r.status} /></Cell>
                </tr>
              ))}
            </Table>
          ) : (
            <Empty title="None found" />
          )}
        </Panel>
        <Panel title="Keep in mind">
          <ul className="list-disc space-y-1 p-4 pl-8 text-[13px] text-muted">{data.limitations.map((text) => <li key={text}>{text}</li>)}</ul>
        </Panel>
      </div>
      {source && (
        <Dialog open onClose={() => setSource(null)} title={event.data ? EVENT_TYPES[event.data.type] : "Event"}>
          <QueryView query={event}>{(e) => <EventView event={e} />}</QueryView>
        </Dialog>
      )}
    </div>
  );
}

function Investigator() {
  const router = useRouter();
  const asked = useSearchParams().get("incident");
  const list = useQuery({ queryKey: ["incidents", "list", "investigator"], queryFn: () => api<Page<Incident>>("/incidents", { query: { page_size: 100 } }) });
  const id = asked ?? list.data?.items[0]?.id;
  const analysis = useQuery({ queryKey: ["incidents", id, "analysis"], queryFn: () => api<Analysis>(`/intelligence/incidents/${id}/analysis`), enabled: !!id });
  return (
    <>
      <title>Incident Investigator · IntelliGuard X</title>
      <PageHeader title="Incident Investigator" description="Puts together what is recorded about an incident. Every statement names the records it comes from." />
      <QueryView query={list}>
        {({ items }) =>
          id ? (
            <div className="space-y-4">
              <Panel>
                <div className="flex flex-wrap items-center gap-2 p-3">
                  <Select aria-label="Incident" value={id} onChange={(e) => router.replace(`/investigator?incident=${e.target.value}`)} className="max-w-lg">
                    {!items.some((i) => i.id === id) && <option value={id}>{analysis.data ? `${analysis.data.number}: ${analysis.data.title}` : "Older incident"}</option>}
                    {items.map((i) => <option key={i.id} value={i.id}>{i.number}: {i.title}, {i.camera_name}</option>)}
                  </Select>
                  <Button onClick={() => router.push(`/incidents/${id}`)}>Open incident</Button>
                </div>
              </Panel>
              <QueryView query={analysis} rows={10}>{(data) => <Report key={data.incident_id} data={data} />}</QueryView>
            </div>
          ) : (
            <Panel><Empty title="No incidents yet" /></Panel>
          )
        }
      </QueryView>
    </>
  );
}

export default function InvestigatorPage() {
  // Reading the address needs a boundary while the page is built.
  return <Suspense fallback={<Loading rows={8} />}><Investigator /></Suspense>;
}
