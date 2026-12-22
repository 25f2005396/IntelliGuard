"use client";
import { useState } from "react";
import { CameraFormDialog } from "@/components/camera-form";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import type { Camera } from "@/types/api";

export function PowerButton({ camera }: { camera: Camera }) {
  const { can } = useMe();
  const power = useAction({
    run: () => api(`/cameras/${camera.id}/${camera.is_enabled ? "disconnect" : "connect"}`, { method: "POST" }),
    refresh: ["cameras", "audit"],
  });
  if (!can("cameras.control")) return null;
  return (
    <Button disabled={power.isPending} onClick={() => power.mutate()} aria-label={`${camera.is_enabled ? "Stop" : "Start"} ${camera.name}`}>
      {camera.is_enabled ? "Stop" : "Start"}
    </Button>
  );
}

export function EditAndRemove({ camera, onRemoved }: { camera: Camera; onRemoved?: () => void }) {
  const { can } = useMe();
  const [open, setOpen] = useState<"edit" | "remove" | null>(null);
  const remove = useAction({
    run: () => api(`/cameras/${camera.id}`, { method: "DELETE" }),
    success: `${camera.name} removed`,
    refresh: onRemoved ? ["audit"] : ["cameras", "audit"],
    onSuccess: () => {
      setOpen(null);
      onRemoved?.();
    },
  });
  if (!can("cameras.manage")) return null;
  return (
    <>
      <Button onClick={() => setOpen("edit")} aria-label={`Edit ${camera.name}`}>Edit</Button>
      <Button onClick={() => setOpen("remove")} aria-label={`Remove ${camera.name}`} className="text-critical">Remove</Button>
      {open === "edit" && <CameraFormDialog camera={camera} onClose={() => setOpen(null)} />}
      <ConfirmDialog
        open={open === "remove"}
        title={`Remove ${camera.name}?`}
        description={`This deletes the camera with its zones, boundaries and history${camera.source_type === "video" ? ", and the uploaded video" : ""}. Recorded incidents and evidence are kept. It cannot be undone.`}
        confirm="Remove camera"
        busy={remove.isPending}
        onConfirm={() => remove.mutate()}
        onClose={() => setOpen(null)}
      />
    </>
  );
}
