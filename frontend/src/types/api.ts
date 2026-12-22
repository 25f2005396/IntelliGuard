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
  cameras_enabled: number;
  cameras_online: number;
  workers: { name: string; alive: boolean; queued: number | null; capacity: number | null }[];
  requests: Timing;
  failed_requests: number;
  alerts: Timing;
  evidence_bytes: number;
  problems: { severity: "warning" | "critical"; text: string }[];
};
type Timing = { count: number; p50_ms: number | null; p95_ms: number | null };
export type HistoryPoint = { at: string } & Record<
  "cpu_percent" | "memory_percent" | "storage_percent" | "gpu_percent" | "gpu_memory_percent" | "database_ms" | "cameras_enabled" | "cameras_online" | "analysed_fps" | "skipped_fps" | "inference_ms" | "queued" | "connections" | "request_p95_ms" | "alert_p95_ms" | "errors",
  number | null
>;
export type SystemError = { id: string; logger: string; message: string; exception: string | null; location: string; count: number; first_seen_at: string; last_seen_at: string };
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
export type Zone = Rule & { kind: "restricted" | "monitored"; polygon: Point[]; dwell_seconds: number | null; importance: "low" | "normal" | "high" };
export type Boundary = Rule & { line: [Point, Point]; direction: "both" | "forward" | "backward" };
export type ActivityKind = "fall" | "running" | "sudden_movement" | "inactivity" | "unattended_item" | "item_removed";
export type ActivityRule = Rule & { kind: ActivityKind; seconds: number | null; min_confidence: number };
export type TimeWindow = { days: number[]; start: string; end: string };
export type ScheduleException = { date: string; name: string; active: boolean };
export type Schedule = { id: string; name: string; windows: TimeWindow[]; exceptions: ScheduleException[] };

