"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { CameraState } from "@/components/camera-view";
import { AuditTable } from "@/components/audit-table";
import { IncidentTable } from "@/components/incident-table";
import { HostMeters } from "@/components/host-meters";
import { Empty, PageHeader, Panel, QueryView, Status } from "@/components/ui/display";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { useSystemStatus } from "@/hooks/use-system-status";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useLive } from "@/store/live";
import type { AuditEntry, Camera, Incident, Page } from "@/types/api";

const more = "text-[13px] text-info hover:underline";

function Surveillance() {
  const { can } = useMe();
  const cameras = useAllCameras();
  const pushed = useLive((s) => s.cameras);
  return (
    <Panel title="Surveillance" actions={<Link href="/live" className={more}>Open live view</Link>}>
      <QueryView query={cameras}>
        {({ items, total }) => {
          if (!total)
            return (
              <Empty title="No cameras yet" action={can("cameras.manage") && <Link href="/cameras" className="text-info hover:underline">Add a camera</Link>} />
            );
          const stateOf = (c: Camera) => (pushed[c.id] ?? c.live).status;
          const online = items.filter((c) => stateOf(c) === "online").length;
          const enabled = items.filter((c) => c.is_enabled).length;
          const failing = items.filter((c) => c.is_enabled && !["online", "ended"].includes(stateOf(c))).length;
          return (
            <>
              <dl className="grid grid-cols-2 border-b border-line sm:grid-cols-4">
                {([["Cameras", total], ["Online", online], ["Not connected", failing], ["Off", items.length - enabled]] as const).map(([label, count]) => (
                  <div key={label} className="px-4 py-3">
                    <dt className="text-[13px] text-muted">{label}</dt>
                    <dd className={cn("text-xl font-semibold", label === "Not connected" && count > 0 && "text-high")}>{count}</dd>
                  </div>
                ))}
              </dl>
              <ul className="divide-y divide-line">
                {items.slice(0, 8).map((camera) => (
                  <li key={camera.id} className="flex items-center justify-between gap-4 px-4 py-2">
                    <Link href={`/cameras/${camera.id}`} className="truncate hover:underline">{camera.name}</Link>
                    <CameraState camera={camera} />
                  </li>
                ))}
              </ul>
              {total > 8 && <p className="border-t border-line px-4 py-2 text-[13px]"><Link href="/cameras" className="text-info hover:underline">See all {total} cameras</Link></p>}
            </>
          );
        }}
      </QueryView>
    </Panel>
  );
}

function OpenIncidents() {
  const incidents = useQuery({
    queryKey: ["incidents", "open"],
    queryFn: () => api<Page<Incident>>("/incidents", { query: { status: "open", page_size: 5 } }),
  });
  return (
    <Panel title="Open incidents" actions={<Link href="/incidents" className={more}>{incidents.data && incidents.data.total > 5 ? `See all ${incidents.data.total}` : "All incidents"}</Link>}>
      <QueryView query={incidents} rows={2}>
        {({ items }) => (items.length ? <IncidentTable incidents={items} compact /> : <Empty title="No open incidents" />)}
      </QueryView>
    </Panel>
  );
}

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
          {can("incidents.view") && <OpenIncidents />}
          {can("cameras.view") && <Surveillance />}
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
