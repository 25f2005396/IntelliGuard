import type { Tone } from "@/components/ui/display";
import type { EventType, IncidentStatus, SecurityEvent, Severity } from "@/types/api";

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
export const EVENT_TYPES: Record<EventType, string> = {
  zone_entry: "Restricted zone entry",
  loitering: "Loitering",
  boundary_crossing: "Boundary crossing",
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
};

const END_REASONS: Record<string, string> = {
  left: "Left the zone",
  lost: "No longer visible",
  rule_changed: "The zone was changed",
  camera_stopped: "The camera stopped",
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
