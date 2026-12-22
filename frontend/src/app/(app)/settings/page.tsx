"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { PageHeader, Panel, QueryView } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useMe } from "@/hooks/use-me";
import { api } from "@/lib/api";
import { EVENT_TYPES, SEVERITIES } from "@/lib/security";
import type { DetectionModel, EventType, Severity, Workspace } from "@/types/api";

type Faces = { face_recognition: boolean; face_threshold: number };
const schema = z.object({
  organization_name: z.string().trim().min(1, "Enter a name").max(80, "Use at most 80 characters"),
  timezone: z.string(),
});

function SettingsForm({ initial, timezones, editable }: { initial: Workspace; timezones: string[]; editable: boolean }) {
  const { register, handleSubmit, formState, reset } = useForm({ resolver: zodResolver(schema), defaultValues: initial });
  const save = useAction<Workspace, Workspace>({
    run: (body) => api("/settings", { method: "PATCH", body }),
    refresh: ["settings", "me", "audit"],
    success: "Settings saved",
    onSuccess: (saved) => reset(saved),
    quiet: true,
  });
  return (
    <form method="post" onSubmit={handleSubmit((v) => save.mutate(v))} noValidate>
      <fieldset disabled={!editable} className="max-w-md space-y-4 p-4">
        <FormError>{save.error?.message}</FormError>
        <Field label="Organization name" hint="Shown at the top of every page." error={formState.errors.organization_name?.message}>
          {(p) => <Input {...p} {...register("organization_name")} />}
        </Field>
        <Field label="Timezone" hint="Used for every time shown and for schedules.">
          {(p) => (
            <Select {...p} {...register("timezone")}>
              {timezones.map((zone) => (
                <option key={zone}>{zone}</option>
              ))}
            </Select>
          )}
        </Field>
        {editable && (
          <Button type="submit" variant="primary" disabled={!formState.isDirty || save.isPending}>
            Save settings
          </Button>
        )}
      </fieldset>
    </form>
  );
}

