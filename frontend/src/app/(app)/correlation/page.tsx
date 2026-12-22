"use client";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { IncidentGraph } from "@/components/incident-graph";
import { SeverityLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { EVENT_TYPES, SCOPES, SEVERITIES } from "@/lib/security";
import type { CorrelationRule, EventType, Incident, IncidentDetail, Page } from "@/types/api";

function RuleDialog({ rule, onClose }: { rule?: CorrelationRule; onClose: () => void }) {
  const [draft, setDraft] = useState<Omit<CorrelationRule, "id">>(
    rule ?? { name: "", event_types: [], scope: "same_object", window_seconds: 300, in_order: false, severity: "high", is_enabled: true },
  );
  const change = (patch: Partial<typeof draft>) => setDraft((d) => ({ ...d, ...patch }));
  const toggle = (type: EventType) => change({ event_types: draft.event_types.includes(type) ? draft.event_types.filter((t) => t !== type) : [...draft.event_types, type] });
  const save = useAction({
    run: () => {
      const { name, event_types, scope, window_seconds, in_order, severity, is_enabled } = draft;
      const body = { name: name.trim(), event_types, scope, window_seconds, in_order, severity, is_enabled };
      return rule ? api(`/correlation-rules/${rule.id}`, { method: "PUT", body }) : api("/correlation-rules", { method: "POST", body });
    },
    refresh: ["correlation-rules", "audit"],
    success: "Correlation rule saved",
    onSuccess: onClose,
    quiet: true,
  });
  const problem = !draft.name.trim()
    ? "Enter a name."
    : draft.event_types.length < 2 || draft.event_types.length > 5
      ? "Choose 2 to 5 types of events."
      : draft.scope === "same_object" && draft.event_types.includes("camera_offline")
        ? "Camera events have no object. Choose the same camera instead."
        : draft.window_seconds < 1 || draft.window_seconds > 86_400
          ? "Use 1 to 86400 seconds."
          : null;
  return (
    <Dialog open onClose={onClose} title={rule ? "Edit correlation rule" : "Add correlation rule"} description="These events together mean more than each of them alone.">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!problem) save.mutate();
        }}
      >
        <FormError>{save.error?.message}</FormError>
        <Field label="Name">{(p) => <Input {...p} value={draft.name} maxLength={80} autoComplete="off" onChange={(e) => change({ name: e.target.value })} />}</Field>
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-medium">Events</legend>
          <div className="grid grid-cols-2 gap-2">
            {(Object.entries(EVENT_TYPES) as [EventType, string][]).map(([type, label]) => {
              const place = draft.event_types.indexOf(type) + 1;
              return (
                <label key={type} className="flex items-center gap-2.5">
                  <input type="checkbox" checked={place > 0} onChange={() => toggle(type)} className="size-4 accent-info" />
                  {label}{draft.in_order && place > 0 && <span className="text-muted">({place})</span>}
                </label>
              );
            })}
          </div>
        </fieldset>
        <label className="flex items-center gap-2.5">
          <input type="checkbox" checked={draft.in_order} onChange={(e) => change({ in_order: e.target.checked })} className="size-4 accent-info" />
          Only in the order in which they were chosen
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Caused by or seen at">
            {(p) => <Select {...p} value={draft.scope} onChange={(e) => change({ scope: e.target.value as CorrelationRule["scope"] })}>{Object.entries(SCOPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</Select>}
          </Field>
          <Field label="Within, seconds">
            {(p) => <Input {...p} type="number" min={1} max={86_400} value={draft.window_seconds || ""} onChange={(e) => change({ window_seconds: Number(e.target.value) })} />}
          </Field>
        </div>
        <Field label="Priority is at least">
          {(p) => (
            <Select {...p} value={draft.severity ?? ""} onChange={(e) => change({ severity: (e.target.value || null) as CorrelationRule["severity"] })}>
              <option value="">Unchanged, only relate the events</option>
              {Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
            </Select>
          )}
        </Field>
        <label className="flex items-center gap-2.5">
          <input type="checkbox" checked={draft.is_enabled} onChange={(e) => change({ is_enabled: e.target.checked })} className="size-4 accent-info" />
          Switched on
        </label>
        {problem && <p role="status" className="text-[13px] text-medium">{problem}</p>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!!problem || save.isPending}>Save rule</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Rules({ rules, onOpen }: { rules: CorrelationRule[]; onOpen: (rule?: CorrelationRule) => void }) {
  const editable = useMe().can("zones.manage");
  const [removing, setRemoving] = useState<CorrelationRule | null>(null);
  const remove = useAction<CorrelationRule>({
    run: (rule) => api(`/correlation-rules/${rule.id}`, { method: "DELETE" }),
    refresh: ["correlation-rules", "audit"],
    success: `${removing?.name} removed`,
    onSuccess: () => setRemoving(null),
  });
  if (!rules.length)
    return <Empty title="No correlation rules yet">Events of the same object, or shortly after each other at one camera, are grouped without any rule. Add one for combinations that matter to you, also across linked cameras.</Empty>;
  return (
    <>
      <Table head={["Name", "Events", "Applies to", "Priority at least", "Status", ""]}>
        {rules.map((rule) => (
          <tr key={rule.id}>
            <Cell className="font-medium">{rule.name}</Cell>
            <Cell className="min-w-56">{rule.event_types.map((t) => EVENT_TYPES[t]).join(rule.in_order ? ", then " : ", ")}</Cell>
            <Cell>{SCOPES[rule.scope]}<span className="block text-[13px] text-muted">within {rule.window_seconds} s</span></Cell>
            <Cell>{rule.severity ? <SeverityLabel value={rule.severity} /> : "Unchanged"}</Cell>
            <Cell><Status tone={rule.is_enabled ? "ok" : "off"}>{rule.is_enabled ? "On" : "Off"}</Status></Cell>
            <Cell>
              {editable && (
                <div className="flex justify-end gap-2">
                  <Button aria-label={`Edit ${rule.name}`} onClick={() => onOpen(rule)}>Edit</Button>
                  <Button aria-label={`Remove ${rule.name}`} onClick={() => setRemoving(rule)} className="text-critical">Remove</Button>
                </div>
              )}
            </Cell>
          </tr>
        ))}
      </Table>
      <ConfirmDialog
        open={!!removing}
        title={`Remove ${removing?.name}?`}
        description="Incidents that it has already influenced stay as they are."
        confirm="Remove rule"
        busy={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </>
  );
}

function Explorer() {
  const router = useRouter();
  const [picked, setPicked] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["incidents", "list", "graph"], queryFn: () => api<Page<Incident>>("/incidents", { query: { page_size: 50 } }) });
  const several = list.data?.items.filter((i) => i.event_count > 1) ?? [];
  const id = picked || several[0]?.id;
  const incident = useQuery({ queryKey: ["incidents", id], queryFn: () => api<IncidentDetail>(`/incidents/${id}`), enabled: !!id });
  return (
    <QueryView query={list}>
      {() =>
        id ? (
          <div className="space-y-4">
            <Panel>
              <div className="flex flex-wrap items-center gap-2 p-3">
                <Select aria-label="Incident" value={id} onChange={(e) => { setPicked(e.target.value); setChosen(null); }} className="max-w-md">
                  {several.map((i) => <option key={i.id} value={i.id}>{i.number}: {i.title}, {i.event_count} events</option>)}
                </Select>
                <Button onClick={() => router.push(`/incidents/${id}`)}>Open incident</Button>
              </div>
            </Panel>
            <QueryView query={incident}>{(data) => <IncidentGraph incidentId={data.id} events={data.events} chosen={chosen ?? data.events[0]?.id ?? null} onChoose={setChosen} />}</QueryView>
          </div>
        ) : (
          <Panel><Empty title="No incident has more than one event yet" /></Panel>
        )
      }
    </QueryView>
  );
}

export default function CorrelationPage() {
  const editable = useMe().can("zones.manage");
  const [open, setOpen] = useState<{ edit?: CorrelationRule } | null>(null);
  const rules = useQuery({ queryKey: ["correlation-rules"], queryFn: () => api<CorrelationRule[]>("/correlation-rules") });
  return (
    <>
      <title>Event Correlation · IntelliGuard X</title>
      <PageHeader title="Event Correlation" description="Which events belong together, and why. The same events always lead to the same result." actions={editable && <Button variant="primary" onClick={() => setOpen({})}>Add correlation rule</Button>} />
      <div className="space-y-4">
        <Panel title="Correlation rules"><QueryView query={rules}>{(data) => <Rules rules={data} onOpen={(edit) => setOpen({ edit })} />}</QueryView></Panel>
        <Explorer />
      </div>
      {open && <RuleDialog rule={open.edit} onClose={() => setOpen(null)} />}
    </>
  );
}
