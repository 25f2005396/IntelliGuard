"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { EventView } from "@/components/event-view";
import { MissedDialog } from "@/components/feedback";
import { SeverityLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Table } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { EVENT_OPTIONS, EVENT_TYPES, SEVERITY_OPTIONS } from "@/lib/security";
import type { Page, SecurityEvent } from "@/types/api";

export default function EventsPage() {
  const { can, workspace } = useMe();
  const cameras = useAllCameras(can("cameras.view"));
  const [filters, setFilters] = useState({ camera_id: "", type: "", severity: "", page: 1 });
  const [open, setOpen] = useState<string | null>(null);
  const [missed, setMissed] = useState(false);
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const query = useQuery({
    queryKey: ["events", filters],
    queryFn: () => api<Page<SecurityEvent>>("/events", { query: filters }),
    placeholderData: keepPreviousData,
  });
  const shown = query.data?.items.find((e) => e.id === open);
  return (
    <>
      <title>Events · IntelliGuard X</title>
      <PageHeader title="Events" description="Everything that the rules have reported, one entry for each occurrence." actions={can("incidents.manage") && <Button onClick={() => setMissed(true)}>Report a missed event</Button>} />
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          {cameras.data && (
            <Filter label="Filter by camera" value={filters.camera_id} options={[["", "All cameras"], ...cameras.data.items.map((c) => [c.id, c.name] as const)]} onChange={(camera_id) => change({ camera_id })} />
          )}
          <Filter label="Filter by type" value={filters.type} options={EVENT_OPTIONS} onChange={(type) => change({ type })} className="w-52" />
          <Filter label="Filter by severity" value={filters.severity} options={SEVERITY_OPTIONS} onChange={(severity) => change({ severity })} />
        </div>
        <QueryView query={query} rows={8}>
          {(page) =>
            page.items.length ? (
              <>
                <Table head={["Time", "Type", "What happened", "Camera", "Severity", ""]}>
                  {page.items.map((event) => (
                    <tr key={event.id}>
                      <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(event.occurred_at, workspace.timezone)}</Cell>
                      <Cell className="whitespace-nowrap">{EVENT_TYPES[event.type]}</Cell>
                      <Cell className="min-w-64">{event.summary}</Cell>
                      <Cell>{event.camera_name}</Cell>
                      <Cell><SeverityLabel value={event.severity} /></Cell>
                      <Cell className="text-right">
                        {event.incident_id ? (
                          <Link href={`/incidents/${event.incident_id}`} className="whitespace-nowrap text-info hover:underline">Open incident</Link>
                        ) : (
                          <Button onClick={() => setOpen(event.id)}>Details</Button>
                        )}
                      </Cell>
                    </tr>
                  ))}
                </Table>
                <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
              </>
            ) : filters.camera_id || filters.type || filters.severity ? (
              <Empty title="No matching events" />
            ) : (
              <Empty title="No events yet" action={can("cameras.view") && <Link href="/zones" className="text-info hover:underline">Zones and boundaries</Link>}>
                Events appear when someone enters a restricted zone, stays too long or crosses a boundary.
              </Empty>
            )
          }
        </QueryView>
      </Panel>
      {missed && <MissedDialog onClose={() => setMissed(false)} />}
      {shown && (
        <Dialog open onClose={() => setOpen(null)} title={EVENT_TYPES[shown.type]}>
          <EventView event={shown} />
        </Dialog>
      )}
    </>
  );
}
