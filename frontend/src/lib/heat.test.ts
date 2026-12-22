import { expect, test } from "vitest";
import { changeColor, CHANGE, changes, duration, HEAT, heatColor, heatLimits } from "./heat";
import { coverage } from "./plan";

test("colours follow the rank of a value, so one busy cell does not hide the others", () => {
  const values = [0, 1, 2, 3, 4, 10_000];
  const limits = heatLimits(values);
  expect(limits).toEqual([1, 2, 3, 4, 10_000]);
  expect(values.map((v) => heatColor(v, limits))).toEqual([null, ...HEAT]);
  expect(heatColor(1, heatLimits([0, 0]))).toBeNull();
});

test("a period that is only longer shows no change", () => {
  expect(changes([2, 4], [1, 2])).toEqual([0, 0]);
  const [less, more] = changes([1, 3], [3, 1]);
  expect([less, more]).toEqual([-0.5, 0.5]);
  expect(changeColor(more!, 0.5)).toBe(CHANGE[4]);
  expect(changeColor(less!, 0.5)).toBe(CHANGE[0]);
  expect(changeColor(0.01, 0.5)).toBe(CHANGE[2]);
});

test("durations are short", () => {
  expect([4.23, 45, 90, 3700].map(duration)).toEqual(["4.2 s", "45 s", "2 min", "1 h 2 min"]);
});

test("the view of a camera is a slice around its direction", () => {
  const camera = { camera_id: "a", x: 0.5, y: 0.5, direction: 0, angle: 90, reach: 0.1 };
  expect(coverage(camera, 1000, 500)).toBe("M 500.0 250.0 L 570.7 179.3 A 100 100 0 0 1 570.7 320.7 Z");
  expect(coverage({ ...camera, angle: 360 }, 1000, 500)).toContain("a 100 100 0 1 0 200 0");
});
