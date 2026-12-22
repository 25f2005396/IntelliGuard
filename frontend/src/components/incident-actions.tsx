"use client";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Panel } from "@/components/ui/display";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime, fromLocal, toLocal } from "@/lib/format";
import { SEVERITIES } from "@/lib/security";
import type { Incident, IncidentDetail, IncidentStatus, Person, Severity } from "@/types/api";

const refresh = ["incidents", "alerts", "audit"];
const CLOSING = {
  resolved: { button: "Resolve", title: "Resolve this incident?", text: "Its alerts are closed too. It can be reopened later." },
  false_positive: { button: "False positive", title: "Mark as a false positive?", text: "Nothing of concern happened, or the software was wrong. It can be reopened later." },
} as const;

export function StatusActions({ incident }: { incident: Incident }) {
  const { can } = useMe();
  const [closing, setClosing] = useState<keyof typeof CLOSING | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState("");
  const change = useAction<{ status: IncidentStatus; note?: string }>({
    run: (body) => api(`/incidents/${incident.id}/status`, { method: "PATCH", body }),
    refresh,
    onSuccess: () => {
      setClosing(null);
      setNote("");
    },
  });
  const confirm = useAction({
    run: () => api(`/incidents/${incident.id}/confirm`, { method: "POST" }),
    refresh,
    success: "Incident confirmed",
    onSuccess: () => setConfirming(false),
  });
  if (!can("incidents.manage")) return null;
  const closed = incident.status === "resolved" || incident.status === "false_positive";
  const move = (status: IncidentStatus) => change.mutate({ status });
  return (
    <div className="flex flex-wrap gap-2">
      {incident.status === "new" && <Button variant="primary" disabled={change.isPending} onClick={() => move("acknowledged")}>Acknowledge</Button>}
      {closed ? (
        <Button disabled={change.isPending} onClick={() => move("investigating")}>Reopen</Button>
      ) : (
        <>
          {incident.status !== "investigating" && <Button disabled={change.isPending} onClick={() => move("investigating")}>Start investigation</Button>}
          {!incident.confirmed_at && <Button onClick={() => setConfirming(true)}>Confirm incident</Button>}
          <Button onClick={() => setClosing("resolved")}>{CLOSING.resolved.button}</Button>
          <Button onClick={() => setClosing("false_positive")}>{CLOSING.false_positive.button}</Button>
        </>
      )}
      {closing && (
        <Dialog open onClose={() => setClosing(null)} title={CLOSING[closing].title} description={CLOSING[closing].text}>
          <div className="space-y-4">
            <Field label="Note" hint="Optional. It appears in the history of the incident.">
              {(p) => <Textarea {...p} rows={3} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />}
            </Field>
            <div className="flex justify-end gap-2">
              <Button onClick={() => setClosing(null)}>Cancel</Button>
              <Button variant="primary" disabled={change.isPending} onClick={() => change.mutate({ status: closing, note: note.trim() || undefined })}>
                {closing === "resolved" ? "Resolve incident" : "Mark as false positive"}
              </Button>
            </div>
          </div>
        </Dialog>
      )}
      <ConfirmDialog
        open={confirming}
        safe
        title="Confirm as a security incident?"
        description="You state that a real security incident took place. Your name and the time are recorded."
        confirm="Confirm incident"
        busy={confirm.isPending}
        onConfirm={() => confirm.mutate()}
        onClose={() => setConfirming(false)}
      />
    </div>
  );
}

