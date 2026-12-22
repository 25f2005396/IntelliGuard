import type { Tone } from "@/components/ui/display";
import type { Camera, CameraStatus } from "@/types/api";

export const STATES: Record<CameraStatus["status"], { label: string; tone: Tone }> = {
  online: { label: "Online", tone: "ok" },
  connecting: { label: "Connecting", tone: "info" },
  reconnecting: { label: "Reconnecting", tone: "high" },
  ended: { label: "Video ended", tone: "off" },
  stopped: { label: "Off", tone: "off" },
};

const ERRORS: Record<string, string> = {
  host_unreachable: "Nothing answered at this address. Check the host, the port and the network.",
  stream_refused: "The device answered but sent no video. Check the path, username and password.",
  device_unavailable: "The webcam could not be opened. Check that it is plugged in and not used by another app.",
  file_unreadable: "The video file could not be read.",
  read_failed: "The camera stopped sending video.",
  credentials_unreadable: "The saved credentials can no longer be read. Edit the camera and enter its source again.",
  vision_unavailable: "The vision process stopped and is restarting.",
  timed_out: "The camera took too long to answer.",
};

export const CLASSES = ["person", "bicycle", "car", "motorcycle", "bus", "truck", "backpack", "handbag", "suitcase", "laptop", "phone"];

const DETECTOR_ERRORS: Record<string, string> = {
  model_missing: "The model file is missing. Run scripts\\setup.ps1 on the server.",
  model_changed: "The model file is not the published one, so it was not loaded. Run scripts\\setup.ps1 on the server.",
  packages_missing: "PyTorch or Ultralytics is not installed. Run scripts\\setup.ps1 on the server.",
  gpu_unavailable: "The server is set to use a GPU, but none is available.",
  out_of_memory: "The GPU ran out of memory. Choose a smaller model or run fewer cameras.",
};

export const describeDetectorError = (code: string | null) =>
  DETECTOR_ERRORS[code ?? ""] ?? "The detector failed unexpectedly and will be started again.";

export const describeError = (code: string | null) => (code ? (ERRORS[code] ?? "The camera failed unexpectedly.") : null);

export function describeSource(camera: Camera): string {
  switch (camera.source_type) {
    case "webcam":
      return camera.webcam_index === null ? "Webcam" : `Webcam ${camera.webcam_index}`;
    case "network":
      return camera.source_label ?? "Network camera";
    case "video":
      return camera.video?.original_name ?? "Video file";
  }
}
