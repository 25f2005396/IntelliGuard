/** Colours for amounts. One hue from dark to light, so more always looks brighter. */
export const HEAT = ["#0e3d7e", "#1757ac", "#2370cd", "#6aabf1", "#b6d5f8"];
/** Less, about the same, more. */
export const CHANGE = ["#338ced", "#1757ac", "#383f4b", "#8e3a40", "#eb6263"];

/** Upper limits of equally filled groups of the cells with any value, so one busy corner does not hide the rest. */
export function heatLimits(values: number[]): number[] {
  const used = values.filter((v) => v > 0).sort((a, b) => a - b);
  if (!used.length) return [];
  return HEAT.map((_, i) => used[Math.min(used.length - 1, Math.ceil(((i + 1) / HEAT.length) * used.length) - 1)]!);
}

export function heatColor(value: number, limits: number[]): string | null {
  if (value <= 0 || !limits.length) return null;
  const group = limits.findIndex((limit) => value <= limit);
  return HEAT[group < 0 ? HEAT.length - 1 : group]!;
}

/** Compares shares of the total, so a longer or busier period does not look like a change of place. */
export function changes(now: number[], before: number[]): number[] {
  const total = (values: number[]) => values.reduce((a, b) => a + b, 0) || 1;
  const [a, b] = [total(now), total(before)];
  return now.map((v, i) => v / a - before[i]! / b);
}

export function changeColor(change: number, largest: number): string | null {
  if (!largest || change === 0) return null;
  const share = change / largest;
  if (Math.abs(share) < 0.1) return CHANGE[2]!;
  return CHANGE[share > 0 ? (share > 0.5 ? 4 : 3) : share < -0.5 ? 0 : 1]!;
}

export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
