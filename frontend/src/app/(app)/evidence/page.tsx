"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { EvidenceMedia, SeverityLabel } from "@/components/security";
import { Empty, PageHeader, Pagination, Panel, QueryView } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { EVENT_OPTIONS } from "@/lib/security";
import type { EvidenceItem, Page } from "@/types/api";

export default function EvidencePage() {
  const { can, workspace } = useMe();
  const cameras = useAllCameras(can("cameras.view"));
  const [filters, setFilters] = useState({ kind: "snapshot", camera_id: "", type: "", page: 1 });
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const query = useQuery({
    queryKey: ["evidence", filters],
    queryFn: () => api<Page<EvidenceItem>>("/evidence", { query: { ...filters, page_size: 12 } }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <title>Evidence · IntelliGuard X</title>
      <PageHeader title="Evidence" description="Pictures and clips of events. Viewing and downloading them is written to the audit log." />
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Filter label="Filter by kind" value={filters.kind} options={[["snapshot", "Snapshots"], ["clip", "Clips"]]} onChange={(kind) => change({ kind })} />
          {cameras.data && (
            <Filter label="Filter by camera" value={filters.camera_id} options={[["", "All cameras"], ...cameras.data.items.map((c) => [c.id, c.name] as const)]} onChange={(camera_id) => change({ camera_id })} />
          )}
          <Filter label="Filter by type" value={filters.type} options={EVENT_OPTIONS} onChange={(type) => change({ type })} className="w-52" />
        </div>
        <QueryView query={query} rows={8}>
          {(page) =>
            page.items.length ? (
              <>
                <ul className="grid gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
                  {page.items.map((item) => (
                    <li key={item.id} className="min-w-0 overflow-hidden rounded-md border border-line">
                      <div className="aspect-video overflow-hidden bg-black"><EvidenceMedia item={item} alt={item.event_summary} /></div>
                      <div className="space-y-1 p-3">
                        <div className="flex items-center justify-between gap-3">
                          <span className="font-mono text-[13px] text-muted">{formatDateTime(item.starts_at, workspace.timezone)}</span>
                          <SeverityLabel value={item.severity} />
                        </div>
                        <p>{item.event_summary}</p>
                        <p className="flex justify-between gap-3 text-[13px] text-muted">
                          {item.camera_name}
                          {item.incident_id && <Link href={`/incidents/${item.incident_id}`} className="text-info hover:underline">Open incident</Link>}
                        </p>
                      </div>
                    </li>
                  ))}
                </ul>
                <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
              </>
            ) : (
              <Empty title={filters.camera_id || filters.type ? "No matching evidence" : "No evidence yet"} />
            )
          }
        </QueryView>
      </Panel>
    </>
  );
}
