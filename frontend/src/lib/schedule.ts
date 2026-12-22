import type { TimeWindow } from "@/types/api";

export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** For example "Mon to Fri, 18:00 to 08:00" or "Sat, Sun, all day". */
export function describeWindow({ days, start, end }: TimeWindow): string {
  const sorted = [...days].sort((a, b) => a - b);
  const unbroken = sorted.length > 2 && sorted.at(-1)! - sorted[0]! === sorted.length - 1;
  const names = sorted.length === 7 ? "Every day" : unbroken ? `${DAYS[sorted[0]!]} to ${DAYS[sorted.at(-1)!]}` : sorted.map((d) => DAYS[d]).join(", ");
  return `${names}, ${start === end ? "all day" : `${start} to ${end}`}`;
}
