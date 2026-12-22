"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import type { Draft } from "@/components/shape-canvas";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useSchedules } from "@/hooks/use-rules";
import { api, ApiError } from "@/lib/api";
import { SEVERITIES } from "@/lib/security";
import { LINE, RECTANGLE, shapeProblem } from "@/lib/shapes";
import type { Boundary, Camera, Point, Zone } from "@/types/api";

const schema = z
  .object({
    name: z.string().trim().min(1, "Enter a name").max(80, "Use at most 80 characters"),
    kind: z.enum(["restricted", "monitored"]),
    limit: z.string().regex(/^\d*$/, "Use whole seconds"),
    classes: z.array(z.string()).min(1, "Choose at least one type"),
    severity: z.string(),
    importance: z.enum(["low", "normal", "high"]),
    schedule: z.string(),
    is_enabled: z.boolean(),
  })
  .superRefine((v, ctx) => {
    if (v.kind === "monitored" && !Number(v.limit)) ctx.addIssue({ code: "custom", path: ["limit"], message: "A monitored zone needs a time limit" });
    if (Number(v.limit) > 86_400) ctx.addIssue({ code: "custom", path: ["limit"], message: "Use at most 86400, which is one day" });
  });
type Values = z.infer<typeof schema>;

/** Settings of the zone or boundary that is being drawn on the picture next to it. */
export function RuleForm({ camera, rule, draft, onDraft, onClose }: {
  camera: Camera;
  rule?: Zone | Boundary;
  draft: Draft;
  onDraft: (change: Partial<Draft>) => void;
  onClose: () => void;
}) {
  const isZone = draft.kind === "zone";
  const what = isZone ? "zone" : "boundary";
  const schedules = useSchedules();
  const { register, handleSubmit, formState, setError, control } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: rule?.name ?? "",
      kind: rule && "kind" in rule ? rule.kind : "restricted",
      limit: rule && "kind" in rule && rule.dwell_seconds ? String(rule.dwell_seconds) : "",
      classes: rule?.classes ?? (camera.detection.classes.includes("person") ? ["person"] : camera.detection.classes),
      severity: rule?.severity ?? "medium",
      importance: rule && "kind" in rule ? rule.importance : "normal",
      schedule: rule?.schedule_id ?? rule?.schedule_mode ?? "camera",
      is_enabled: rule?.is_enabled ?? true,
    },
  });
  const kind = useWatch({ control, name: "kind" });
  const { errors } = formState;
  const problem = shapeProblem(draft.kind, draft.points);

  const save = useAction<Values>({
    run: ({ name, classes, severity, is_enabled, ...v }) => {
      const own = v.schedule !== "camera" && v.schedule !== "always";
      const body = {
        camera_id: camera.id, name, classes, severity, is_enabled,
        schedule_mode: own ? "own" : v.schedule,
        schedule_id: own ? v.schedule : null,
        ...(isZone
          ? { kind: v.kind, polygon: draft.points, dwell_seconds: Number(v.limit) || null, importance: v.importance }
          : { line: draft.points, direction: draft.direction }),
      };
      const path = isZone ? "/zones" : "/boundaries";
      return rule ? api(`${path}/${rule.id}`, { method: "PUT", body }) : api(path, { method: "POST", body });
    },
    refresh: ["rules", "audit"],
    success: isZone ? "Zone saved" : "Boundary saved",
    onSuccess: onClose,
    quiet: true,
  });
  const showErrors = (error: Error) => {
    if (error instanceof ApiError && error.fieldErrors.some((e) => e.field === "name")) setError("name", { message: error.message });
  };
  // The types that the camera looks for, and any that were chosen before that changed.
  const types = [...new Set([...camera.detection.classes, ...(rule?.classes ?? [])])];

  return (
    <form method="post" noValidate onSubmit={handleSubmit((v) => !problem && save.mutate(v, { onError: showErrors }))} className="space-y-4 p-4">
      <FormError>{errors.name ? null : save.error?.message}</FormError>
      <div className="space-y-2">
        <p className="text-[13px] text-muted">
          {isZone
            ? "Click the picture to add corners and drag them into place. A person is inside when their feet are."
            : "Click the picture to mark both ends, and drag them into place. A person has crossed when their feet have."}{" "}
          With the keyboard, use the arrow keys on a point{isZone && " and Delete to remove it"}.
        </p>
        <div className="flex flex-wrap gap-2">
          {!draft.points.length && <Button onClick={() => onDraft({ points: isZone ? RECTANGLE : LINE })}>{isZone ? "Start with a rectangle" : "Start with a line"}</Button>}
          {draft.points.length > 0 && <Button onClick={() => onDraft({ points: [] as Point[] })}>Draw again</Button>}
          {!isZone && draft.direction !== "both" && (
            <Button onClick={() => onDraft({ direction: draft.direction === "forward" ? "backward" : "forward" })}>Turn arrow around</Button>
          )}
        </div>
      </div>
      <Field label="Name" error={errors.name?.message}>
        {(p) => <Input {...p} {...register("name")} autoComplete="off" />}
      </Field>
      {isZone ? (
        <>
          <Field label="Purpose">
            {(p) => (
              <Select {...p} {...register("kind")}>
                <option value="restricted">Restricted: report everyone who enters</option>
                <option value="monitored">Monitored: report only long stays</option>
              </Select>
            )}
          </Field>
          <Field label="Report stays longer than, seconds" hint={kind === "restricted" ? "Optional. Leave empty to report entries only." : undefined} error={errors.limit?.message}>
            {(p) => <Input {...p} {...register("limit")} inputMode="numeric" autoComplete="off" />}
          </Field>
        </>
      ) : (
        <Field label="Report crossings">
          {(p) => (
            <Select {...p} value={draft.direction === "both" ? "both" : "one"} onChange={(e) => onDraft({ direction: e.target.value === "both" ? "both" : "forward" })}>
              <option value="both">In both directions</option>
              <option value="one">Only where the arrow points</option>
            </Select>
          )}
        </Field>
      )}
      <fieldset>
        <legend className="mb-1.5 text-[13px] font-medium">Applies to</legend>
        <div className="grid grid-cols-2 gap-2">
          {types.map((name) => (
            <label key={name} className="flex items-center gap-2.5">
              <input type="checkbox" value={name} {...register("classes")} className="size-4 accent-info" />
              {name}
            </label>
          ))}
        </div>
        {errors.classes ? (
          <p role="alert" className="mt-1.5 text-[13px] text-critical">{errors.classes.message}</p>
        ) : (
          <p className="mt-1.5 text-[13px] text-muted">These are the types that this camera detects.</p>
        )}
      </fieldset>
      <Field label="Severity" hint="The basis for the priority of the incident. Informational events are only recorded.">
        {(p) => (
          <Select {...p} {...register("severity")}>
            {Object.entries(SEVERITIES).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
          </Select>
        )}
      </Field>
      {isZone && (
        <Field label="Importance of this place" hint="Raises or lowers the priority of incidents here by 10 of 100 points.">
          {(p) => (
            <Select {...p} {...register("importance")}>
              <option value="low">Low</option>
              <option value="normal">Normal</option>
              <option value="high">High</option>
            </Select>
          )}
        </Field>
      )}
      <Field label="When it applies">
        {(p) => (
          // Remounted once the schedules arrive, so that the current one is selected.
          <Select key={schedules.data ? "ready" : "loading"} {...p} {...register("schedule")}>
            <option value="camera">
              As set for the camera{camera.schedule_id ? `: ${schedules.data?.find((s) => s.id === camera.schedule_id)?.name ?? "schedule"}` : ": always"}
            </option>
            <option value="always">Always</option>
            {schedules.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select>
        )}
      </Field>
      <label className="flex items-center gap-2.5">
        <input type="checkbox" {...register("is_enabled")} className="size-4 accent-info" />
        Switched on
      </label>
      {problem && <p role="status" className="text-[13px] text-medium">{problem}</p>}
      <div className="flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="primary" disabled={save.isPending || !!problem}>Save {what}</Button>
      </div>
    </form>
  );
}
