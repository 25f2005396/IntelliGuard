"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, FormError, Input, Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useCameraGroups } from "@/hooks/use-cameras";
import { useSchedules } from "@/hooks/use-rules";
import { api, ApiError, uploadVideo } from "@/lib/api";
import { CLASSES, describeError, describeSource } from "@/lib/camera";
import { formatBytes } from "@/lib/format";
import type { Camera, CameraSource, CameraTest, Video } from "@/types/api";

const schema = z
  .object({
    name: z.string().trim().min(1, "Enter a name").max(80, "Use at most 80 characters"),
    location: z.string().trim().max(120, "Use at most 120 characters"),
    group_id: z.string(),
    schedule_id: z.string(),
    max_width: z.string(),
    target_fps: z.coerce.number<string | number>().int().min(1, "Use 1 to 30").max(30, "Use 1 to 30"),
    detect: z.boolean(),
    detect_fps: z.coerce.number<string | number>().int().min(1, "Use 1 to 30").max(30, "Use 1 to 30"),
    confidence: z.coerce.number<string | number>().min(15, "Use 15 to 95").max(95, "Use 15 to 95"),
    classes: z.array(z.string()),
    pose: z.boolean(),
    faces: z.boolean(),
    kind: z.enum(["keep", "webcam", "network", "video"]),
    index: z.coerce.number<string | number>().int().min(0, "Use 0 to 15").max(15, "Use 0 to 15"),
    url: z.string().trim(),
    username: z.string(),
    password: z.string(),
    video_id: z.string(),
    loop: z.boolean(),
  })
  .superRefine((v, ctx) => {
    if (v.kind === "network" && !/^(rtsps?|https?):\/\/\S+$/i.test(v.url))
      ctx.addIssue({ code: "custom", path: ["url"], message: "Enter an address such as rtsp://192.168.1.20:554/stream1" });
    if (v.detect && !v.classes.length)
      ctx.addIssue({ code: "custom", path: ["classes"], message: "Choose at least one type" });
    if (v.kind === "video" && !v.video_id)
      ctx.addIssue({ code: "custom", path: ["video_id"], message: "Upload a video" });
  });
type Input_ = z.input<typeof schema>;
type Values = z.output<typeof schema>;

function toSource(v: Values): CameraSource | undefined {
  switch (v.kind) {
    case "webcam":
      return { kind: "webcam", index: v.index };
    case "network":
      return { kind: "network", url: v.url, username: v.username || undefined, password: v.password || undefined };
    case "video":
      return { kind: "video", video_id: v.video_id, loop: v.loop };
    case "keep":
      return undefined;
  }
}

function VideoUpload({ onUploaded, onBusy, ...props }: {
  id: string;
  "aria-invalid": boolean;
  "aria-describedby": string | undefined;
  onUploaded: (video: Video) => void;
  onBusy: (busy: boolean) => void;
}) {
  const [progress, setProgress] = useState<number | null>(null);
  const [result, setResult] = useState<{ video?: Video; error?: string }>({});
  const abort = useRef<AbortController>(undefined);
  useEffect(() => () => abort.current?.abort(), []);

  const upload = async (file: File | undefined) => {
    if (!file) return;
    abort.current?.abort();
    abort.current = new AbortController();
    setResult({});
    setProgress(0);
    onBusy(true);
    try {
      const video = await uploadVideo(file, setProgress, abort.current.signal);
      setResult({ video });
      onUploaded(video);
    } catch (error) {
      setResult({ error: (error as Error).message });
    }
    setProgress(null);
    onBusy(false);
  };

  return (
    <div className="space-y-1.5">
      <input
        {...props}
        type="file"
        accept=".mp4,.mov,.m4v,.avi,.mkv,.webm"
        disabled={progress !== null}
        onChange={(e) => upload(e.target.files?.[0])}
        className="w-full text-[13px] file:mr-3 file:h-8 file:rounded-md file:border file:border-line-strong file:bg-transparent file:px-3 file:text-ink"
      />
      <p role="status" className="text-[13px] text-muted">
        {progress !== null && (progress < 100 ? `Uploading, ${progress}%` : "Checking the video…")}
        {result.video && `Uploaded ${result.video.original_name}, ${result.video.width}×${result.video.height}, ${formatBytes(result.video.size_bytes)}`}
      </p>
      {result.error && <p className="text-[13px] text-critical">{result.error}</p>}
    </div>
  );
}

