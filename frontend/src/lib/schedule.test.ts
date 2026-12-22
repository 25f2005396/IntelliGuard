import { expect, test } from "vitest";
import { describeWindow } from "./schedule";

test("time windows read naturally", () => {
  expect(describeWindow({ days: [4, 0, 1, 2, 3], start: "18:00", end: "08:00" })).toBe("Mon to Fri, 18:00 to 08:00");
  expect(describeWindow({ days: [5, 6], start: "00:00", end: "00:00" })).toBe("Sat, Sun, all day");
  expect(describeWindow({ days: [0, 2, 4], start: "09:00", end: "10:00" })).toBe("Mon, Wed, Fri, 09:00 to 10:00");
  expect(describeWindow({ days: [0, 1, 2, 3, 4, 5, 6], start: "09:00", end: "10:00" })).toBe("Every day, 09:00 to 10:00");
});
