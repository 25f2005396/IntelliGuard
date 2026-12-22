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
import type { DetectionModel, Workspace } from "@/types/api";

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

function ModelForm({ current, models, editable }: { current: string; models: DetectionModel[]; editable: boolean }) {
  const [name, setName] = useState(current);
  const save = useAction({
    run: () => api("/settings", { method: "PATCH", body: { detection_model: name } }),
    refresh: ["settings", "audit"],
    success: "Detection model changed",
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
        <legend className="mb-3 text-[13px] text-muted">Used for all cameras. After a change, detection pauses for about half a minute while the model loads.</legend>
        {models.map((model) => (
          <label key={model.name} className="flex items-start gap-2.5">
            <input type="radio" name="model" value={model.name} checked={name === model.name} disabled={!model.installed} onChange={() => setName(model.name)} className="mt-0.5 size-4 accent-info" />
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

const seconds = (from: number, to: number) => z.coerce.number<string | number>().int().min(from, `Use ${from} to ${to}`).max(to, `Use ${from} to ${to}`);
const recording = z.object({ evidence_before_seconds: seconds(0, 15), evidence_after_seconds: seconds(1, 30), incident_window_seconds: seconds(10, 3600) });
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
        {editable && <Button type="submit" variant="primary" disabled={!formState.isDirty || save.isPending}>Save evidence settings</Button>}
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
      const [{ detection_model, organization_name, timezone, ...recording }, timezones, models] = await Promise.all([
        api<Workspace & Recording & { detection_model: string }>("/settings"),
        api<string[]>("/settings/timezones"),
        api<DetectionModel[]>("/models"),
      ]);
      return { settings: { organization_name, timezone }, recording, detection_model, timezones, models };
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
            <Panel title="Detection model">
              <ModelForm key={data.detection_model} current={data.detection_model} models={data.models} editable={editable} />
            </Panel>
          </div>
        )}
      </QueryView>
    </>
  );
}
