import { expect, test } from "vitest";
import { describeAction, describeDetails, describeDevice, formatBytes, formatDateTime, formatDuration } from "./format";

test("timestamps use the configured timezone", () => {
  const iso = "2026-12-22T20:00:00Z";
  expect(formatDateTime(iso, "UTC")).toBe("22 Dec 2026 20:00:00");
  expect(formatDateTime(iso, "Asia/Kolkata")).toBe("23 Dec 2026 01:30:00");
  expect(formatDateTime(null, "UTC")).toBe("Never");
});

test("sizes and durations", () => {
  expect(formatBytes(6 * 1024 ** 3)).toBe("6.0 GB");
  expect(formatBytes(90 * 1024 ** 2)).toBe("90 MB");
  expect(formatBytes(300_000)).toBe("293 KB");
  expect(formatDuration("2026-01-01T00:00:00Z", "2026-01-01T03:07:00Z")).toBe("3h 7m");
  expect(formatDuration("2026-01-01T00:00:00Z", "2026-01-03T05:00:00Z")).toBe("2d 5h");
});

test("audit text", () => {
  expect(describeAction("auth.login", "failure")).toBe("Sign-in failed");
  expect(describeAction("new.action", "success")).toBe("new.action");
  expect(describeDetails({ timezone: { from: "UTC", to: "Asia/Kolkata" }, removed: [] })).toBe(
    "timezone: UTC → Asia/Kolkata",
  );
});

test("devices", () => {
  expect(describeDevice("Mozilla/5.0 (Windows NT 10.0) Chrome/140 Safari/537 Edg/140")).toBe("Edge on Windows");
  expect(describeDevice(null)).toBe("Unknown device");
});
