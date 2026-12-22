import type { Relationship, SecurityEvent } from "@/types/api";

type GraphEvent = Pick<SecurityEvent, "id" | "camera_name" | "class_name" | "track_number" | "occurred_at">;
export type Node<E> = { event: E; x: number; y: number };
export type Edge = { relation: Relationship; from: Node<unknown>; to: Node<unknown> };
export const COLUMN = 132;
export const ROW = 76;
export const LANE_LABEL = 150;

/** One row for each tracked object or camera, and one column for each event in order of time. */
export function layout<E extends GraphEvent>(events: E[], relations: Relationship[]) {
  const sorted = [...events].sort((a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at) || a.id.localeCompare(b.id));
  const lanes: string[] = [];
  const nodes = sorted.map((event, i) => {
    const who = event.track_number === null ? "Camera" : `${event.class_name} ${event.track_number}`;
    const lane = `${who}\n${event.camera_name}`;
    if (!lanes.includes(lane)) lanes.push(lane);
    return { event, x: LANE_LABEL + COLUMN * (i + 0.5), y: ROW * (lanes.indexOf(lane) + 0.5) };
  });
  const byId = new Map(nodes.map((n) => [n.event.id, n]));
  const edges = relations.flatMap((relation) => {
    const [from, to] = [byId.get(relation.source_event_id), byId.get(relation.target_event_id)];
    return from && to ? [{ relation, from, to }] : [];
  });
  return { nodes, edges, lanes, width: LANE_LABEL + COLUMN * nodes.length, height: ROW * lanes.length };
}

/** A curve that bends upwards when both ends are in one row, so it does not run through others. */
export function curve({ from, to, relation }: Edge): string {
  const lift = from.y === to.y ? (relation.kind === "combination" ? 34 : 18) : 0;
  const middle = (from.x + to.x) / 2;
  return `M${from.x},${from.y} C${middle},${from.y - lift} ${middle},${to.y - lift} ${to.x},${to.y}`;
}
