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
export type Me = {
  user: User;
  permissions: string[];
  workspace: Workspace;
  email_alerts_from: Severity | null;
  email_available: boolean;
};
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
  pose: boolean;
  pose_error: string | null;
};
export type DetectionOptions = { enabled: boolean; fps: number; confidence: number; classes: string[]; pose: boolean; faces: boolean };
export type DetectionModel = { task: "detection" | "pose" | "faces"; name: string; description: string; license: string; installed: boolean };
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
  schedule_id: string | null;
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

export type Joint = [x: number, y: number, confidence: number];
export type Severity = "informational" | "low" | "medium" | "high" | "critical";
/** x and y as fractions of the picture. */
export type Point = [number, number];
type Rule = {
  id: string;
  camera_id: string;
  name: string;
  classes: string[];
  severity: Severity;
  is_enabled: boolean;
  schedule_mode: "camera" | "always" | "own";
  schedule_id: string | null;
};
export type Zone = Rule & { kind: "restricted" | "monitored"; polygon: Point[]; dwell_seconds: number | null };
export type Boundary = Rule & { line: [Point, Point]; direction: "both" | "forward" | "backward" };
export type ActivityKind = "fall" | "running" | "sudden_movement" | "inactivity" | "unattended_item" | "item_removed";
export type ActivityRule = Rule & { kind: ActivityKind; seconds: number | null; min_confidence: number };
export type TimeWindow = { days: number[]; start: string; end: string };
export type ScheduleException = { date: string; name: string; active: boolean };
export type Schedule = { id: string; name: string; windows: TimeWindow[]; exceptions: ScheduleException[] };

export type EventType = "zone_entry" | "loitering" | "boundary_crossing" | ActivityKind;
export type Evidence = {
  id: string;
  event_id: string;
  kind: "snapshot" | "clip";
  media_type: string;
  size_bytes: number;
  sha256: string;
  width: number;
  height: number;
  starts_at: string;
  ends_at: string;
};
export type EvidenceItem = Evidence & {
  event_type: EventType;
  event_summary: string;
  severity: Severity;
  camera_name: string;
  incident_id: string | null;
};
export type SecurityEvent = {
  id: string;
  type: EventType;
  severity: Severity;
  camera_id: string | null;
  camera_name: string;
  rule_name: string;
  incident_id: string | null;
  grouped_by: "opened" | "same_object" | "same_camera" | null;
  track_number: number;
  class_name: string;
  confidence: number;
  model: string;
  occurred_at: string;
  ended_at: string | null;
  end_reason: string | null;
  summary: string;
  details: {
    shape: Point[];
    box: [number, number, number, number];
    point: Point;
    /** Seconds before the event, then x and y. */
    path: [number, number, number][];
    schedule: string | null;
    detected_at: number;
    dwell_seconds?: number;
    /** The joints at that moment, 17 times x, y and confidence. */
    skeleton?: Joint[] | null;
    limitations: string[];
  };
  evidence_status: "pending" | "ready" | "partial" | "failed" | "expired";
  evidence_error: string | null;
  evidence: Evidence[];
};
export type IncidentStatus = "new" | "acknowledged" | "investigating" | "resolved" | "false_positive";
export type Alert = {
  id: string;
  incident_id: string;
  incident_number: number;
  camera_id: string | null;
  camera_name: string;
  title: string;
  severity: Severity;
  message: string;
  status: "new" | "acknowledged" | "resolved";
  created_at: string;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  resolved_at: string | null;
  assignee: string | null;
};
export type AlertSummary = { unacknowledged: number; open_incidents: number; newest: Alert[] };
export type Person = { id: string; username: string; full_name: string };
export type Incident = {
  id: string;
  number: number;
  title: string;
  status: IncidentStatus;
  priority: Severity;
  priority_reason: string;
  camera_id: string | null;
  camera_name: string;
  first_event_at: string;
  last_event_at: string;
  assignee: Person | null;
  confirmed_at: string | null;
  confirmed_by: Person | null;
  closed_at: string | null;
  keep_evidence: boolean;
  event_count: number;
};
export type Activity = { id: string; kind: string; text: string; author_label: string; created_at: string };
export type IncidentDetail = Incident & { events: SecurityEvent[]; activity: Activity[]; alerts: Alert[] };

/** Two observations at different cameras that look alike. Never proof that it is the same person. */
export type Review = "possible" | "confirmed" | "rejected";
export type CameraLink = { id: string; from_camera_id: string; to_camera_id: string; min_seconds: number; max_seconds: number; both_ways: boolean };
export type Movement = {
  id: string;
  from_camera: string;
  from_number: number;
  left_at: string;
  to_camera: string;
  to_number: number;
  appeared_at: string;
  colour_score: number;
  time_score: number;
  score: number;
  status: Review;
  reviewed_at: string | null;
  reviewed_by: string | null;
};
export type Identity = {
  id: string;
  name: string;
  reference: string;
  consent_note: string;
  consent_at: string;
  expires_at: string;
  is_active: boolean;
  created_at: string;
  portraits: number;
};
export type Sighting = {
  id: string;
  identity_id: string;
  identity_name: string;
  camera_id: string;
  camera_name: string;
  track_number: number;
  seen_at: string;
  similarity: number;
  status: Review;
  reviewed_at: string | null;
  reviewed_by: string | null;
};
