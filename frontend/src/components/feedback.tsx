"use client";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime, fromLocal, toLocal } from "@/lib/format";
import { EVENT_TYPES, VERDICTS } from "@/lib/security";
import type { SecurityEvent, Verdict } from "@/types/api";

/** People say whether the software was right. This is measured, and never trains anything by itself. */
export function FeedbackButtons({ event }: { event: SecurityEvent }) {
  const { can, workspace } = useMe();
  const judge = useAction<Verdict>({
    run: (verdict) => api(`/events/${event.id}/feedback`, { method: "PUT", body: { verdict } }),
    refresh: ["events", "incidents", "feedback", "anomalies", "audit"],
    success: "Feedback saved",
  });
  const given = event.feedback;
  return (
    <div className="space-y-2">
      {can("incidents.manage") && (
        <div role="group" aria-label="Was this right?" className="flex flex-wrap gap-2">
          {(["valid", "false_positive", "needs_review"] as const).map((verdict) => (
            <Button key={verdict} aria-pressed={given?.verdict === verdict} disabled={judge.isPending} onClick={() => judge.mutate(verdict)} className="text-muted aria-pressed:border-ink aria-pressed:text-ink">
              {VERDICTS[verdict]}
            </Button>
          ))}
        </div>
      )}
      <p className="text-[13px] text-muted">
        {given ? `${VERDICTS[given.verdict]}, says ${given.author_label}, ${formatDateTime(given.created_at, workspace.timezone)}` : "Nobody has judged this event yet."}
      </p>
    </div>
  );
}

/** For something that happened and was not reported. */
export function MissedDialog({ onClose }: { onClose: () => void }) {
  const { workspace } = useMe();
  const cameras = useAllCameras();
  const [camera, setCamera] = useState("");
  const [type, setType] = useState("zone_entry");
  const [when, setWhen] = useState(() => toLocal(new Date(), workspace.timezone));
  const [note, setNote] = useState("");
  const cameraId = camera || cameras.data?.items[0]?.id;
  const save = useAction({
    run: () => api("/feedback/missed", { method: "POST", body: { camera_id: cameraId, event_type: type, occurred_at: fromLocal(when, workspace.timezone), note: note.trim() } }),
    refresh: ["feedback", "audit"],
    success: "Missed event recorded",
    onSuccess: onClose,
    quiet: true,
  });
  return (
    <Dialog open onClose={onClose} title="Report a missed event" description="Something happened and was not reported. This is used to measure how much the software misses.">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (cameraId && when) save.mutate();
        }}
      >
        <FormError>{save.error?.message}</FormError>
        <Field label="Camera">
          {(p) => <Select {...p} value={cameraId ?? ""} onChange={(e) => setCamera(e.target.value)}>{cameras.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>}
        </Field>
        <Field label="What happened">
          {(p) => <Select {...p} value={type} onChange={(e) => setType(e.target.value)}>{Object.entries(EVENT_TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</Select>}
        </Field>
        <Field label="When" hint={workspace.timezone}>
          {(p) => <Input {...p} type="datetime-local" step={1} required value={when} onChange={(e) => setWhen(e.target.value)} />}
        </Field>
        <Field label="Note" hint="Optional">
          {(p) => <Textarea {...p} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!cameraId || save.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  );
}
