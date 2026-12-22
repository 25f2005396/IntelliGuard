"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { SavedShapes } from "@/components/shape-canvas";
import { Status } from "@/components/ui/display";
import { useAlertSummary } from "@/hooks/use-alerts";
import { useRules } from "@/hooks/use-rules";
import type { RegisterVideo } from "@/hooks/use-video-stream";
import { useMe } from "@/hooks/use-me";
import { describeError, STATES } from "@/lib/camera";
import { cn } from "@/lib/cn";
import type { FrameHeader } from "@/lib/frames";
import { SEVERITIES } from "@/lib/security";
import { countTracks, drawTracks, listenToTracks, Paths, type TrackUpdate } from "@/lib/tracks";
import { useCameraLive } from "@/store/live";
import { useOverlay } from "@/store/overlay";
import type { Camera } from "@/types/api";

/** Seconds. */
const MAX_BOX_AGE = 1;

export function CameraState({ camera }: { camera: Camera }) {
  const live = useCameraLive(camera);
  const { label, tone } = STATES[live.status];
  return <Status tone={live.error && live.status === "stopped" ? "critical" : tone}>{label}</Status>;
}

/** One picture with its state. The video itself comes from the stream shared by the whole page. */
export function CameraView({ camera, register, interrupted, fill }: {
  camera: Camera;
  register: RegisterVideo;
  interrupted: boolean;
  /** Take all the height available instead of a fixed 16:9 shape. */
  fill?: boolean;
}) {
  const { workspace } = useMe();
  const live = useCameraLive(camera);
  const canvas = useRef<HTMLCanvasElement>(null);
  const clock = useRef<HTMLSpanElement>(null);
  const [hasPicture, setHasPicture] = useState(false);
  const overlay = useRef<HTMLCanvasElement>(null);
  const { boxes, paths, zones: showZones, skeletons } = useOverlay();
  const [seen, setSeen] = useState("");
  const detects = camera.detection.enabled;
  const online = live.status === "online";

  const rules = useRules(showZones && detects).data;
  const alerts = useAlertSummary().data?.newest;
  const alert = alerts?.find((a) => a.camera_id === camera.id); // The most serious one comes first.

  useEffect(() => {
    const format = new Intl.DateTimeFormat("en-GB", { timeZone: workspace.timezone, timeStyle: "medium" });
    let picture: FrameHeader | undefined;
    let newest: TrackUpdate | undefined;
    const trail = new Paths();

    const draw = () => {
      if (!overlay.current || !picture) return;
      // Boxes that no longer belong to the picture would mislead.
      const current = newest && picture.captured_at - newest.captured_at < MAX_BOX_AGE ? newest.tracks : [];
      drawTracks(overlay.current, picture, boxes ? current : [], paths ? trail : null, skeletons);
      setSeen(countTracks(current));
    };
    const stopTracks = detects
      ? listenToTracks(camera.id, (update) => {
          newest = update;
          trail.add(update);
          draw();
        })
      : undefined;
    const stopVideo = register(camera.id, (image, header) => {
      const target = canvas.current;
      if (!target) return;
      if (target.width !== header.width || target.height !== header.height) {
        target.width = header.width;
        target.height = header.height;
      }
      target.getContext("2d")?.drawImage(image, 0, 0);
      // Written directly, because rendering React for every frame would be wasteful.
      if (clock.current) clock.current.textContent = format.format(header.captured_at * 1000);
      setHasPicture(true);
      picture = header;
      draw();
    });
    return () => {
      stopTracks?.();
      stopVideo();
    };
  }, [camera.id, register, workspace.timezone, boxes, paths, skeletons, detects]);

  const problem = !online
    ? (describeError(live.error) ?? { stopped: "This camera is off.", connecting: "Connecting…", ended: "The video has ended.", reconnecting: "Reconnecting…", online: "" }[live.status])
    : interrupted
      ? "Video interrupted. Reconnecting…"
      : hasPicture
        ? null
        : "Waiting for the first picture…";

  return (
    <figure className={cn("flex min-w-0 flex-col overflow-hidden rounded-md border border-line bg-panel", alert && ["critical", "high"].includes(alert.severity) && "border-high", alert?.severity === "critical" && "border-critical", fill && "h-full")}>
      <div className={cn("relative grid min-h-0 place-items-center overflow-hidden bg-black", fill ? "flex-1" : "aspect-video")}>
        <canvas
          ref={canvas}
          role="img"
          aria-label={`Live video from ${camera.name}`}
          className={cn("absolute inset-0 size-full object-contain", (!hasPicture || problem) && "opacity-25")}
        />
        <canvas ref={overlay} aria-hidden data-testid="overlay" className={cn("pointer-events-none absolute inset-0 size-full object-contain", problem && "hidden")} />
        {showZones && detects && rules && !problem && live.width && live.height && (
          <svg aria-hidden viewBox={`0 0 ${live.width} ${live.height}`} className="pointer-events-none absolute inset-0 size-full">
            <SavedShapes
              zones={rules.zones.filter((z) => z.camera_id === camera.id)}
              boundaries={rules.boundaries.filter((b) => b.camera_id === camera.id)}
              width={live.width}
              height={live.height}
            />
          </svg>
        )}
        {problem && <p className="relative max-w-[36ch] px-4 text-center text-[13px]">{problem}</p>}
        <span ref={clock} className={cn("absolute right-2 top-2 rounded-sm bg-black/70 px-1.5 font-mono text-[13px]", (!hasPicture || problem) && "hidden")} />
      </div>
      <figcaption className="flex h-9 items-center justify-between gap-3 px-3 text-[13px]">
        <span className="truncate font-medium text-sm">{camera.name}</span>
        <span className="flex shrink-0 items-center gap-3">
          {alert && (
            <Link href={`/incidents/${alert.incident_id}`} title={alert.message} className="hover:underline">
              <Status tone={SEVERITIES[alert.severity].tone}>{SEVERITIES[alert.severity].label} alert</Status>
            </Link>
          )}
          {!problem && seen && <span className="truncate">{seen}</span>}
          {online && live.processed_fps !== null && <span className="text-muted tabular-nums">{live.processed_fps.toFixed(0)} fps</span>}
          <CameraState camera={camera} />
        </span>
      </figcaption>
    </figure>
  );
}
