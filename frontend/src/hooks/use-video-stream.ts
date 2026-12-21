import { useCallback, useEffect, useRef, useState } from "react";
import { openStream } from "@/lib/api";
import { FrameParser, type FrameHeader } from "@/lib/frames";

type Draw = (image: ImageBitmap, header: FrameHeader) => void;

/**
 * Plays several cameras over one connection, because browsers allow only about six per site.
 * Returns a function that tells the hook how to draw each camera.
 */
export function useVideoStream(cameraIds: string[], variant: "preview" | "full") {
  const drawers = useRef(new Map<string, Draw>());
  const [interrupted, setInterrupted] = useState(false);
  const key = cameraIds.join(",");

  useEffect(() => {
    if (!key) return;
    const abort = new AbortController();
    const busy = new Set<string>();
    let timer: ReturnType<typeof setTimeout>;
    let delay = 1000;

    const show = async (header: FrameHeader, payload: Uint8Array<ArrayBuffer>) => {
      // Skip a frame while the previous one is still decoding, so a slow device never lags behind.
      if (busy.has(header.camera_id)) return;
      busy.add(header.camera_id);
      try {
        const image = await createImageBitmap(new Blob([payload], { type: "image/jpeg" }));
        if (!abort.signal.aborted) drawers.current.get(header.camera_id)?.(image, header);
        image.close();
      } catch {
        // One damaged picture is not worth interrupting the video.
      } finally {
        busy.delete(header.camera_id);
      }
    };

    const play = async () => {
      try {
        const body = await openStream("/surveillance/stream", {
          query: { cameras: key, variant },
          signal: abort.signal,
        });
        const reader = body.getReader();
        const parser = new FrameParser();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          setInterrupted(false);
          delay = 1000;
          for (const { header, payload } of parser.push(value)) {
            if ("camera_id" in header) void show(header, payload);
          }
        }
      } catch {
        // Fall through and reconnect.
      }
      if (abort.signal.aborted) return;
      setInterrupted(true);
      timer = setTimeout(play, delay);
      delay = Math.min(delay * 2, 15_000);
    };

    play();
    return () => {
      abort.abort();
      clearTimeout(timer);
    };
  }, [key, variant]);

  const register = useCallback((cameraId: string, draw: Draw) => {
    drawers.current.set(cameraId, draw);
    return () => {
      if (drawers.current.get(cameraId) === draw) drawers.current.delete(cameraId);
    };
  }, []);

  return { register, interrupted };
}

export type RegisterVideo = ReturnType<typeof useVideoStream>["register"];
