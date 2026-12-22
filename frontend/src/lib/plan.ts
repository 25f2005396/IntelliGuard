import type { AreaKind, Placement, Point } from "@/types/api";

export const AREA_KINDS: Record<AreaKind, string> = { restricted: "Restricted", monitored: "Monitored", other: "Other" };
/** Used until a plan has a picture. */
export const EMPTY_PLAN = { width: 1200, height: 800 };

/** The approximate view of a camera as an SVG path, in pixels of the plan. */
export function coverage({ x, y, direction, angle, reach }: Placement, width: number, height: number): string {
  const [cx, cy, r] = [x * width, y * height, reach * width];
  if (angle >= 360) return `M ${cx - r} ${cy} a ${r} ${r} 0 1 0 ${2 * r} 0 a ${r} ${r} 0 1 0 ${-2 * r} 0 Z`;
  const at = (degrees: number) => {
    const turn = (degrees * Math.PI) / 180;
    return `${(cx + r * Math.cos(turn)).toFixed(1)} ${(cy + r * Math.sin(turn)).toFixed(1)}`;
  };
  return `M ${cx.toFixed(1)} ${cy.toFixed(1)} L ${at(direction - angle / 2)} A ${r} ${r} 0 ${angle > 180 ? 1 : 0} 1 ${at(direction + angle / 2)} Z`;
}

export const centre = (points: Point[]): Point => [points.reduce((s, [x]) => s + x, 0) / points.length, points.reduce((s, [, y]) => s + y, 0) / points.length];