function ModelForm({ setting, hint, current, models, editable }: { setting: "detection_model" | "pose_model"; hint: string; current: string; models: DetectionModel[]; editable: boolean }) {
  const [name, setName] = useState(current);
  const save = useAction({
    run: () => api("/settings", { method: "PATCH", body: { [setting]: name } }),
    refresh: ["settings", "audit"],
    success: "Model changed",
    quiet: true,
  });
  return (
    <form
      className="max-w-md space-y-4 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <FormError>{save.error?.message}</FormError>
      <fieldset disabled={!editable} className="space-y-3">
        <legend className="mb-3 text-[13px] text-muted">{hint}</legend>
        {models.map((model) => (
          <label key={model.name} className="flex items-start gap-2.5">
            <input type="radio" name={setting} value={model.name} checked={name === model.name} disabled={!model.installed} onChange={() => setName(model.name)} className="mt-0.5 size-4 accent-info" />
            <span>
              {model.name}
              <span className="block text-[13px] text-muted">{model.description}{!model.installed && ". Not installed"}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {editable && <Button type="submit" variant="primary" disabled={name === current || save.isPending}>Change model</Button>}
    </form>
  );
}

function FacesForm({ initial, models, editable }: { initial: Faces; models: DetectionModel[]; editable: boolean }) {
  const [on, setOn] = useState(initial.face_recognition);
  const [threshold, setThreshold] = useState(String(Math.round(initial.face_threshold * 100)));
  const save = useAction({
    run: () => api("/settings", { method: "PATCH", body: { face_recognition: on, face_threshold: Number(threshold) / 100 } }),
    refresh: ["settings", "audit"],
    success: "Settings saved",
    quiet: true,
  });
  const missing = models.some((m) => !m.installed);
  const valid = Number(threshold) >= 35 && Number(threshold) <= 90;
  const changed = on !== initial.face_recognition || Number(threshold) !== Math.round(initial.face_threshold * 100);
  return (
    <form
      className="max-w-md space-y-4 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) save.mutate();
      }}
    >
      <p className="text-[13px] text-muted">
        Compares faces with people who were enrolled with their consent. It is optional, and nothing else depends on it. Faces of others are not stored, and matches are suggestions that never raise an alert.
      </p>
      <FormError>{save.error?.message}</FormError>
      <fieldset disabled={!editable} className="space-y-4">
        <label className="flex items-center gap-2.5">
          <input type="checkbox" checked={on} disabled={missing && !on} onChange={(e) => setOn(e.target.checked)} className="size-4 accent-info" />
          Recognise enrolled people{missing && ". The face models are not installed"}
        </label>
        <Field label="Minimum similarity, %" hint="Higher means fewer wrong names, but more misses." error={valid ? undefined : "Use 35 to 90"}>
          {(p) => <Input {...p} value={threshold} onChange={(e) => setThreshold(e.target.value)} type="number" min={35} max={90} />}
        </Field>
        {editable && <Button type="submit" variant="primary" disabled={!changed || save.isPending}>Save face settings</Button>}
      </fieldset>
    </form>
  );
}

const seconds = (from: number, to: number) => z.coerce.number<string | number>().int().min(from, `Use ${from} to ${to}`).max(to, `Use ${from} to ${to}`);
const recording = z.object({ evidence_before_seconds: seconds(0, 15), evidence_after_seconds: seconds(1, 30), incident_window_seconds: seconds(10, 3600), repeat_window_seconds: seconds(0, 3600), offline_after_seconds: seconds(10, 3600) });
type Recording = z.output<typeof recording>;

function RecordingForm({ initial, editable }: { initial: Recording; editable: boolean }) {
  const { register, handleSubmit, formState, reset } = useForm<z.input<typeof recording>, unknown, Recording>({ resolver: zodResolver(recording), defaultValues: initial });
  const save = useAction<Recording, Recording>({
    run: (body) => api("/settings", { method: "PATCH", body }),
    refresh: ["settings", "audit"],
    success: "Settings saved",
    onSuccess: (saved) => reset(saved),
    quiet: true,
  });
  const { errors } = formState;
  return (
    <form method="post" onSubmit={handleSubmit((v) => save.mutate(v))} noValidate>
      <fieldset disabled={!editable} className="max-w-md space-y-4 p-4">
        <FormError>{save.error?.message}</FormError>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Seconds before an event" error={errors.evidence_before_seconds?.message}>
            {(p) => <Input {...p} {...register("evidence_before_seconds")} type="number" min={0} max={15} />}
          </Field>
          <Field label="Seconds after an event" error={errors.evidence_after_seconds?.message}>
            {(p) => <Input {...p} {...register("evidence_after_seconds")} type="number" min={1} max={30} />}
          </Field>
        </div>
        <Field label="Group events within, seconds" hint="Events of one camera that are this close together belong to one incident." error={errors.incident_window_seconds?.message}>
          {(p) => <Input {...p} {...register("incident_window_seconds")} type="number" min={10} max={3600} />}
        </Field>
        <Field label="Count as a repeat within, seconds" hint="The same object and rule again within this time adds nothing new." error={errors.repeat_window_seconds?.message}>
          {(p) => <Input {...p} {...register("repeat_window_seconds")} type="number" min={0} max={3600} />}
        </Field>
        <Field label="Report unreachable cameras after, seconds" error={errors.offline_after_seconds?.message}>
          {(p) => <Input {...p} {...register("offline_after_seconds")} type="number" min={10} max={3600} />}
        </Field>
        {editable && <Button type="submit" variant="primary" disabled={!formState.isDirty || save.isPending}>Save evidence settings</Button>}
      </fieldset>
    </form>
  );
}

type Priorities = { type_weights: Partial<Record<EventType, number>>; offline_severity: Severity };

function PriorityForm({ initial, editable }: { initial: Priorities; editable: boolean }) {
  const [weights, setWeights] = useState(initial.type_weights);
  const [offline, setOffline] = useState(initial.offline_severity);
  const save = useAction({
    run: () => api("/settings", { method: "PATCH", body: { type_weights: Object.fromEntries(Object.entries(weights).filter(([, points]) => points)), offline_severity: offline } }),
    refresh: ["settings", "audit"],
    success: "Priorities saved",
    quiet: true,
  });
  const wrong = Object.values(weights).some((points) => Math.abs(points ?? 0) > 40 || !Number.isInteger(points ?? 0));
  return (
    <form
      className="max-w-md space-y-4 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!wrong) save.mutate();
      }}
    >
      <p className="text-[13px] text-muted">
        The severity of a rule gives 20 points for low, 40 for medium, 60 for high and 80 for critical. Here you can add or take away points for a type of event. This applies to new events.
      </p>
      <FormError>{save.error?.message}</FormError>
      <fieldset disabled={!editable} className="space-y-4">
        <div className="grid grid-cols-[1fr_6rem] items-center gap-x-4 gap-y-2">
          {(Object.entries(EVENT_TYPES) as [EventType, string][]).map(([type, label]) => (
            <label key={type} className="contents">
              <span>{label}</span>
              <Input type="number" min={-40} max={40} step={1} value={weights[type] ?? 0} onChange={(e) => setWeights((w) => ({ ...w, [type]: Number(e.target.value) }))} />
            </label>
          ))}
        </div>
        {wrong && <p role="alert" className="text-[13px] text-critical">Use whole numbers from -40 to 40.</p>}
        <Field label="Severity of an unreachable camera">
          {(p) => (
            <Select {...p} value={offline} onChange={(e) => setOffline(e.target.value as Severity)}>
              {Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
            </Select>
          )}
        </Field>
        {editable && <Button type="submit" variant="primary" disabled={wrong || save.isPending}>Save priorities</Button>}
      </fieldset>
    </form>
  );
}

