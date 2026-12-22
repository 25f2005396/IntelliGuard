import type { Tone } from "@/components/ui/display";
import type { Experiment, ExperimentConfig, ResearchKind } from "@/types/api";

export const KINDS: Record<ResearchKind, string> = { detection: "Detection", tracking: "Tracking", movement: "Unusual movement" };
export const KIND_OPTIONS: [string, string][] = [["", "All types"], ...(Object.entries(KINDS) as [string, string][])];
export const SPLITS = { train: "Training", val: "Validation", test: "Test" } as const;
export const APPROACHES = { nearest: "Nearest neighbours", isolation_forest: "Isolation forest" } as const;
export const EXPERIMENT_STATES: Record<Experiment["status"], { label: string; tone: Tone }> = {
  queued: { label: "Waiting", tone: "off" },
  running: { label: "Running", tone: "info" },
  done: { label: "Done", tone: "ok" },
  failed: { label: "Failed", tone: "critical" },
  cancelled: { label: "Cancelled", tone: "off" },
};

export type Measure = { label: string; about: string; kind: "share" | "count" | "number"; unit?: string; better?: "high" | "low" };
const share = (label: string, about: string, better: "high" | "low" = "high"): Measure => ({ label, about, kind: "share", better });
export const MEASURES: Record<string, Measure> = {
  map50_95: share("mAP50-95", "Average precision over ten demands on how well boxes fit."),
  map50: share("mAP50", "Average precision when boxes must cover half."),
  hota: share("HOTA", "Finding and keeping identities, both with the same weight."),
  idf1: share("IDF1", "How long people keep one identity."),
  mota: share("MOTA", "1 minus missed, false and switched, for each true box. Can be below zero."),
  deta: share("DetA", "The part of HOTA for finding."),
  assa: share("AssA", "The part of HOTA for keeping identities."),
  auroc: share("AUROC", "How well scores separate unusual from normal. 50% is guessing."),
  precision: share("Precision", "Of what was reported, the part that was right."),
  recall: share("Recall", "Of what was there, the part that was reported."),
  f1: share("F1", "Precision and recall together."),
  false_positive_rate: share("False positive rate", "Of the normal ones, the part that was reported.", "low"),
  id_switches: { label: "Identity switches", about: "How often a person got another number.", kind: "count", better: "low" },
  true_positives: { label: "Right", about: "", kind: "count" },
  false_positives: { label: "False", about: "", kind: "count", better: "low" },
  false_negatives: { label: "Missed", about: "", kind: "count", better: "low" },
  fps: { label: "Speed", about: "One at a time, without reading files.", kind: "number", unit: "per second", better: "high" },
  latency_ms: { label: "Latency, average", about: "", kind: "number", unit: "ms", better: "low" },
  latency_p95_ms: { label: "Latency, 95% below", about: "", kind: "number", unit: "ms", better: "low" },
  cpu_percent: { label: "Processor", about: "Of the whole computer.", kind: "number", unit: "%", better: "low" },
  gpu_percent: { label: "GPU", about: "", kind: "number", unit: "%", better: "low" },
  memory_mb: { label: "Memory", about: "", kind: "number", unit: "MB", better: "low" },
  gpu_memory_mb: { label: "GPU memory", about: "", kind: "number", unit: "MB", better: "low" },
  items: { label: "Items", about: "", kind: "count" },
  objects: { label: "Labels", about: "", kind: "count" },
};
/** The most telling numbers of each kind, the first one for lists. */
export const MAIN: Record<ResearchKind, string[]> = {
  detection: ["map50_95", "map50", "precision", "recall", "f1", "fps", "latency_ms", "gpu_memory_mb"],
  tracking: ["hota", "idf1", "mota", "id_switches", "precision", "recall", "fps", "latency_ms"],
  movement: ["auroc", "precision", "recall", "false_positive_rate", "f1", "latency_ms"],
};

export function formatMeasure(key: string, value: number | null | undefined): string {
  if (value === null || value === undefined) return "None";
  const measure = MEASURES[key];
  if (measure?.kind === "share") return `${(value * 100).toFixed(1)}%`;
  if (measure?.kind === "number") return `${Number(value.toFixed(1))}${measure.unit === "%" ? "" : " "}${measure.unit}`;
  return value.toLocaleString("en-GB");
}

export function describeConfig(kind: ResearchKind, c: ExperimentConfig): string {
  const parts = kind === "movement"
    ? [APPROACHES[c.approach!], `${Number((c.allowed_rate! * 100).toFixed(2))}% of normal ones may be reported`]
    : [c.model!, `from ${Math.round(c.confidence! * 100)}%`, c.device === "cpu" ? "on the processor" : ""];
  if ((c.frame_step ?? 1) > 1) parts.push(`every ${c.frame_step} pictures`);
  return parts.filter(Boolean).join(", ");
}

/** Results can be compared only on exactly the same data. */
export const sameData = ({ dataset_id, config }: Pick<Experiment, "dataset_id" | "config">) =>
  [dataset_id, config.split, config.limit, config.limit ? config.seed : ""].join("|");

/** Positions of the best values, as people read them. None when all look equal. */
export function best(key: string, values: (number | null | undefined)[]): number[] {
  const known = values.filter((v): v is number => typeof v === "number");
  const better = MEASURES[key]?.better;
  if (!better || new Set(known.map((v) => formatMeasure(key, v))).size < 2) return [];
  const top = formatMeasure(key, better === "high" ? Math.max(...known) : Math.min(...known));
  return values.flatMap((v, i) => (typeof v === "number" && formatMeasure(key, v) === top ? [i] : []));
}
