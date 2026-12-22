"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { SeverityLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Panel, QueryView, Status, Table, type Tone } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { SEVERITIES, VERDICTS } from "@/lib/security";
import type { AnomalyCamera, Page, SecurityEvent, Severity } from "@/types/api";

const STATES: Record<AnomalyCamera["state"], { label: string; tone: Tone }> = {
  calibrating: { label: "Calibrating", tone: "info" },
  active: { label: "Active", tone: "ok" },
  off: { label: "Off", tone: "off" },
};
const percent = (share: number) => `${(share * 100).toFixed(1)}%`;

function SettingsDialog({ camera, onClose }: { camera: AnomalyCamera; onClose: () => void }) {
  const [on, setOn] = useState(camera.is_enabled);
  const [rate, setRate] = useState(String(camera.allowed_rate * 100));
  const [severity, setSeverity] = useState<string>(camera.severity);
  const valid = Number(rate) >= 0.1 && Number(rate) <= 20;
  const save = useAction({
    run: () => api(`/analytics/anomalies/${camera.camera_id}`, { method: "PUT", body: { is_enabled: on, allowed_rate: Number(rate) / 100, severity } }),
    refresh: ["anomalies", "audit"],
    success: "Settings saved",
    onSuccess: onClose,
    quiet: true,
  });
  return (
    <Dialog open onClose={onClose} title={`Unusual movement: ${camera.camera_name}`}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) save.mutate();
        }}
      >
        <FormError>{save.error?.message}</FormError>
        <label className="flex items-center gap-2.5">
          <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} className="size-4 accent-info" />
          Report unusual movement
        </label>
        <Field label="Normal movement that may be reported, %" hint="Lower means fewer reports, and only of rarer movement." error={valid ? undefined : "Use 0.1 to 20"}>
          {(p) => <Input {...p} type="number" min={0.1} max={20} step={0.1} value={rate} onChange={(e) => setRate(e.target.value)} />}
        </Field>
        <Field label="Severity" hint="Informational events are only recorded and never open an incident.">
          {(p) => (
            <Select {...p} value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>
              {Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
            </Select>
          )}
        </Field>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!valid || save.isPending}>Save settings</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Cameras({ cameras }: { cameras: AnomalyCamera[] }) {
  const { can, workspace } = useMe();
  const editable = can("zones.manage");
  const [editing, setEditing] = useState<AnomalyCamera | null>(null);
  const [learning, setLearning] = useState<AnomalyCamera | null>(null);
  const calibrate = useAction<AnomalyCamera>({
    run: (camera) => api(`/analytics/anomalies/${camera.camera_id}/calibrate`, { method: "POST", body: {} }),
    refresh: ["anomalies", "audit"],
    success: "Baseline saved",
    onSuccess: () => setLearning(null),
  });
  if (!cameras.length) return <Empty title="No cameras yet" />;
  return (
    <>
      <Table head={["Camera", "Status", "Baseline", "Expected false reports", "Since then", "Severity", ""]}>
        {cameras.map((c) => (
          <tr key={c.camera_id}>
            <Cell className="font-medium">{c.camera_name}</Cell>
            <Cell><Status tone={STATES[c.state].tone}>{STATES[c.state].label}</Status></Cell>
            <Cell>
              {c.calibrated_at ? (
                <>
                  {c.sample_count} tracks
                  <span className="block text-[13px] text-muted">{formatDateTime(c.calibrated_at, workspace.timezone)}, {c.calibrated_by}</span>
                </>
              ) : (
                <span className="tabular-nums">{Math.min(c.collected, c.needed)} of {c.needed} tracks needed</span>
              )}
            </Cell>
            <Cell className="tabular-nums">
              {c.flagged_rate === null ? "Not known yet" : percent(c.flagged_rate)}
              {c.flagged_rate !== null && <span className="block text-[13px] text-muted">of normal movement</span>}
            </Cell>
            <Cell className="tabular-nums">
              {c.calibrated_at ? `${c.reported} of ${c.judged} reported` : ""}
              {c.reviewed_valid + c.reviewed_false > 0 && <span className="block text-[13px] text-muted">People judged {c.reviewed_valid} right, {c.reviewed_false} wrong</span>}
            </Cell>
            <Cell><SeverityLabel value={c.severity} /></Cell>
            <Cell>
              {editable && (
                <div className="flex justify-end gap-2">
                  <Button aria-label={`Set baseline of ${c.camera_name}`} disabled={c.collected < c.needed} onClick={() => setLearning(c)}>{c.calibrated_at ? "New baseline" : "Set baseline"}</Button>
                  <Button aria-label={`Settings of ${c.camera_name}`} onClick={() => setEditing(c)}>Settings</Button>
                </div>
              )}
            </Cell>
          </tr>
        ))}
      </Table>
      {editing && <SettingsDialog camera={editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={!!learning}
        safe
        title="Use the recorded movement as normal?"
        description={`Everything recorded at ${learning?.camera_name} that led to no event counts as normal from now on. Do this after a few ordinary days: the time of day counts only once a whole day is covered. An earlier baseline is replaced.`}
        confirm="Set baseline"
        busy={calibrate.isPending}
        onConfirm={() => learning && calibrate.mutate(learning)}
        onClose={() => setLearning(null)}
      />
    </>
  );
}

export default function AnomaliesPage() {
  const { workspace } = useMe();
  const cameras = useQuery({ queryKey: ["anomalies"], queryFn: () => api<AnomalyCamera[]>("/analytics/anomalies"), refetchInterval: 30_000 });
  const events = useQuery({ queryKey: ["events", "anomalies"], queryFn: () => api<Page<SecurityEvent>>("/events", { query: { type: "anomaly", page_size: 20 } }) });
  return (
    <>
      <title>Unusual Movement · IntelliGuard X</title>
      <PageHeader title="Unusual Movement" description="Compares each track with what is normal at that camera. Unusual only means rare. It says nothing about intentions." />
      <div className="space-y-4">
        <Panel title="Cameras"><QueryView query={cameras}>{(data) => <Cameras cameras={data} />}</QueryView></Panel>
        <Panel title="Recently reported">
          <QueryView query={events}>
            {({ items }) =>
              items.length ? (
                <Table head={["Time", "Camera", "What was unusual", "Rarer than", "Judged", ""]}>
                  {items.map((e) => (
                    <tr key={e.id}>
                      <Cell className="whitespace-nowrap font-mono text-[13px] text-muted">{formatDateTime(e.occurred_at, workspace.timezone)}</Cell>
                      <Cell>{e.camera_name}</Cell>
                      <Cell className="min-w-64">{e.summary}</Cell>
                      <Cell className="tabular-nums">{e.details.score}%</Cell>
                      <Cell>{e.feedback ? VERDICTS[e.feedback.verdict] : "Not yet"}</Cell>
                      <Cell className="text-right">{e.incident_id && <Link href={`/incidents/${e.incident_id}`} className="whitespace-nowrap text-info hover:underline">Open incident</Link>}</Cell>
                    </tr>
                  ))}
                </Table>
              ) : (
                <Empty title="Nothing unusual was reported">Reports start once a camera has a baseline.</Empty>
              )
            }
          </QueryView>
        </Panel>
      </div>
    </>
  );
}
