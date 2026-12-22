"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { SeverityLabel } from "@/components/security";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Cell, Empty, PageHeader, Panel, QueryView, Status, Table } from "@/components/ui/display";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { useActivityRules, useSchedules } from "@/hooks/use-rules";
import { api } from "@/lib/api";
import { ACTIVITIES, isItem, SEVERITIES } from "@/lib/security";
import type { ActivityKind, ActivityRule, Camera } from "@/types/api";

const KINDS = Object.keys(ACTIVITIES) as [ActivityKind, ...ActivityKind[]];
const schema = z
  .object({
    camera_id: z.string(),
    name: z.string().trim().min(1, "Enter a name").max(80, "Use at most 80 characters"),
    kind: z.enum(KINDS),
    seconds: z.string().regex(/^\d*$/, "Use whole seconds"),
    certainty: z.string(),
    classes: z.array(z.string()),
    severity: z.string(),
    schedule: z.string(),
    is_enabled: z.boolean(),
  })
  .superRefine((v, ctx) => {
    const { limit, items } = ACTIVITIES[v.kind];
    const most = v.kind === "item_removed" ? 15 : 86_400;
    if (limit && (Number(v.seconds) < 1 || Number(v.seconds) > most)) ctx.addIssue({ code: "custom", path: ["seconds"], message: `Use 1 to ${most}` });
    if (items && !v.classes.length) ctx.addIssue({ code: "custom", path: ["classes"], message: "Choose at least one type" });
  });
type Values = z.infer<typeof schema>;

