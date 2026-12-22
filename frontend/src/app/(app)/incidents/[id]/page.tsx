"use client";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { useState } from "react";
import { EventView } from "@/components/event-view";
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
      <PageHeader title={incident.title} description={`Incident ${incident.number}, ${incident.camera_name}`} actions={<StatusActions incident={incident} />} />
      <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">{event ? <EventView key={event.id} event={event} /> : <Panel><Empty title="The events were removed after their retention period" /></Panel>}</div>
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
              <p className="text-[13px] text-muted">{incident.priority_reason}</p>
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