/** A person's decision goes before the calculated priority. */
export function PriorityControl({ incident }: { incident: Incident }) {
  const save = useAction<Severity | null>({
    run: (priority) => api(`/incidents/${incident.id}/priority`, { method: "PUT", body: { priority } }),
    refresh,
    success: "Priority saved",
  });
  if (!useMe().can("incidents.manage")) return null;
  return (
    <div className="space-y-2">
      <Field label="Priority">
        {(p) => (
          <Select {...p} value={incident.priority} disabled={save.isPending} onChange={(e) => save.mutate(e.target.value as Severity)}>
            {Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
          </Select>
        )}
      </Field>
      {incident.priority_set_by && incident.priority_factors.length > 0 && <Button disabled={save.isPending} onClick={() => save.mutate(null)}>Use calculated priority</Button>}
    </div>
  );
}

export function OpenIncidentDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const { can, workspace } = useMe();
  const cameras = useAllCameras(can("cameras.view"));
  const [draft, setDraft] = useState(() => ({ title: "", description: "", priority: "medium", camera_id: "", occurred_at: toLocal(new Date(), workspace.timezone) }));
  const change = (patch: Partial<typeof draft>) => setDraft((d) => ({ ...d, ...patch }));
  const save = useAction<void, IncidentDetail>({
    run: () => api("/incidents", { method: "POST", body: { ...draft, title: draft.title.trim(), camera_id: draft.camera_id || null, occurred_at: fromLocal(draft.occurred_at, workspace.timezone) } }),
    refresh,
    onSuccess: ({ id }) => onCreated(id),
    quiet: true,
  });
  return (
    <Dialog open onClose={onClose} title="Open an incident" description="For something that people noticed and the software did not.">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <FormError>{save.error?.message}</FormError>
        <Field label="Title">{(p) => <Input {...p} required maxLength={200} autoComplete="off" value={draft.title} onChange={(e) => change({ title: e.target.value })} />}</Field>
        <Field label="Description" hint="Optional">{(p) => <Textarea {...p} rows={3} maxLength={4000} value={draft.description} onChange={(e) => change({ description: e.target.value })} />}</Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Priority">
            {(p) => <Select {...p} value={draft.priority} onChange={(e) => change({ priority: e.target.value })}>{Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}</Select>}
          </Field>
          <Field label="Camera">
            {(p) => (
              <Select {...p} value={draft.camera_id} onChange={(e) => change({ camera_id: e.target.value })}>
                <option value="">None</option>
                {cameras.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </Select>
            )}
          </Field>
        </div>
        <Field label="When it happened" hint={workspace.timezone}>
          {(p) => <Input {...p} type="datetime-local" step={1} required value={draft.occurred_at} onChange={(e) => change({ occurred_at: e.target.value })} />}
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!draft.title.trim() || save.isPending}>Open incident</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function Handling({ incident }: { incident: IncidentDetail }) {
  const { can, user, workspace } = useMe();
  const manage = can("incidents.manage");
  const [note, setNote] = useState("");
  const people = useQuery({ queryKey: ["assignees"], queryFn: () => api<Person[]>("/incidents/assignees"), enabled: manage });
  const assign = useAction<string | null>({
    run: (assignee_id) => api(`/incidents/${incident.id}/assignee`, { method: "PUT", body: { assignee_id } }),
    refresh,
  });
  const addNote = useAction({
    run: () => api(`/incidents/${incident.id}/notes`, { method: "POST", body: { text: note } }),
    refresh,
    onSuccess: () => setNote(""),
    quiet: true,
  });
  const keep = useAction<boolean>({
    run: (value) => api(`/incidents/${incident.id}/keep-evidence`, { method: "PUT", body: { keep: value } }),
    refresh,
  });
  // The person may have lost the right to handle incidents since.
  const options = people.data && incident.assignee && !people.data.some((p) => p.id === incident.assignee!.id) ? [incident.assignee, ...people.data] : people.data;
  return (
    <>
      <Panel title="Handling">
        <div className="space-y-4 p-4">
          <PriorityControl key={incident.priority} incident={incident} />
          {manage ? (
            <div className="space-y-2">
              <Field label="Assigned to">
                {(p) => (
                  <Select {...p} value={incident.assignee?.id ?? ""} disabled={!options || assign.isPending} onChange={(e) => assign.mutate(e.target.value || null)}>
                    <option value="">Nobody</option>
                    {options?.map((person) => <option key={person.id} value={person.id}>{person.full_name}</option>)}
                  </Select>
                )}
              </Field>
              {incident.assignee?.id !== user.id && <Button disabled={assign.isPending} onClick={() => assign.mutate(user.id)}>Assign to me</Button>}
            </div>
          ) : (
            <p>Assigned to {incident.assignee?.full_name ?? "nobody"}</p>
          )}
          {can("evidence.manage") && (
            <label className="flex items-start gap-2.5">
              <input type="checkbox" checked={incident.keep_evidence} disabled={keep.isPending} onChange={(e) => keep.mutate(e.target.checked)} className="mt-0.5 size-4 accent-info" />
              <span>
                Keep evidence
                <span className="block text-[13px] text-muted">Exempts it from automatic removal.</span>
              </span>
            </label>
          )}
        </div>
      </Panel>
      <Panel title="History">
        {manage && (
          <form
            className="space-y-2 border-b border-line p-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (note.trim()) addNote.mutate();
            }}
          >
            <FormError>{addNote.error?.message}</FormError>
            <Textarea aria-label="New note" placeholder="Write a note" rows={2} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
            <Button type="submit" disabled={!note.trim() || addNote.isPending}>Add note</Button>
          </form>
        )}
        <ol className="divide-y divide-line">
          {[...incident.activity].reverse().map((entry) => (
            <li key={entry.id} className="px-4 py-2.5">
              <p className="whitespace-pre-wrap break-words">{entry.text}</p>
              <p className="text-[13px] text-muted">{entry.author_label}, {formatDateTime(entry.created_at, workspace.timezone)}</p>
            </li>
          ))}
          <li className="px-4 py-2.5">
            <p>{incident.opened_by ? `Opened by ${incident.opened_by}` : "Opened automatically"}</p>
            <p className="text-[13px] text-muted">{formatDateTime(incident.first_event_at, workspace.timezone)}</p>
          </li>
        </ol>
      </Panel>
    </>
  );
}
