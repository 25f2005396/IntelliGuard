"use client";
import { ArrowLeft, Expand, Maximize2 } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { CameraView } from "@/components/camera-view";
import { DetectorNotice, OverlayButtons } from "@/components/detection";
import { Button } from "@/components/ui/button";
import { Empty, PageHeader, Panel, QueryView } from "@/components/ui/display";
import { Select } from "@/components/ui/form";
import { useAction } from "@/hooks/use-action";
import { useAllCameras } from "@/hooks/use-cameras";
import { useMe } from "@/hooks/use-me";
import { useVideoStream } from "@/hooks/use-video-stream";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { Camera } from "@/types/api";

/** The server also refuses more than this in one stream. */
const MAX_TILES = 16;
type Quality = "auto" | "preview" | "full";

function Wall({ cameras }: { cameras: Camera[] }) {
  const { can } = useMe();
  const wall = useRef<HTMLDivElement>(null);
  // Until someone chooses, show the cameras that are switched on.
  const [chosen, setChosen] = useState<string[] | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [quality, setQuality] = useState<Quality>("auto");

  const selected = cameras.filter((c) => (chosen ? chosen.includes(c.id) : c.is_enabled)).slice(0, MAX_TILES);
  const single = cameras.find((c) => c.id === expanded);
  const shown = single ? [single] : selected;
  const variant = quality === "auto" ? (shown.length === 1 ? "full" : "preview") : quality;
  const { register, interrupted } = useVideoStream(shown.filter((c) => c.is_enabled).map((c) => c.id), variant);
  const startAll = useAction({ run: () => api("/surveillance/start", { method: "POST" }), refresh: ["cameras"] });

  const ids = selected.map((c) => c.id);
  const toggle = (id: string) => setChosen(ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]);
  const columns = shown.length <= 1 ? "" : shown.length <= 4 ? "md:grid-cols-2" : shown.length <= 9 ? "md:grid-cols-2 xl:grid-cols-3" : "md:grid-cols-3 xl:grid-cols-4";

  return (
    <>
      <DetectorNotice cameras={shown} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {single ? (
          <Button onClick={() => setExpanded(null)}>
            <ArrowLeft aria-hidden /> All cameras
          </Button>
        ) : (
          <div role="group" aria-label="Cameras to show" className="flex flex-wrap gap-2">
            {cameras.map((camera) => (
              <Button
                key={camera.id}
                aria-pressed={ids.includes(camera.id)}
                disabled={!ids.includes(camera.id) && ids.length >= MAX_TILES}
                onClick={() => toggle(camera.id)}
                className="text-muted aria-pressed:border-ink aria-pressed:text-ink"
              >
                {camera.name}
              </Button>
            ))}
          </div>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <OverlayButtons />
          <Select aria-label="Video quality" value={quality} onChange={(e) => setQuality(e.target.value as Quality)} className="h-8 w-48 text-[13px]">
            <option value="auto">Automatic quality</option>
            <option value="preview">Lower quality</option>
            <option value="full">Full quality</option>
          </Select>
          <Button onClick={() => wall.current?.requestFullscreen()} disabled={!shown.length}>
            <Expand aria-hidden /> Fullscreen
          </Button>
        </div>
      </div>
      <div ref={wall} className={cn("grid gap-3 bg-ground fullscreen:h-dvh fullscreen:content-center fullscreen:overflow-y-auto fullscreen:p-3", columns)}>
        {shown.map((camera) => (
          <div key={camera.id} className={cn("group relative", single && "h-[calc(100dvh-14rem)] min-h-64 in-fullscreen:h-[calc(100dvh-1.5rem)]")}>
            <CameraView camera={camera} register={register} interrupted={interrupted} fill={!!single} />
            {!single && (
              <Button
                size="icon"
                aria-label={`Expand ${camera.name}`}
                onClick={() => setExpanded(camera.id)}
                className="absolute left-2 top-2 border-0 bg-black/70 opacity-0 hover:bg-black focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100"
              >
                <Maximize2 aria-hidden />
              </Button>
            )}
          </div>
        ))}
      </div>
      {!shown.length && (
        <Panel>
          <Empty
            title={chosen ? "No cameras selected" : "All cameras are off"}
            action={
              !chosen &&
              can("cameras.control") && (
                <Button variant="primary" disabled={startAll.isPending} onClick={() => startAll.mutate()}>
                  Start all cameras
                </Button>
              )
            }
          >
            {chosen ? "Choose the cameras to watch above." : undefined}
          </Empty>
        </Panel>
      )}
    </>
  );
}

export default function LivePage() {
  const { can } = useMe();
  const cameras = useAllCameras();
  return (
    <>
      <title>Live Surveillance · IntelliGuard X</title>
      <PageHeader title="Live Surveillance" />
      <QueryView query={cameras}>
        {({ items }) =>
          items.length ? (
            <Wall cameras={items} />
          ) : (
            <Panel>
              <Empty
                title="No cameras yet"
                action={
                  can("cameras.manage") && (
                    <Link href="/cameras" className="text-info hover:underline">
                      Add a camera
                    </Link>
                  )
                }
              />
            </Panel>
          )
        }
      </QueryView>
    </>
  );
}
