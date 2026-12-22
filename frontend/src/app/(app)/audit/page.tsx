"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { AuditTable } from "@/components/audit-table";
import { PageHeader, Pagination, Panel, QueryView } from "@/components/ui/display";
import { Input, Select } from "@/components/ui/form";
import { api } from "@/lib/api";
import type { AuditEntry, Page } from "@/types/api";

export default function AuditPage() {
  const [filters, setFilters] = useState({ actor: "", action: "", outcome: "", page: 1 });
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const query = useQuery({
    queryKey: ["audit", filters],
    queryFn: () => api<Page<AuditEntry>>("/audit-logs", { query: filters }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <title>Audit Log · IntelliGuard X</title>
      <PageHeader title="Audit Log" description="Sign-ins, changes, and who viewed evidence. Entries cannot be edited or deleted here." />
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Input type="search" aria-label="Filter by username" placeholder="Username" value={filters.actor} onChange={(e) => change({ actor: e.target.value })} className="w-52" />
          <Select aria-label="Filter by area" value={filters.action} onChange={(e) => change({ action: e.target.value })} className="w-44">
            <option value="">All areas</option>
            <option value="auth.">Sign-in and passwords</option>
            <option value="camera">Cameras</option>
            <option value="zones.">Zones</option>
            <option value="boundaries.">Boundaries</option>
            <option value="schedules.">Schedules</option>
            <option value="incidents.">Incidents</option>
            <option value="evidence.">Evidence</option>
            <option value="users.">Users</option>
            <option value="roles.">Roles</option>
            <option value="settings.">Settings</option>
          </Select>
          <Select aria-label="Filter by outcome" value={filters.outcome} onChange={(e) => change({ outcome: e.target.value })} className="w-40">
            <option value="">All outcomes</option>
            <option value="success">Succeeded</option>
            <option value="failure">Failed</option>
          </Select>
        </div>
        <QueryView query={query} rows={8}>
          {(page) => (
            <>
              <AuditTable entries={page.items} />
              <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
            </>
          )}
        </QueryView>
      </Panel>
    </>
  );
}
