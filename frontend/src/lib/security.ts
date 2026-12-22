import type { Tone } from "@/components/ui/display";
import type { ActivityKind, CorrelationRule, EventType, IncidentStatus, Relationship, SecurityEvent, Severity, Verdict } from "@/types/api";

/** Most serious first. */
export const SEVERITIES: Record<Severity, { label: string; tone: Tone }> = {
  critical: { label: "Critical", tone: "critical" },
  high: { label: "High", tone: "high" },
  medium: { label: "Medium", tone: "medium" },
  low: { label: "Low", tone: "info" },
  informational: { label: "Informational", tone: "info" },
};
export const STATUSES: Record<IncidentStatus, string> = {
  new: "New",
  acknowledged: "Acknowledged",
  investigating: "Under investigation",
  resolved: "Resolved",
  false_positive: "False positive",
};
/** `seconds` is suggested as the limit. Null when the activity is a moment. */
export const ACTIVITIES: Record<ActivityKind, { label: string; seconds: number | null; limit?: string; items?: boolean; about: string }> = {
  fall: { label: "Possible fall", seconds: null, about: "Someone goes down quickly and stays down for a second." },
  running: { label: "Running", seconds: 2, limit: "Report after running for, seconds", about: "Speed is estimated from the picture." },
  inactivity: { label: "No movement", seconds: 60, limit: "Report after no movement for, seconds", about: "Someone stays in one place without moving. Working quietly looks the same." },
  sudden_movement: { label: "Sudden movement", seconds: null, about: "Experimental. Arms or legs move very fast after a calm moment. It does not recognise fighting." },
  unattended_item: { label: "Unattended item", seconds: 60, limit: "Report after standing alone for, seconds", items: true, about: "A bag, laptop or phone stays where it is with nobody close by." },
  item_removed: { label: "Item removed", seconds: 5, limit: "Report after missing for, seconds", items: true, about: "A bag, laptop or phone that stood still is gone, and nothing covers its place." },
};
const ITEMS = ["backpack", "handbag", "suitcase", "laptop", "phone"];
export const isItem = (name: string) => ITEMS.includes(name);
/** These have no duration. */
export const MOMENTS: EventType[] = ["boundary_crossing", "sudden_movement", "item_removed", "anomaly"];

export const EVENT_TYPES: Record<EventType, string> = {
  zone_entry: "Restricted zone entry",
  loitering: "Loitering",
  boundary_crossing: "Boundary crossing",
  ...(Object.fromEntries(Object.entries(ACTIVITIES).map(([key, { label }]) => [key, label])) as Record<ActivityKind, string>),
  anomaly: "Unusual movement",
  camera_offline: "Camera offline",
};

const options = <T extends string>(all: string, names: Record<T, string>) =>
  [["", all], ...(Object.entries(names) as [T, string][])] as [string, string][];
export const SEVERITY_OPTIONS: [string, string][] = [
  ["", "All severities"],
  ...Object.entries(SEVERITIES).map(([key, { label }]) => [key, label] as [string, string]),
];
export const STATUS_OPTIONS: [string, string][] = [["open", "Open"], ...options("All statuses", STATUSES)];
export const EVENT_OPTIONS = options("All types", EVENT_TYPES);

export const GROUPING: Record<string, string> = {
  opened: "Opened this incident",
  same_object: "Same tracked object as an earlier event",
  same_camera: "Same camera, shortly after an earlier event",
  combination: "Completes a correlation rule across linked cameras",
};
export const RELATIONS: Record<Relationship["kind"], string> = {
  same_object: "Same object",
  same_camera: "Same camera",
  repeat: "Repeated",
  combination: "Correlation rule",
};
export const SCOPES: Record<CorrelationRule["scope"], string> = {
  same_object: "The same object",
  same_camera: "The same camera",
  linked_cameras: "Linked cameras",
};
export const VERDICTS: Record<Verdict, string> = {
  valid: "Right",
  false_positive: "Wrong",
  needs_review: "Needs review",
  missed: "Missed",
};

const END_REASONS: Record<string, string> = {
  left: "Left the zone",
  lost: "No longer visible",
  over: "It was over",
  rule_changed: "The rule was changed",
  camera_stopped: "The camera stopped",
  back_online: "The camera came back",
  unknown: "Unknown, the server stopped",
};
export const describeEnd = (reason: string | null) => END_REASONS[reason ?? ""] ?? "Unknown";

const EVIDENCE_ERRORS: Record<string, string> = {
  storage_full: "The disk of the server is almost full.",
  busy: "Too many clips were being recorded at once.",
  no_pictures: "The camera sent no pictures at that moment.",
  interrupted: "Recording was interrupted.",
  encoder_missing: "The server cannot write video files.",
};

/** Says why evidence is missing. Null when everything is there. */
export function describeEvidence(event: Pick<SecurityEvent, "evidence_status" | "evidence_error">): string | null {
  const reason = EVIDENCE_ERRORS[event.evidence_error ?? ""] ?? "The files could not be written.";
  switch (event.evidence_status) {
    case "ready":
      return null;
    case "none":
      return "There is no picture or clip for this kind of event.";
    case "pending":
      return "The clip is still being recorded.";
    case "partial":
      return `Part of the evidence is missing. ${reason}`;
    case "failed":
      return `No evidence was recorded. ${reason}`;
    case "expired":
      return "The evidence was removed after its retention period.";
  }
}
