import { describe, expect, it } from "vitest";
import { best, describeConfig, formatMeasure, sameData } from "./research";

const config = { split: "test", model: "yolo26s", confidence: 0.35, device: "cpu", limit: 0, seed: 1 } as const;

describe("research", () => {
  it("formats by kind of measure", () => {
    expect(formatMeasure("map50", 0.9675)).toBe("96.8%");
    expect(formatMeasure("mota", -0.028)).toBe("-2.8%");
    expect(formatMeasure("fps", 56.62)).toBe("56.6 per second");
    expect(formatMeasure("id_switches", 1073)).toBe("1,073");
    expect(formatMeasure("auroc", null)).toBe("None");
  });
  it("describes settings", () => {
    expect(describeConfig("detection", config)).toBe("yolo26s, from 35%, on the processor");
    expect(describeConfig("tracking", { ...config, device: "auto", frame_step: 3 })).toBe("yolo26s, from 35%, every 3 pictures");
    expect(describeConfig("movement", { split: "test", approach: "nearest", allowed_rate: 0.005, limit: 0, seed: 1 })).toBe("Nearest neighbours, 0.5% of normal ones may be reported");
  });
  it("compares only the same data", () => {
    const a = { dataset_id: "a", config };
    expect(sameData(a)).toBe(sameData({ ...a, config: { ...config, seed: 2, confidence: 0.5 } }));
    expect(sameData({ ...a, config: { ...config, limit: 50 } })).not.toBe(sameData({ ...a, config: { ...config, limit: 50, seed: 2 } }));
    expect(sameData(a)).not.toBe(sameData({ ...a, config: { ...config, split: "val" } }));
  });
  it("marks the best, low or high", () => {
    expect(best("map50", [0.5, 0.9, null, 0.9])).toEqual([1, 3]);
    expect(best("latency_ms", [5, 9])).toEqual([0]);
    expect(best("latency_ms", [0.31, 0.32, 9])).toEqual([0, 1]);
    expect(best("map50", [0.5, 0.5])).toEqual([]);
    expect(best("objects", [1, 2])).toEqual([]);
  });
});