export default function SettingsPage() {
  const { can } = useMe();
  const editable = can("settings.manage");
  const query = useQuery({
    queryKey: ["settings"],
    queryFn: async () => {
      const [{ detection_model, pose_model, face_recognition, face_threshold, organization_name, timezone, type_weights, offline_severity, ...recording }, timezones, models] = await Promise.all([
        api<Workspace & Recording & Faces & Priorities & { detection_model: string; pose_model: string }>("/settings"),
        api<string[]>("/settings/timezones"),
        api<DetectionModel[]>("/models"),
      ]);
      return { settings: { organization_name, timezone }, recording, detection_model, pose_model, faces: { face_recognition, face_threshold }, priorities: { type_weights, offline_severity }, timezones, models };
    },
  });
  return (
    <>
      <title>System Settings · IntelliGuard X</title>
      <PageHeader title="System Settings" description={editable ? undefined : "Your role can view these settings but not change them."} />
      <QueryView query={query}>
        {(data) => (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Panel title="Organization">
              <SettingsForm initial={data.settings} timezones={data.timezones} editable={editable} />
            </Panel>
            <Panel title="Evidence and incidents">
              <RecordingForm initial={data.recording} editable={editable} />
            </Panel>
            <Panel title="Priorities">
              <PriorityForm key={JSON.stringify(data.priorities)} initial={data.priorities} editable={editable} />
            </Panel>
            <Panel title="Detection model">
              <ModelForm key={data.detection_model} current={data.detection_model} models={data.models.filter((m) => m.task === "detection")} editable={editable} setting="detection_model" hint="Used for all cameras. After a change, detection pauses for about half a minute while the model loads." />
            </Panel>
            <Panel title="Pose model">
              <ModelForm key={data.pose_model} current={data.pose_model} models={data.models.filter((m) => m.task === "pose")} editable={editable} setting="pose_model" hint="Estimates body joints, for cameras where this is switched on or needed by a rule." />
            </Panel>
            <Panel title="Face recognition">
              <FacesForm key={JSON.stringify(data.faces)} initial={data.faces} models={data.models.filter((m) => m.task === "faces")} editable={editable} />
            </Panel>
          </div>
        )}
      </QueryView>
    </>
  );
}
