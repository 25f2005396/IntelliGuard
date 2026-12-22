"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { OpenIncidentDialog } from "@/components/incident-actions";
import { IncidentTable } from "@/components/incident-table";
import { Button } from "@/components/ui/button";
import { Empty, PageHeader, Pagination, Panel, QueryView } from "@/components/ui/display";
import { Filter, Input } from "@/components/ui/form";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { SEVERITY_OPTIONS, STATUS_OPTIONS } from "@/lib/security";
import type { Incident, Page } from "@/types/api";

const START = { status: "open", priority: "", camera_id: "", mine: "", search: "", page: 1 };

export default function IncidentsPage() {
  const { can } = useMe();
  const cameras = useAllCameras(can("cameras.view"));
  const router = useRouter();
  const [opening, setOpening] = useState(false);
  const [filters, setFilters] = useState(START);
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const query = useQuery({
    queryKey: ["incidents", "list", filters],
    queryFn: () => api<Page<Incident>>("/incidents", { query: filters }),
    placeholderData: keepPreviousData,
  });
  const unfiltered = Object.entries(START).every(([key, value]) => key === "page" || filters[key as keyof typeof START] === value);
  return (
    <>
      <title>Incidents · IntelliGuard X</title>
      <PageHeader title="Incidents" description="Related events are grouped here. They are automatic observations until a person confirms them." actions={can("incidents.manage") && <Button onClick={() => setOpening(true)}>Open an incident</Button>} />
      {opening && <OpenIncidentDialog onClose={() => setOpening(false)} onCreated={(id) => router.push(`/incidents/${id}`)} />}
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Input type="search" aria-label="Search" placeholder="Title, camera or number" value={filters.search} onChange={(e) => change({ search: e.target.value })} className="w-56" />
          <Filter label="Filter by status" value={filters.status} options={STATUS_OPTIONS} onChange={(status) => change({ status })} />
          <Filter label="Filter by priority" value={filters.priority} options={[["", "All priorities"], ...SEVERITY_OPTIONS.slice(1)]} onChange={(priority) => change({ priority })} />
          {cameras.data && (
            <Filter label="Filter by camera" value={filters.camera_id} options={[["", "All cameras"], ...cameras.data.items.map((c) => [c.id, c.name] as const)]} onChange={(camera_id) => change({ camera_id })} />
          )}
          {can("incidents.manage") && <Filter label="Filter by assignment" value={filters.mine} options={[["", "Assigned to anyone"], ["true", "Assigned to me"]]} onChange={(mine) => change({ mine })} />}
        </div>
        <QueryView query={query} rows={8}>
          {(page) =>
            page.items.length ? (
              <>
                <IncidentTable incidents={page.items} />
                <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
              </>
            ) : unfiltered ? (
              <Empty title="No open incidents">New ones appear here by themselves.</Empty>
            ) : (
              <Empty title="No matching incidents" />
            )
          }
        </QueryView>
      </Panel>
    </>
  );
}
