import { expect, test } from "vitest";
import type { Point } from "@/types/api";
import { addCorner, arrow, LINE, MAX_POINTS, movePoint, RECTANGLE, shapeProblem } from "./shapes";

test("a new corner goes to the nearest side", () => {
  expect(addCorner(RECTANGLE, [0.5, 0.35], 16 / 9)).toEqual([[0.3, 0.4], [0.5, 0.35], [0.7, 0.4], [0.7, 0.9], [0.3, 0.9]]);
  expect(addCorner(RECTANGLE, [0.25, 0.6], 16 / 9).at(-1)).toEqual([0.25, 0.6]);
  const three: Point[] = [[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]];
  for (const point of [[0.5, 0.05], [0.95, 0.5], [0.1, 0.8], [0.5, 0.5]] as Point[])
    expect(shapeProblem("zone", addCorner(three, point, 1))).toBeNull();
});

test("the number of corners is limited", () => {
  let points = RECTANGLE;
  for (let i = 0; i < 30; i++) points = addCorner(points, [0.31 + i / 100, 0.4], 1);
  expect(points).toHaveLength(MAX_POINTS);
});

test("points stay inside the picture", () => {
  expect(movePoint(LINE, 1, [1.4, -2])).toEqual([[0.3, 0.7], [1, 0]]);
});

test("impossible shapes are explained", () => {
  expect(shapeProblem("zone", RECTANGLE)).toBeNull();
  expect(shapeProblem("zone", RECTANGLE.slice(0, 2))).toMatch("three corners");
  expect(shapeProblem("zone", [[0, 0], [1, 1], [1, 0], [0, 1]])).toMatch("cross itself");
  expect(shapeProblem("zone", [[0.1, 0.1], [0.11, 0.1], [0.11, 0.11]])).toMatch("too small");
  expect(shapeProblem("boundary", LINE)).toBeNull();
  expect(shapeProblem("boundary", [[0.5, 0.5], [0.51, 0.5]])).toMatch("too short");
});

test("the arrow points to the side the server calls forward", () => {
  // backend/app/rules: side_of(start, end, point) is above zero there.
  const tip = arrow([[0.2, 0.5], [0.8, 0.5]], 100, 100, 10);
  expect([tip.x, tip.y]).toEqual([50, 50]);
  expect(tip.dx).toBeCloseTo(0);
  expect(tip.dy).toBeCloseTo(10);
});
