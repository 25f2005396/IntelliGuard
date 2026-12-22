"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { SeverityLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Table } from "@/components/ui/display";
import { Filter } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { SEVERITY_OPTIONS } from "@/lib/security";
import type { Alert, Page } from "@/types/api";

function AcknowledgeButton({ alert }: { alert: Alert }) {
  const { can } = useMe();
  const acknowledge = useAction({
    run: () => api(`/alerts/${alert.id}/acknowledge`, { method: "POST" }),
    refresh: ["alerts", "incidents", "audit"],
  });
  if (alert.status !== "new" || !can("incidents.manage")) return null;
  return (
    <Button disabled={acknowledge.isPending} onClick={() => acknowledge.mutate()} aria-label={`Acknowledge the alert of incident ${alert.incident_number}`}>
      Acknowledge
    </Button>
  );
}

const STATES: [string, string][] = [["new", "Not acknowledged"], ["acknowledged", "Acknowledged"], ["resolved", "Resolved"], ["", "All alerts"]];

export default function AlertsPage() {
  const { workspace } = useMe();
  const [filters, setFilters] = useState({ status: "new", severity: "", page: 1 });
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const query = useQuery({
    queryKey: ["alerts", "list", filters],
    queryFn: () => api<Page<Alert>>("/alerts", { query: filters }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <title>Alerts · IntelliGuard X</title>
      <PageHeader title="Alerts" description="An alert is raised when an incident opens or becomes more serious." />
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Filter label="Filter by status" value={filters.status} options={STATES} onChange={(status) => change({ status })} />
          <Filter label="Filter by severity" value={filters.severity} options={SEVERITY_OPTIONS} onChange={(severity) => change({ severity })} />
        </div>
        <QueryView query={query} rows={8}>
          {(page) =>
            page.items.length ? (
              <>
                <Table head={["Severity", "What happened", "Camera", "Time", "Handled by", ""]}>
                  {page.items.map((alert) => (
                    <tr key={alert.id}>
                      <Cell><SeverityLabel value={alert.severity} /></Cell>
                      <Cell className="min-w-64">
                        <Link href={`/incidents/${alert.incident_id}`} className="hover:underline">{alert.message}</Link>
                        <span className="block text-[13px] text-muted">Incident {alert.incident_number}</span>
                      </Cell>
                      <Cell>{alert.camera_name}</Cell>
                      <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(alert.created_at, workspace.timezone)}</Cell>
                      <Cell className="text-muted">{alert.assignee ?? alert.acknowledged_by ?? "Nobody yet"}</Cell>
                      <Cell className="text-right"><AcknowledgeButton alert={alert} /></Cell>
                    </tr>
                  ))}
                </Table>
                <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
              </>
            ) : filters.status === "new" && !filters.severity ? (
              <Empty title="Nothing is waiting">Every alert has been acknowledged.</Empty>
            ) : (
              <Empty title="No matching alerts" />
            )
          }
        </QueryView>
      </Panel>
    </>
  );
}
