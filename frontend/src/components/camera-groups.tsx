"use client";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { QueryView } from "@/components/ui/display";
import { FormError, Input } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useCameraGroups } from "@/hooks/use-cameras";
import { api } from "@/lib/api";
import type { CameraGroup } from "@/types/api";

function GroupRow({ group }: { group: CameraGroup }) {
  const [name, setName] = useState(group.name);
  const refresh = ["cameras", "audit"];
  const rename = useAction({ run: () => api(`/camera-groups/${group.id}`, { method: "PUT", body: { name } }), refresh, success: "Group renamed" });
  const remove = useAction({ run: () => api(`/camera-groups/${group.id}`, { method: "DELETE" }), refresh, success: "Group removed" });
  return (
    <li className="flex gap-2">
      <Input aria-label={`Name of ${group.name}`} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
      <Button className="h-9" disabled={!name.trim() || name === group.name || rename.isPending} onClick={() => rename.mutate()}>Rename</Button>
      <Button className="h-9" disabled={remove.isPending} onClick={() => remove.mutate()} aria-label={`Remove group ${group.name}`}>Remove</Button>
    </li>
  );
}

export function GroupsDialog({ onClose }: { onClose: () => void }) {
  const groups = useCameraGroups();
  const [name, setName] = useState("");
  const add = useAction({
    run: () => api("/camera-groups", { method: "POST", body: { name } }),
    refresh: ["cameras", "audit"],
    onSuccess: () => setName(""),
    quiet: true,
  });
  return (
    <Dialog open onClose={onClose} title="Camera groups" description="Removing a group keeps its cameras.">
      <div className="space-y-4">
        <QueryView query={groups} rows={2}>
          {(items) => (items.length ? <ul className="space-y-2">{items.map((g) => <GroupRow key={`${g.id}${g.name}`} group={g} />)}</ul> : <p className="text-muted">No groups yet.</p>)}
        </QueryView>
        <form
          className="space-y-2 border-t border-line pt-4"
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <FormError>{add.error?.message}</FormError>
          <div className="flex gap-2">
            <Input aria-label="New group name" placeholder="New group" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
            <Button type="submit" variant="primary" className="h-9" disabled={!name.trim() || add.isPending}>Add group</Button>
          </div>
        </form>
      </div>
    </Dialog>
  );
}
