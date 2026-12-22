import { describe, expect, it } from "vitest";
import type { Relationship } from "@/types/api";
import { curve, layout, ROW } from "./graph";

const event = (id: string, second: number, track_number: number | null, camera_name = "Gate") => ({
  id, track_number, camera_name, class_name: track_number === null ? null : "person", occurred_at: new Date(second * 1000).toISOString(),
});
const relation = (source_event_id: string, target_event_id: string, kind: Relationship["kind"] = "same_object") =>
  ({ id: source_event_id + target_event_id, source_event_id, target_event_id, kind }) as Relationship;

describe("the incident graph", () => {
  it("orders events by time and gives each object its own row", () => {
    const { nodes, lanes } = layout([event("c", 3, null), event("b", 2, 7), event("a", 1, 7)], []);
    expect(nodes.map((n) => n.event.id)).toEqual(["a", "b", "c"]);
    expect(lanes).toEqual(["person 7\nGate", "Camera\nGate"]);
    expect(nodes.map((n) => n.y)).toEqual([ROW / 2, ROW / 2, ROW * 1.5]);
  });
  it("keeps the same number at two cameras apart", () => {
    expect(layout([event("a", 1, 1), event("b", 2, 1, "Hall")], []).lanes).toHaveLength(2);
  });
  it("leaves out relations to events that are not shown", () => {
    const { edges } = layout([event("a", 1, 1), event("b", 2, 1)], [relation("a", "b"), relation("x", "b")]);
    expect(edges).toHaveLength(1);
    expect(curve(edges[0]!)).toMatch(/^M\S+ C/);
  });
});