export type EventType = "zone_entry" | "loitering" | "boundary_crossing" | ActivityKind | "anomaly" | "camera_offline";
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
export type Verdict = "valid" | "false_positive" | "needs_review" | "missed";
export type Feedback = {
  id: string;
  event_id: string | null;
  camera_id: string | null;
  event_type: EventType;
  occurred_at: string;
  verdict: Verdict;
  note: string;
  author_label: string;
  created_at: string;
};
/** What differed most from normal movement. */
export type AnomalyReason = { feature: string; label: string; value: number | string; low: number | null; high: number | null };
export type SecurityEvent = {
  id: string;
  type: EventType;
  severity: Severity;
  camera_id: string | null;
  camera_name: string;
  rule_name: string;
  incident_id: string | null;
  grouped_by: "opened" | "same_object" | "same_camera" | "combination" | null;
  /** These four are null for events about a camera itself. */
  track_number: number | null;
  class_name: string | null;
  confidence: number | null;
  model: string | null;
  occurred_at: string;
  ended_at: string | null;
  end_reason: string | null;
  summary: string;
  details: {
    shape?: Point[];
    box?: [number, number, number, number] | null;
    point?: Point;
    /** Seconds before the event, then x and y. */
    path?: [number, number, number][];
    /** Only for unusual movement: 0 to 100, and what differed most. */
    score?: number;
    reasons?: AnomalyReason[];
    schedule: string | null;
    detected_at: number;
    dwell_seconds?: number;
    /** The joints at that moment, 17 times x, y and confidence. */
    skeleton?: Joint[] | null;
    limitations: string[];
  };
  evidence_status: "none" | "pending" | "ready" | "partial" | "failed" | "expired";
  evidence_error: string | null;
  evidence: Evidence[];
  feedback: Feedback | null;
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
  priority_score: number;
  priority_factors: [text: string, points: number][];
  priority_set_by: string | null;
  opened_by: string | null;
  description: string;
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

export type Relationship = {
  id: string;
  incident_id: string;
  source_event_id: string;
  target_event_id: string;
  kind: "same_object" | "same_camera" | "repeat" | "combination";
  rule_name: string | null;
  severity: Severity | null;
  reason: string;
  created_at: string;
};
export type CorrelationRule = {
  id: string;
  name: string;
  event_types: EventType[];
  scope: "same_object" | "same_camera" | "linked_cameras";
  window_seconds: number;
  in_order: boolean;
  severity: Severity | null;
  is_enabled: boolean;
};
export type AnomalyCamera = {
  camera_id: string;
  camera_name: string;
  state: "calibrating" | "active" | "off";
  is_enabled: boolean;
  allowed_rate: number;
  severity: Severity;
  collected: number;
  needed: number;
  calibrated_at: string | null;
  calibrated_by: string | null;
  sample_count: number | null;
  flagged_rate: number | null;
  judged: number;
  reported: number;
  reviewed_valid: number;
  reviewed_false: number;
};

export type SearchFilters = {
  target: "events" | "incidents" | "cameras";
  camera_ids: string[];
  rule_names: string[];
  event_types: EventType[];
  severities: Severity[];
  statuses: IncidentStatus[];
  evidence: "any" | "clip" | "snapshot" | "missing" | null;
  objects: string[];
  track_number: number | null;
  since: string | null;
  until: string | null;
  hours: [string, string] | null;
  weekdays: number[];
  words: string[];
};
export type SearchResult = {
  filters: SearchFilters;
  understood: { field: keyof SearchFilters; text: string }[];
  problems: string[];
  total: number;
  is_limited: boolean;
  page: number;
  page_size: number;
  events: SecurityEvent[];
  incidents: Incident[];
  cameras: { camera_id: string | null; camera_name: string; events: number; last_event_at: string }[];
};
export type AreaKind = "restricted" | "monitored" | "other";
export type Placement = { camera_id: string; x: number; y: number; direction: number; angle: number; reach: number };
export type FloorArea = { name: string; kind: AreaKind; polygon: Point[]; zone_id: string | null };
export type FloorPlan = {
  id: string;
  name: string;
  level: number;
  has_picture: boolean;
  width: number | null;
  height: number | null;
  updated_at: string;
  placements: Placement[];
  areas: (FloorArea & { id: string })[];
};
export type MapState = {
  incidents: { incident_id: string; number: number; title: string; priority: Severity; status: IncidentStatus; camera_id: string; area_id: string | null; last_event_at: string }[];
  events: { event_id: string; incident_id: string | null; summary: string; severity: Severity; camera_id: string; area_id: string | null; occurred_at: string }[];
};
export type Movement24 = { hour: number; average: number | null; peak: number; observed_seconds: number };
export type MovementTotals = {
  since: string;
  until: string;
  observed_seconds: number;
  tracks: number;
  average: number | null;
  peak: number;
  columns: number;
  rows: number;
  dwell: number[];
  visits: number[];
  too_few: boolean;
  hours: Movement24[];
  zones: { zone_id: string; name: string; average: number; peak: number; visits: number; seconds_per_visit: number | null }[];
};
export type Heatmap = { camera_id: string; subject: "person" | "vehicle"; min_tracks: number; retention_days: number; current: MovementTotals; previous: MovementTotals | null };

export type Source = { kind: "event" | "evidence" | "incident" | "track" | "camera" | "action" | "movement"; id: string; label: string; at: string | null };
export type Statement = { text: string; basis: "fact" | "interpretation"; sources: Source[] };
export type Analysis = {
  incident_id: string;
  number: number;
  title: string;
  generated_at: string;
  summary: Statement[];
  timeline: { at: string; kind: "event" | "end" | "alert" | "person"; text: string; source: Source }[];
  cameras: { camera_id: string | null; name: string; source_type: string | null; events: number; interruptions: Statement[] }[];
  observations: Statement[];
  rules: Statement[];
  confidence: Statement[];
  interpretations: Statement[];
  related: { incident_id: string; number: number; title: string; status: IncidentStatus; priority: Severity; last_event_at: string; reason: string }[];
  evidence: { evidence_id: string; event_id: string; kind: "snapshot" | "clip"; starts_at: string; ends_at: string; sha256: string }[] | null;
  review_steps: Statement[];
  limitations: string[];
};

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
export type ResearchKind = "detection" | "tracking" | "movement";
export type Split = { items: number; annotations: number; classes: Record<string, number>; without_objects?: number; sequences?: { name: string; pictures: number; frame_rate: number; objects: number; annotations: number }[] };
export type Dataset = {
  id: string;
  name: string;
  version: number;
  folder: string;
  kind: ResearchKind | null;
  description: string;
  license: string;
  source: string;
  status: "checking" | "ready" | "invalid" | "failed";
  error: string | null;
  checksum: string;
  statistics: { unit?: string; splits?: Record<"train" | "val" | "test", Split>; median_box_share?: number | null };
  problems: { level: "error" | "warning"; text: string }[];
  errors: number;
  warnings: number;
  author_label: string;
  created_at: string;
  progress: number | null;
};
export type ExperimentConfig = { split: "val" | "test"; model?: string; confidence?: number; device?: string; frame_step?: number; approach?: "nearest" | "isolation_forest"; allowed_rate?: number; limit: number; seed: number };
export type Experiment = {
  id: string;
  name: string;
  kind: ResearchKind;
  dataset_id: string;
  dataset_name: string;
  dataset_version: number;
  config: ExperimentConfig;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  error: string | null;
  metrics: Record<string, number | null>;
  repeat_of: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  author_label: string;
  progress: number | null;
};
export type ExperimentDetail = Experiment & {
  dataset_checksum: string;
  rows: ({ name: string } & Record<string, number | null | string>)[];
  curve: Record<string, number>[];
  environment: Record<string, string | number>;
  differs: string[] | null;
};
export type LabModels = {
  models: (DetectionModel & { sha256: string; in_use: boolean; experiments: number })[];
  deployments: { at: string; by: string; task: "detection" | "pose"; before: string; after: string }[];
};
export type FeedbackQuality = {
  types: { event_type: EventType; reported: number; valid: number; false_positive: number; needs_review: number; missed: number; precision: number | null }[];
  calibration: { confidence: number; valid_kept: number; false_kept: number }[];
  current_confidences: number[];
};
export type Overview = {
  at: string;
  cameras: { total: number; enabled: number; online: number; not_connected: number };
  availability: number | null;
  people: Record<string, number>;
  incidents: { open: number; critical: number; by_priority: Record<Severity, number> } | null;
  events: { today: number; yesterday: number; by_severity: Record<Severity, number>; hours: number[]; hours_from: string } | null;
};
export type Count = { name: string; count: number; before: number };
export type EventAnalytics = {
  since: string;
  until: string;
  bucket: "hour" | "day";
  total: number;
  before: number;
  points: { at: string; by_severity: Record<Severity, number> }[];
  by_severity: Record<Severity, number>;
  by_type: Partial<Record<EventType, number>>;
  by_hour: number[];
  by_camera: Count[];
  by_rule: Count[];
  incidents: { opened: number; closed: number; false_positive: number; still_open: number; minutes_to_acknowledge: number | null; minutes_to_close: number | null };
};
export type CameraAnalytics = {
  camera_id: string;
  name: string;
  location: string;
  status: CameraStatus;
  events: number;
  availability: number | null;
  watched_seconds: number;
  outages: number;
  longest_outage_seconds: number;
  average_fps: number | null;
  average_latency_ms: number | null;
};
export type Report = { organization: string; timezone: string; created_at: string; created_by: string; events: EventAnalytics; cameras: { since: string; until: string; history_from: string; cameras: CameraAnalytics[] } };