/** Adds a camera, or edits one when `camera` is given. Mount it only while it is open. */
export function CameraFormDialog({ camera, onClose }: { camera?: Camera; onClose: () => void }) {
  const groups = useCameraGroups();
  const schedules = useSchedules();
  const [uploading, setUploading] = useState(false);
  const { register, handleSubmit, formState, setError, setValue, control } = useForm<Input_, unknown, Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: camera?.name ?? "",
      location: camera?.location ?? "",
      group_id: camera?.group?.id ?? "",
      schedule_id: camera?.schedule_id ?? "",
      max_width: String(camera?.max_width ?? 1280),
      target_fps: camera?.target_fps ?? 10,
      detect: camera?.detection.enabled ?? true,
      detect_fps: camera?.detection.fps ?? 10,
      confidence: Math.round((camera?.detection.confidence ?? 0.4) * 100),
      classes: camera?.detection.classes ?? ["person"],
      pose: camera?.detection.pose ?? false,
      faces: camera?.detection.faces ?? false,
      kind: camera ? "keep" : "webcam",
      index: 0,
      url: "",
      username: "",
      password: "",
      video_id: "",
      loop: true,
    },
  });
  const kind = useWatch({ control, name: "kind" });
  const detect = useWatch({ control, name: "detect" });
  const showErrors = (error: Error) => {
    if (!(error instanceof ApiError)) return;
    for (const { field, message } of error.fieldErrors) {
      const name = field.split(".").at(-1)!;
      if (name in schema.shape) setError(name as keyof Values, { message });
    }
  };

  const save = useAction<Values>({
    run: (v) => {
      const { name, location, target_fps } = v;
      const body = { name, location, target_fps, group_id: v.group_id || null, schedule_id: v.schedule_id || null, max_width: Number(v.max_width), source: toSource(v),
        detection: { enabled: v.detect, fps: v.detect_fps, confidence: v.confidence / 100, classes: v.classes.length ? v.classes : ["person"], pose: v.pose, faces: v.faces },
      };
      return camera
        ? api(`/cameras/${camera.id}`, { method: "PUT", body })
        : api("/cameras", { method: "POST", body });
    },
    refresh: ["cameras", "audit"],
    success: camera ? "Camera updated" : "Camera added. Start it to see video.",
    onSuccess: onClose,
    quiet: true,
  });
  const test = useAction<Values, CameraTest>({
    run: (v) => {
      const source = toSource(v);
      return api("/cameras/test", { method: "POST", body: source ? { source } : { camera_id: camera?.id } });
    },
    quiet: true,
  });
  const { errors } = formState;

  return (
    <Dialog open onClose={onClose} title={camera ? "Edit camera" : "Add camera"}>
      <form method="post" onSubmit={handleSubmit((v) => save.mutate(v, { onError: showErrors }))} noValidate className="space-y-4">
        <FormError>{Object.keys(errors).length ? null : save.error?.message}</FormError>
        <Field label="Name" error={errors.name?.message}>
          {(p) => <Input {...p} {...register("name")} autoComplete="off" />}
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Location" error={errors.location?.message}>
            {(p) => <Input {...p} {...register("location")} autoComplete="off" placeholder="Optional" />}
          </Field>
          <Field label="Group">
            {(p) => (
              // Remounted once the groups arrive, so that the current one is selected.
              <Select key={groups.data ? "ready" : "loading"} {...p} {...register("group_id")}>
                <option value="">No group</option>
                {groups.data?.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
              </Select>
            )}
          </Field>
        </div>

        <Field label="Source">
          {(p) => (
            <Select {...p} {...register("kind", { onChange: () => test.reset() })}>
              {camera && <option value="keep">Keep current: {describeSource(camera)}</option>}
              <option value="webcam">Webcam on this server</option>
              <option value="network">Network camera (RTSP or HTTP)</option>
              <option value="video">Video file</option>
            </Select>
          )}
        </Field>
        {kind === "webcam" && (
          <Field label="Webcam number" hint="The first webcam is 0." error={errors.index?.message}>
            {(p) => <Input {...p} {...register("index")} type="number" min={0} max={15} />}
          </Field>
        )}
        {kind === "network" && (
          <>
            <Field label="Address" hint="The camera's manual lists its RTSP address." error={errors.url?.message}>
              {(p) => <Input {...p} {...register("url")} autoComplete="off" spellCheck={false} placeholder="rtsp://192.168.1.20:554/stream1" className="font-mono text-[13px]" />}
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Camera username">
                {(p) => <Input {...p} {...register("username")} autoComplete="off" />}
              </Field>
              <Field label="Camera password">
                {(p) => <Input {...p} {...register("password")} type="password" autoComplete="new-password" />}
              </Field>
            </div>
          </>
        )}
        {kind === "video" && (
          <>
            <Field label="Video" hint="MP4, MOV, AVI, MKV or WebM." error={errors.video_id?.message}>
              {(p) => <VideoUpload {...p} onBusy={setUploading} onUploaded={(v) => setValue("video_id", v.id, { shouldValidate: true })} />}
            </Field>
            <label className="flex items-center gap-2.5">
              <input type="checkbox" {...register("loop")} className="size-4 accent-info" />
              Play in a loop
            </label>
          </>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Maximum width" hint="Larger pictures are scaled down.">
            {(p) => (
              <Select {...p} {...register("max_width")}>
                {[640, 960, 1280, 1920].map((w) => <option key={w} value={w}>{w} pixels</option>)}
              </Select>
            )}
          </Field>
          <Field label="Frames per second" hint="How many frames to process." error={errors.target_fps?.message}>
            {(p) => <Input {...p} {...register("target_fps")} type="number" min={1} max={30} />}
          </Field>
        </div>

        <fieldset className="space-y-4 border-t border-line pt-4">
          <legend className="sr-only">Detection</legend>
          <label className="flex items-center gap-2.5">
            <input type="checkbox" {...register("detect")} className="size-4 accent-info" />
            Detect and track objects
          </label>
          {detect && (
            <>
              <div role="group" aria-label="Types to detect" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {CLASSES.map((name) => (
                  <label key={name} className="flex items-center gap-2.5">
                    <input type="checkbox" value={name} {...register("classes")} className="size-4 accent-info" />
                    {name}
                  </label>
                ))}
              </div>
              {errors.classes && <p role="alert" className="text-[13px] text-critical">{errors.classes.message}</p>}
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Minimum confidence, %" hint="Higher means fewer false detections, but more misses." error={errors.confidence?.message}>
                  {(p) => <Input {...p} {...register("confidence")} type="number" min={15} max={95} step={5} />}
                </Field>
                <Field label="Analysed frames per second" hint="Below 5, people who move fast may get a new number." error={errors.detect_fps?.message}>
                  {(p) => <Input {...p} {...register("detect_fps")} type="number" min={1} max={30} />}
                </Field>
              </div>
              <div className="space-y-2">
                <label className="flex items-start gap-2.5">
                  <input type="checkbox" {...register("pose")} className="mt-0.5 size-4 accent-info" />
                  <span>
                    Estimate body joints
                    <span className="block text-[13px] text-muted">Shows skeletons and makes activities more reliable. Needs more GPU time. Rules for falls and sudden movement use it in any case.</span>
                  </span>
                </label>
                <label className="flex items-start gap-2.5">
                  <input type="checkbox" {...register("faces")} className="mt-0.5 size-4 accent-info" />
                  <span>
                    Look for enrolled people
                    <span className="block text-[13px] text-muted">Has an effect only while face recognition is on in System Settings. Other faces are not stored.</span>
                  </span>
                </label>
              </div>
              <Field label="When zones and boundaries apply" hint="Each zone and boundary can also have its own schedule.">
                {(p) => (
                  <Select key={schedules.data ? "ready" : "loading"} {...p} {...register("schedule_id")}>
                    <option value="">Always</option>
                    {schedules.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </Select>
                )}
              </Field>
            </>
          )}
        </fieldset>

        <div aria-live="polite">
          {test.isPending && <p className="text-muted">Connecting to the camera…</p>}
          {test.error && <FormError>{test.error.message}</FormError>}
          {test.data && !test.data.ok && <FormError>{describeError(test.data.error)}</FormError>}
          {test.data?.ok && (
            <figure className="flex items-center gap-3">
              {/* A data URL, which next/image cannot improve. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {test.data.image && <img src={test.data.image} alt="Picture from the camera" className="w-40 rounded-md border border-line" />}
              <figcaption>
                Connection works
                <span className="block text-[13px] text-muted">{test.data.width}×{test.data.height}</span>
              </figcaption>
            </figure>
          )}
        </div>

        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <Button className="mr-auto" disabled={test.isPending || uploading} onClick={handleSubmit((v) => test.mutate(v, { onError: showErrors }))}>
            Test connection
          </Button>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={save.isPending || uploading}>{camera ? "Save changes" : "Add camera"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