function RuleDialog({ rule, cameras, onClose }: { rule?: ActivityRule; cameras: Camera[]; onClose: () => void }) {
  const schedules = useSchedules();
  const { register, handleSubmit, formState, setValue, control } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      camera_id: rule?.camera_id ?? cameras[0]!.id,
      name: rule?.name ?? "",
      kind: rule?.kind ?? "fall",
      seconds: String(rule?.seconds ?? ""),
      certainty: String(rule?.min_confidence ?? 0),
      classes: rule?.classes.filter(isItem) ?? [],
      severity: rule?.severity ?? "high",
      schedule: rule?.schedule_id ?? rule?.schedule_mode ?? "camera",
      is_enabled: rule?.is_enabled ?? true,
    },
  });
  const [kind, cameraId] = useWatch({ control, name: ["kind", "camera_id"] });
  const { errors } = formState;
  const activity = ACTIVITIES[kind];
  const camera = cameras.find((c) => c.id === cameraId);
  const items = [...new Set([...(camera?.detection.classes.filter(isItem) ?? []), ...(rule?.classes.filter(isItem) ?? [])])];
  const save = useAction<Values>({
    run: ({ seconds, certainty, schedule, classes, ...v }) => {
      const own = schedule !== "camera" && schedule !== "always";
      const body = {
        ...v,
        classes: ACTIVITIES[v.kind].items ? classes : ["person"],
        seconds: ACTIVITIES[v.kind].limit ? Number(seconds) : null,
        min_confidence: v.kind === "fall" ? Number(certainty) : 0,
        schedule_mode: own ? "own" : schedule,
        schedule_id: own ? schedule : null,
      };
      return rule ? api(`/activity-rules/${rule.id}`, { method: "PUT", body }) : api("/activity-rules", { method: "POST", body });
    },
    refresh: ["rules", "audit"],
    success: "Activity rule saved",
    onSuccess: onClose,
    quiet: true,
  });
  const missing = !camera?.detection.enabled
    ? "Detection is off for this camera, so the rule reports nothing."
    : activity.items && !items.length
      ? "This camera does not detect bags, laptops or phones. Add these types by editing the camera."
      : !activity.items && !camera.detection.classes.includes("person")
        ? "This camera does not detect people. Add this type by editing the camera."
        : null;
  return (
    <Dialog open onClose={onClose} title={rule ? "Edit activity rule" : "Add activity rule"}>
      <form method="post" noValidate onSubmit={handleSubmit((v) => save.mutate(v))} className="space-y-4">
        <FormError>{save.error?.message}</FormError>
        <Field label="Camera">
          {(p) => (
            <Select {...p} {...register("camera_id")} disabled={!!rule}>
              {cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          )}
        </Field>
        <Field label="Activity" hint={activity.about}>
          {(p) => (
            <Select {...p} {...register("kind", { onChange: (e) => setValue("seconds", String(ACTIVITIES[e.target.value as ActivityKind].seconds ?? "")) })}>
              {KINDS.map((key) => <option key={key} value={key}>{ACTIVITIES[key].label}</option>)}
            </Select>
          )}
        </Field>
        {missing && <p role="status" className="text-[13px] text-medium">{missing}</p>}
        <Field label="Name" error={errors.name?.message}>
          {(p) => <Input {...p} {...register("name")} autoComplete="off" />}
        </Field>
        {activity.limit && (
          <Field label={activity.limit} error={errors.seconds?.message}>
            {(p) => <Input {...p} {...register("seconds")} inputMode="numeric" autoComplete="off" />}
          </Field>
        )}
        {kind === "fall" && (
          <Field label="Report falls that are" hint="Depends on how far and how fast the body went down.">
            {(p) => (
              <Select {...p} {...register("certainty")}>
                <option value="0">Possible: misses fewer falls</option>
                <option value="0.75">Clear: fewer false alarms</option>
              </Select>
            )}
          </Field>
        )}
        {activity.items && items.length > 0 && (
          <fieldset>
            <legend className="mb-1.5 text-[13px] font-medium">Applies to</legend>
            <div className="grid grid-cols-2 gap-2">
              {items.map((name) => (
                <label key={name} className="flex items-center gap-2.5">
                  <input type="checkbox" value={name} {...register("classes")} className="size-4 accent-info" />
                  {name}
                </label>
              ))}
            </div>
            {errors.classes && <p role="alert" className="mt-1.5 text-[13px] text-critical">{errors.classes.message}</p>}
          </fieldset>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Severity">
            {(p) => (
              <Select {...p} {...register("severity")}>
                {Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
              </Select>
            )}
          </Field>
          <Field label="When it applies">
            {(p) => (
              // Remounted once the schedules arrive, so that the current one is selected.
              <Select key={schedules.data ? "ready" : "loading"} {...p} {...register("schedule")}>
                <option value="camera">As set for the camera</option>
                <option value="always">Always</option>
                {schedules.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </Select>
            )}
          </Field>
        </div>
        <label className="flex items-center gap-2.5">
          <input type="checkbox" {...register("is_enabled")} className="size-4 accent-info" />
          Switched on
        </label>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending || (activity.items && !items.length)}>Save rule</Button>
        </div>
      </form>
    </Dialog>
  );
}

function Rules({ rules, cameras }: { rules: ActivityRule[]; cameras: Camera[] }) {
  const { can } = useMe();
  const editable = can("zones.manage") && cameras.length > 0;
  const [open, setOpen] = useState<{ edit?: ActivityRule } | null>(null);
  const [removing, setRemoving] = useState<ActivityRule | null>(null);
  const remove = useAction<ActivityRule>({
    run: (rule) => api(`/activity-rules/${rule.id}`, { method: "DELETE" }),
    refresh: ["rules", "audit"],
    success: `${removing?.name} removed`,
    onSuccess: () => setRemoving(null),
  });
  const add = editable && <Button variant="primary" onClick={() => setOpen({})}>Add activity rule</Button>;
  return (
    <>
      <PageHeader title="Activities" description="Reports what people do and what happens to their belongings, anywhere in the picture. These are observations, not judgements." actions={rules.length ? add : undefined} />
      <Panel>
        {rules.length ? (
          <Table head={["Name", "Activity", "Camera", "Severity", "Status", ""]}>
            {rules.map((rule) => (
              <tr key={rule.id}>
                <Cell className="font-medium">{rule.name}</Cell>
                <Cell>
                  {ACTIVITIES[rule.kind].label}
                  <span className="block text-[13px] text-muted">{[ACTIVITIES[rule.kind].items && rule.classes.join(", "), rule.seconds && `after ${rule.seconds} s`].filter(Boolean).join(", ")}</span>
                </Cell>
                <Cell>{cameras.find((c) => c.id === rule.camera_id)?.name}</Cell>
                <Cell><SeverityLabel value={rule.severity} /></Cell>
                <Cell><Status tone={rule.is_enabled ? "ok" : "off"}>{rule.is_enabled ? "On" : "Off"}</Status></Cell>
                <Cell>
                  {editable && (
                    <div className="flex justify-end gap-2">
                      <Button aria-label={`Edit ${rule.name}`} onClick={() => setOpen({ edit: rule })}>Edit</Button>
                      <Button aria-label={`Remove ${rule.name}`} onClick={() => setRemoving(rule)} className="text-critical">Remove</Button>
                    </div>
                  )}
                </Cell>
              </tr>
            ))}
          </Table>
        ) : (
          <Empty title="No activity rules yet" action={add}>{cameras.length ? "Add a rule to report falls, running, people who do not move, or items left behind." : "Add a camera first."}</Empty>
        )}
      </Panel>
      {open && <RuleDialog rule={open.edit} cameras={cameras} onClose={() => setOpen(null)} />}
      <ConfirmDialog
        open={!!removing}
        title={`Remove ${removing?.name}?`}
        description="It stops reporting at once. Events that it has already reported are kept."
        confirm="Remove rule"
        busy={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </>
  );
}

export default function ActivitiesPage() {
  const rules = useActivityRules();
  const cameras = useAllCameras();
  return (
    <>
      <title>Activities · IntelliGuard X</title>
      <QueryView query={cameras}>
        {({ items }) => <QueryView query={rules}>{(data) => <Rules rules={data} cameras={items} />}</QueryView>}
      </QueryView>
    </>
  );
}
