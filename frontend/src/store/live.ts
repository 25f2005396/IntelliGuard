import { create } from "zustand";
import type { Camera, CameraStatus, DetectorStatus } from "@/types/api";

type LiveState = {
  /** "waiting" until the first snapshot; "interrupted" after losing the connection. */
  state: "waiting" | "live" | "interrupted";
  cameras: Record<string, CameraStatus>;
  detector: DetectorStatus | null;
  /** People in the picture, for cameras that reported since this page was opened. Null when they stopped. */
  people: Record<string, number | null>;
  replace: (statuses: CameraStatus[]) => void;
  update: (status: CameraStatus) => void;
  setDetector: (detector: DetectorStatus) => void;
  setPeople: (cameraId: string, people: number | null) => void;
  interrupt: () => void;
  reset: () => void;
};

export const useLive = create<LiveState>((set) => ({
  state: "waiting",
  cameras: {},
  detector: null,
  people: {},
  replace: (statuses) =>
    set({ state: "live", people: {}, cameras: Object.fromEntries(statuses.map((s) => [s.camera_id, s])) }),
  update: (status) => set((s) => ({ cameras: { ...s.cameras, [status.camera_id]: status } })),
  setDetector: (detector) => set({ detector }),
  setPeople: (cameraId, people) => set((s) => ({ people: { ...s.people, [cameraId]: people } })),
  interrupt: () => set({ state: "interrupted" }),
  reset: () => set({ state: "waiting", cameras: {}, detector: null, people: {} }),
}));

const OFF = { status: "stopped", error: null, width: null, height: null, captured_fps: null, processed_fps: null, latency_ms: null, detection_fps: null, detection_delay_ms: null } as const;

/** The newest known state: pushed updates first, else what came with the camera itself. */
export function useCameraLive(camera: Camera): CameraStatus {
  const pushed = useLive((s) => s.cameras[camera.id]);
  const isLive = useLive((s) => s.state === "live");
  if (pushed) return pushed;
  return isLive && !camera.is_enabled ? { ...OFF, camera_id: camera.id } : camera.live;
}
