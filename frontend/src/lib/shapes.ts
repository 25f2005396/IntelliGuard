import type { Point } from "@/types/api";

/** Editing of zones and lines. Points are fractions of the picture; `aspect` is its width divided by its height. */
export const MAX_POINTS = 20;

const clamp = (v: number) => Math.min(1, Math.max(0, Math.round(v * 10_000) / 10_000));
export const toPoint = (x: number, y: number): Point => [clamp(x), clamp(y)];

export const RECTANGLE: Point[] = [[0.3, 0.4], [0.7, 0.4], [0.7, 0.9], [0.3, 0.9]];
export const LINE: Point[] = [[0.3, 0.7], [0.7, 0.7]];

export const movePoint = (points: Point[], index: number, [x, y]: Point) =>
  points.map((p, i) => (i === index ? toPoint(x, y) : p));

function distanceToSegment([px, py]: Point, [ax, ay]: Point, [bx, by]: Point, aspect: number) {
  const [dx, dy] = [(bx - ax) * aspect, by - ay];
  const [ex, ey] = [(px - ax) * aspect, py - ay];
  const along = Math.min(1, Math.max(0, (ex * dx + ey * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(ex - along * dx, ey - along * dy);
}

/** Adds a corner to the nearest side, so a click never tangles the outline. */
export function addCorner(points: Point[], [x, y]: Point, aspect: number): Point[] {
  const point = toPoint(x, y);
  if (points.length >= MAX_POINTS) return points;
  if (points.length < 3) return [...points, point];
  let [best, nearest] = [0, Infinity];
  points.forEach((start, i) => {
    const distance = distanceToSegment(point, start, points[(i + 1) % points.length]!, aspect);
    if (distance < nearest) [best, nearest] = [i, distance];
  });
  return points.toSpliced(best + 1, 0, point);
}

const side = ([ax, ay]: Point, [bx, by]: Point, [px, py]: Point) => (bx - ax) * (py - ay) - (by - ay) * (px - ax);

function crossesItself(points: Point[]) {
  const sides = points.map((p, i) => [p, points[(i + 1) % points.length]!] as const);
  return sides.some(([a, b], i) =>
    sides.some(([c, d], j) => {
      const neighbours = j <= i + 1 || (i === 0 && j === sides.length - 1);
      return !neighbours && side(a, b, c) * side(a, b, d) <= 0 && side(c, d, a) * side(c, d, b) <= 0;
    }),
  );
}

const area = (points: Point[]) =>
  Math.abs(points.reduce((sum, [x, y], i) => {
    const [nx, ny] = points[(i + 1) % points.length]!;
    return sum + x * ny - nx * y;
  }, 0)) / 2;

/** What is wrong with a shape, or null. The server checks the same. */
export function shapeProblem(kind: "zone" | "boundary", points: Point[]): string | null {
  if (kind === "boundary") {
    if (points.length < 2) return "Mark both ends of the line on the picture.";
    const [[ax, ay], [bx, by]] = points as [Point, Point];
    return Math.hypot(bx - ax, by - ay) < 0.03 ? "The line is too short." : null;
  }
  if (points.length < 3) return "Mark at least three corners on the picture.";
  if (crossesItself(points)) return "The outline must not cross itself.";
  return area(points) < 0.0005 ? "The zone is too small." : null;
}

export const toPath = (points: Point[], width: number, height: number) =>
  points.map(([x, y]) => `${x * width},${y * height}`).join(" ");

/** From the middle of a line towards the side that "forward" leads to, in pixels. */
export function arrow([[ax, ay], [bx, by]]: [Point, Point], width: number, height: number, length: number) {
  const [dx, dy] = [(bx - ax) * width, (by - ay) * height];
  const size = Math.hypot(dx, dy) || 1;
  return { x: ((ax + bx) / 2) * width, y: ((ay + by) / 2) * height, dx: (-dy / size) * length, dy: (dx / size) * length };
}
