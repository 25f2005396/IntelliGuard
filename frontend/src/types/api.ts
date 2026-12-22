/** Mirrors backend/app/schemas. */
export type RoleSummary = { id: string; key: string; name: string };
export type Permission = { key: string; description: string };
export type Role = RoleSummary & {
  description: string;
  is_system: boolean;
  permissions: Permission[];
  user_count: number;
};
export type User = {
  id: string;
  email: string;
  username: string;
  full_name: string;
  role: RoleSummary;
  is_active: boolean;
  is_pending: boolean;
  locked_until: string | null;
  last_login_at: string | null;
  created_at: string;
};
export type Workspace = { organization_name: string; timezone: string };
export type Me = { user: User; permissions: string[]; workspace: Workspace };
export type Page<T> = { items: T[]; total: number; page: number; page_size: number };
export type PasswordLink = { token: string; expires_at: string };
export type Session = {
  id: string;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  updated_at: string;
  is_current: boolean;
};
export type AuditEntry = {
  id: string;
  created_at: string;
  action: string;
  outcome: "success" | "failure";
  actor_label: string | null;
  target_type: string | null;
  target_label: string | null;
  details: Record<string, unknown>;
  request_id: string | null;
  ip_address: string | null;
};
export type Gpu = {
  name: string;
  utilization_percent: number;
  memory_used_bytes: number;
  memory_total_bytes: number;
  temperature_c: number;
};
export type SystemStatus = {
  version: string;
  environment: string;
  started_at: string;
  checked_at: string;
  database_engine: string;
  database_latency_ms: number;
  cpu_percent: number;
  cpu_count: number;
  memory_used_bytes: number;
  memory_total_bytes: number;
  process_memory_bytes: number;
  storage_used_bytes: number;
  storage_total_bytes: number;
  gpus: Gpu[];
  vision: {
    state: "idle" | "running" | "restarting";
    restarts: number;
    memory_bytes: number | null;
    active_cameras: number;
    detector: DetectorStatus;
    video_viewers: number;
    live_connections: number;
  };
  active_users: number;
  active_sessions: number;
};
export type CameraState = "stopped" | "connecting" | "online" | "reconnecting" | "ended";
export type CameraStatus = {
  camera_id: string;
  status: CameraState;
  error: string | null;
  width: number | null;
  height: number | null;
  captured_fps: number | null;
  processed_fps: number | null;
  latency_ms: number | null;
  detection_fps: number | null;
  detection_delay_ms: number | null;
};
export type DetectorStatus = {
  state: "idle" | "loading" | "ready" | "failed";
  error: string | null;
  model: string | null;
  device: string | null;
  frames_per_second: number | null;
  skipped_per_second: number | null;
  batch_size: number | null;
  inference_ms: number | null;
  busy_percent: number | null;
};
export type DetectionOptions = { enabled: boolean; fps: number; confidence: number; classes: string[] };
export type DetectionModel = { name: string; description: string; license: string; installed: boolean };
export type Track = {
  id: string;
  session_id: string;
  track_number: number;
  class_name: string;
  status: "active" | "lost" | "ended";
  first_seen_at: string;
  last_seen_at: string;
  best_confidence: number;
  mean_confidence: number;
  /** Seconds since first seen, then x and y as fractions of the picture. */
  path: [number, number, number][];
};
export type CameraGroup = { id: string; name: string };
export type Video = { id: string; original_name: string; size_bytes: number; width: number; height: number };
export type Camera = {
  id: string;
  name: string;
  location: string;
  group: CameraGroup | null;
  source_type: "webcam" | "network" | "video";
  source_label: string | null;
  has_credentials: boolean | null;
  webcam_index: number | null;
  video: Video | null;
  loop_video: boolean | null;
  max_width: number;
  target_fps: number;
  detection: DetectionOptions;
  is_enabled: boolean;
  last_connected_at: string | null;
  live: CameraStatus;
};
export type CameraSource =
  | { kind: "webcam"; index: number }
  | { kind: "network"; url: string; username?: string; password?: string }
  | { kind: "video"; video_id: string; loop: boolean };
export type CameraTest = { ok: boolean; error: string | null; width: number | null; height: number | null; image: string | null };
export type HealthEntry = Pick<CameraStatus, "status" | "error" | "captured_fps" | "processed_fps" | "latency_ms"> & { observed_at: string };
export type SurveillanceStatus = { total: number; enabled: number; online: number; cameras: CameraStatus[] };
