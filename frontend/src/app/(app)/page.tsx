"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { AuditTable } from "@/components/audit-table";
import { HostMeters } from "@/components/host-meters";
import { Empty, PageHeader, Panel, QueryView, Status } from "@/components/ui/display";
import { useMe } from "@/hooks/use-me";
import { useSystemStatus } from "@/hooks/use-system-status";
import { api } from "@/lib/api";
import type { AuditEntry, Page } from "@/types/api";

const more = "text-[13px] text-info hover:underline";

export default function CommandCenter() {
  const { can } = useMe();
  const status = useSystemStatus(can("system.read"));
  const activity = useQuery({
    queryKey: ["audit", "recent"],
    queryFn: () => api<Page<AuditEntry>>("/audit-logs", { query: { page_size: 10 } }),
    refetchInterval: 15_000,
    enabled: can("audit.read"),
  });

  return (
    <>
      <title>Command Center · IntelliGuard X</title>
      <PageHeader
        title="Command Center"
        actions={
          can("system.read") &&
          (status.isError ? (
            <Status tone="critical">Server not responding</Status>
          ) : (
            status.data && <Status tone="ok">Server and database online</Status>
          ))
        }
      />
      <div className="grid items-start gap-4 xl:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">
          <Panel title="Surveillance">
            <Empty title="No cameras yet">
              This version cannot connect cameras. Live video, detections and incidents will appear here once
              camera support is added in Phase 2.
            </Empty>
          </Panel>
          {can("audit.read") && (
            <Panel title="Recent activity" actions={<Link href="/audit" className={more}>Open audit log</Link>}>
              <QueryView query={activity} rows={6}>
                {(page) => <AuditTable entries={page.items} compact />}
              </QueryView>
            </Panel>
          )}
        </div>
        {can("system.read") && (
          <Panel title="This server" actions={<Link href="/system" className={more}>Details</Link>}>
            <QueryView query={status}>{(data) => <HostMeters status={data} />}</QueryView>
          </Panel>
        )}
      </div>
    </>
  );
}
