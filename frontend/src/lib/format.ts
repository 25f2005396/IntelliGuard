/** Every timestamp is shown in the timezone configured in System Settings. */
export function formatDateTime(iso: string | null, timeZone: string): string {
  if (!iso) return "Never";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone,
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  })
    .format(new Date(iso))
    .replace(",", "");
}

export function formatBytes(bytes: number): string {
  const gb = bytes / 1024 ** 3;
  if (gb >= 1) return `${gb.toFixed(1)} GB`;
  const mb = bytes / 1024 ** 2;
  return mb >= 1 ? `${Math.round(mb)} MB` : `${Math.ceil(bytes / 1024)} KB`;
}

export function formatDuration(fromIso: string, toIso: string): string {
  const minutes = Math.max(0, Math.floor((Date.parse(toIso) - Date.parse(fromIso)) / 60_000));
  const [days, hours, mins] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24, minutes % 60];
  if (days) return `${days}d ${hours}h`;
  return hours ? `${hours}h ${mins}m` : `${mins}m`;
}

const ACTIONS: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.logout": "Signed out",
  "auth.change_password": "Changed password",
  "auth.request_reset": "Asked for a password link",
  "auth.set_password": "Set password from link",
  "auth.revoke_session": "Ended a session",
  "auth.refresh_reuse": "Reused session token blocked",
  "users.create": "Created user",
  "users.update": "Updated user",
  "users.password_link": "Issued password link",
  "users.revoke_sessions": "Signed user out everywhere",
  "roles.update_permissions": "Changed role permissions",
  "settings.update": "Changed settings",
  "cameras.create": "Added camera",
  "cameras.update": "Edited camera",
  "cameras.delete": "Removed camera",
  "cameras.connect": "Started camera",
  "cameras.disconnect": "Stopped camera",
  "camera_groups.create": "Added camera group",
  "camera_groups.update": "Renamed camera group",
  "camera_groups.delete": "Removed camera group",
  "videos.upload": "Uploaded video",
  "zones.create": "Added zone",
  "zones.update": "Edited zone",
  "zones.delete": "Removed zone",
  "boundaries.create": "Added boundary",
  "boundaries.update": "Edited boundary",
  "boundaries.delete": "Removed boundary",
  "activity_rules.create": "Added activity rule",
  "activity_rules.update": "Edited activity rule",
  "activity_rules.delete": "Removed activity rule",
  "floor_plans.create": "Added floor plan",
  "floor_plans.update": "Edited floor plan",
  "floor_plans.picture": "Changed floor plan picture",
  "floor_plans.layout": "Changed floor plan layout",
  "floor_plans.delete": "Removed floor plan",
  "reports.export": "Exported report",
  "system.forget_errors": "Cleared error list",
  "datasets.register": "Registered dataset",
  "datasets.update": "Edited dataset",
  "datasets.delete": "Removed dataset",
  "experiments.start": "Started experiment",
  "experiments.cancel": "Cancelled experiment",
  "experiments.delete": "Removed experiment",
  "camera_links.create": "Linked cameras",
  "camera_links.update": "Edited camera link",
  "camera_links.delete": "Removed camera link",
  "associations.review": "Reviewed movement",
  "identities.create": "Enrolled person",
  "identities.update": "Edited enrolled person",
  "identities.enrol": "Added portrait",
  "identities.forget_faces": "Deleted face data",
  "identities.delete": "Removed enrolled person",
  "identities.review": "Reviewed sighting",
  "schedules.create": "Added schedule",
  "schedules.update": "Edited schedule",
  "schedules.delete": "Removed schedule",
  "incidents.create": "Opened incident by hand",
  "incidents.priority": "Changed incident priority",
  "correlation_rules.create": "Added correlation rule",
  "correlation_rules.update": "Edited correlation rule",
  "correlation_rules.delete": "Removed correlation rule",
  "anomalies.calibrate": "Set movement baseline",
  "anomalies.settings": "Changed unusual movement settings",
  "feedback.judge": "Judged event",
  "feedback.missed": "Reported missed event",
  "incidents.status": "Changed incident status",
  "incidents.acknowledge_alert": "Acknowledged alert",
  "incidents.note": "Added note",
  "incidents.assign": "Assigned incident",
  "incidents.confirm": "Confirmed incident",
  "incidents.keep_evidence": "Changed evidence removal",
  "evidence.view": "Viewed evidence",
  "evidence.download": "Downloaded evidence",
};
const FAILED: Record<string, string> = {
  "auth.login": "Sign-in failed",
  "auth.change_password": "Password change failed",
};

export function describeAction(action: string, outcome: "success" | "failure"): string {
  return (outcome === "failure" && FAILED[action]) || ACTIONS[action] || action;
}

const plain = (value: unknown): string =>
  value && typeof value === "object" && !Array.isArray(value)
    ? Object.entries(value).map(([key, v]) => `${key.replaceAll("_", " ")} ${v}`).join(", ") || "none"
    : String(value ?? "none");

/** Turns audit details such as {"role": {"from": "a", "to": "b"}} into text. */
export function describeDetails(details: Record<string, unknown>): string {
  return Object.entries(details)
    .filter(([, value]) => !(Array.isArray(value) && value.length === 0))
    .map(([key, value]) => {
      const name = key.replaceAll("_", " ");
      if (value && typeof value === "object" && "from" in value && "to" in value)
        return `${name}: ${plain(value.from)} → ${plain(value.to)}`;
      return `${name}: ${Array.isArray(value) ? value.join(", ") : String(value).replaceAll("_", " ")}`;
    })
    .join("; ");
}

export function describeDevice(userAgent: string | null): string {
  if (!userAgent) return "Unknown device";
  const browser =
    [["Edg/", "Edge"], ["Firefox/", "Firefox"], ["Chrome/", "Chrome"], ["Safari/", "Safari"]].find(
      ([token]) => userAgent.includes(token!),
    )?.[1] ?? "Unknown browser";
  const system =
    [["Windows", "Windows"], ["Android", "Android"], ["iPhone", "iPhone"], ["Mac OS", "macOS"], ["Linux", "Linux"]].find(
      ([token]) => userAgent.includes(token!),
    )?.[1] ?? "unknown system";
  return `${browser} on ${system}`;
}

/** For datetime-local fields: the time as clocks in that timezone show it. */
export function toLocal(date: Date, timeZone: string): string {
  return new Intl.DateTimeFormat("sv-SE", { timeZone, dateStyle: "short", timeStyle: "medium" }).format(date).replace(" ", "T");
}

/** The moment at which clocks in that timezone show this time. */
export function fromLocal(local: string, timeZone: string): string {
  const wanted = Date.parse(`${local}Z`);
  let guess = wanted;
  // The second round corrects the hours around a change of the clocks.
  for (let i = 0; i < 2; i++) guess += wanted - Date.parse(`${toLocal(new Date(guess), timeZone)}Z`);
  return new Date(guess).toISOString();
}

/** For short periods: "4.2 s" or "3 min 20 s". */
export function formatSeconds(from: string, to: string): string {
  const seconds = Math.max(0, (Date.parse(to) - Date.parse(from)) / 1000);
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  return `${Math.floor(seconds / 60)} min ${Math.floor(seconds % 60)} s`;
}
