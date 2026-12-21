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
  is_enabled: boolean;
  last_connected_at: string | null;
  live: CameraStatus;
};
export type CameraSource =
  | { kind: "webcam"; index: number }
  | { kind: "network"; url: string; username?: string; password?: string }
  | { kind: "video"; video_id: string; loop: boolean };
export type CameraTest = { ok: boolean; error: string | null; width: number | null; height: number | null; image: string | null };
export type HealthEntry = Omit<CameraStatus, "camera_id" | "width" | "height"> & { observed_at: string };
export type SurveillanceStatus = { total: number; enabled: number; online: number; cameras: CameraStatus[] };
