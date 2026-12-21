"use client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { EditAndRemove, PowerButton } from "@/components/camera-actions";
import { CameraFormDialog } from "@/components/camera-form";
import { GroupsDialog } from "@/components/camera-groups";
import { CameraState } from "@/components/camera-view";
import { Button } from "@/components/ui/button";
import { Cell, Empty, PageHeader, Pagination, Panel, QueryView, Table } from "@/components/ui/display";
import { Input, Select } from "@/components/ui/form";
import { useCameraGroups } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { describeError, describeSource } from "@/lib/camera";
import { formatDateTime } from "@/lib/format";
import { useCameraLive } from "@/store/live";
import type { Camera, Page } from "@/types/api";

function CameraRow({ camera }: { camera: Camera }) {
  const { workspace } = useMe();
  const live = useCameraLive(camera);
  return (
    <tr>
      <Cell className="min-w-40">
        <Link href={`/cameras/${camera.id}`} className="font-medium hover:underline">{camera.name}</Link>
        <p className="text-[13px] text-muted">{[camera.location, camera.group?.name].filter(Boolean).join(", ")}</p>
      </Cell>
      <Cell className="max-w-56 truncate text-muted">{describeSource(camera)}</Cell>
      <Cell>
        <CameraState camera={camera} />
        {live.error && <p className="mt-0.5 min-w-48 max-w-[40ch] text-[13px] text-muted">{describeError(live.error)}</p>}
      </Cell>
      <Cell className="whitespace-nowrap tabular-nums">
        {live.processed_fps === null ? <span className="text-muted">None</span> : <>{live.processed_fps.toFixed(1)} fps, {live.latency_ms?.toFixed(1)} ms</>}
      </Cell>
      <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(camera.last_connected_at, workspace.timezone)}</Cell>
      <Cell>
        <div className="flex justify-end gap-2">
          <PowerButton camera={camera} />
          <EditAndRemove camera={camera} />
        </div>
      </Cell>
    </tr>
  );
}

export default function CamerasPage() {
  const { can } = useMe();
  const manage = can("cameras.manage");
  const [filters, setFilters] = useState({ search: "", group_id: "", page: 1 });
  const [open, setOpen] = useState<"add" | "groups" | null>(null);
  const change = (patch: Partial<typeof filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const groups = useCameraGroups();
  const cameras = useQuery({
    queryKey: ["cameras", "list", filters],
    queryFn: () => api<Page<Camera>>("/cameras", { query: filters }),
    placeholderData: keepPreviousData,
  });
  const filtering = !!(filters.search || filters.group_id);
  const addButton = manage && (
    <Button variant="primary" onClick={() => setOpen("add")}><Plus aria-hidden /> Add camera</Button>
  );
  return (
    <>
      <title>Cameras · IntelliGuard X</title>
      <PageHeader title="Cameras" actions={manage && <div className="flex gap-2"><Button onClick={() => setOpen("groups")}>Groups</Button>{addButton}</div>} />
      <Panel>
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Input type="search" aria-label="Search cameras" placeholder="Name or location" value={filters.search} onChange={(e) => change({ search: e.target.value })} className="w-64" />
          <Select aria-label="Filter by group" value={filters.group_id} onChange={(e) => change({ group_id: e.target.value })} className="w-44">
            <option value="">All groups</option>
            {groups.data?.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </Select>
        </div>
        <QueryView query={cameras}>
          {(page) => (
            <>
              {page.items.length ? (
                <Table head={["Camera", "Source", "Status", "Processing", "Last connected", <span key="a" className="sr-only">Actions</span>]}>
                  {page.items.map((camera) => <CameraRow key={camera.id} camera={camera} />)}
                </Table>
              ) : filtering ? (
                <Empty title="No cameras match these filters" />
              ) : (
                <Empty title="No cameras yet">{manage && "Add a webcam, a network camera or a video file."}</Empty>
              )}
              <Pagination page={page.page} pageSize={page.page_size} total={page.total} onChange={(p) => change({ page: p })} />
            </>
          )}
        </QueryView>
      </Panel>
      {open === "add" && <CameraFormDialog onClose={() => setOpen(null)} />}
      {open === "groups" && <GroupsDialog onClose={() => setOpen(null)} />}
    </>
  );
}
