"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { EventView } from "@/components/event-view";
import { IncidentGraph } from "@/components/incident-graph";
import { Handling, StatusActions } from "@/components/incident-actions";
import { SeverityLabel, StatusLabel } from "@/components/security";
import { Empty, Facts, PageHeader, Panel, QueryView } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { IncidentDetail } from "@/types/api";

function Details({ incident }: { incident: IncidentDetail }) {
  const { workspace } = useMe();
  const [chosen, setChosen] = useState<string | null>(null);
  const { events } = incident;
  const event = events.find((e) => e.id === chosen) ?? events[0];
  const time = (iso: string) => formatDateTime(iso, workspace.timezone);
  return (
    <>
      <title>{`Incident ${incident.number} · IntelliGuard X`}</title>
      <PageHeader title={incident.title} description={`Incident ${incident.number}, ${incident.camera_name}`} actions={<div className="flex flex-wrap items-center gap-2"><Link href={`/investigator?incident=${incident.id}`} className="px-2 text-info hover:underline">Investigate</Link><StatusActions incident={incident} /></div>} />
      <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">
          {incident.description && <Panel title="Description"><p className="whitespace-pre-wrap break-words p-4">{incident.description}</p></Panel>}
          {events.length > 1 && <IncidentGraph incidentId={incident.id} events={events} chosen={event?.id ?? null} onChoose={setChosen} />}
          {event ? <EventView key={event.id} event={event} /> : <Panel><Empty title={incident.opened_by ? "This incident was opened by hand and has no events" : "The events were removed after their retention period"} /></Panel>}
        </div>
        <div className="min-w-0 space-y-4">
          <Panel title="Incident">
            <div className="space-y-3 p-4">
              <Facts
                items={[
                  ["Status", <StatusLabel key="status" value={incident.status} />],
                  ["Priority", <SeverityLabel key="priority" value={incident.priority} />],
                  ["Confirmed", incident.confirmed_at ? `${incident.confirmed_by?.full_name ?? "Removed user"}, ${time(incident.confirmed_at)}` : "Not by a person"],
                  ["First event", time(incident.first_event_at)],
                  ["Last event", time(incident.last_event_at)],
                ]}
              />
              {incident.priority_set_by && <p className="text-[13px]">{incident.priority_reason}</p>}
              {incident.priority_factors.length > 0 && (
                <div className="border-t border-line pt-3 text-[13px]">
                  <h3 className="mb-1 font-medium">{incident.priority_set_by ? "Calculated instead" : "How the priority was calculated"}: {incident.priority_score} of 100</h3>
                  <ul className="space-y-0.5 text-muted">
                    {incident.priority_factors.map(([text, points]) => (
                      <li key={text} className="flex justify-between gap-3"><span>{text}</span><span className="tabular-nums">{points > 0 ? `+${points}` : points}</span></li>
                    ))}
                  </ul>
                  <p className="mt-2 text-muted">From 20 low, 40 medium, 60 high, 80 critical. Detection confidence is not part of it.</p>
                </div>
              )}
              {!incident.priority_set_by && !incident.priority_factors.length && <p className="text-[13px] text-muted">{incident.priority_reason}</p>}
            </div>
          </Panel>
          <Panel title={`Events, ${incident.event_count}`}>
            {incident.event_count > events.length && <p className="border-b border-line px-4 py-2 text-[13px] text-muted">Only the newest {events.length} are shown.</p>}
            <ol className="max-h-96 divide-y divide-line overflow-y-auto">
              {events.map((e) => (
                <li key={e.id}>
                  <button type="button" aria-current={e.id === event?.id || undefined} onClick={() => setChosen(e.id)} className="w-full px-4 py-2.5 text-left hover:bg-raised aria-[current]:bg-raised">
                    <span className="flex items-center justify-between gap-3">
                      <span className="font-mono text-[13px] text-muted">{time(e.occurred_at)}</span>
                      <SeverityLabel value={e.severity} />
                    </span>
                    <span className="mt-0.5 block">{e.summary}</span>
                  </button>
                </li>
              ))}
            </ol>
          </Panel>
          <Handling incident={incident} />
        </div>
      </div>
    </>
  );
}

export default function IncidentPage() {
  const { id } = useParams<{ id: string }>();
  const incident = useQuery({ queryKey: ["incidents", id], queryFn: () => api<IncidentDetail>(`/incidents/${id}`) });
  return <QueryView query={incident}>{(data) => <Details incident={data} />}</QueryView>;
}
