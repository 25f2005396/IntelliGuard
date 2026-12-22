import { Button } from "@/components/ui/button";
import { Status, type Tone } from "@/components/ui/display";
import { useAction } from "@/hooks/use-action";
import type { Review } from "@/types/api";

const REVIEWS: Record<Review, { label: string; tone: Tone }> = {
  possible: { label: "Not reviewed", tone: "info" },
  confirmed: { label: "Confirmed", tone: "ok" },
  rejected: { label: "Rejected", tone: "off" },
};
export const REVIEW_OPTIONS = [["", "All"], ...Object.entries(REVIEWS).map(([key, { label }]) => [key, label] as const)] as const;

export const ReviewStatus = ({ value, by }: { value: Review; by: string | null }) => (
  <span>
    <Status tone={REVIEWS[value].tone}>{REVIEWS[value].label}</Status>
    {by && <span className="block text-[13px] text-muted">by {by}</span>}
  </span>
);

/** Only a person decides whether a suggestion is right. */
export function ReviewButtons({ value, what, save, refresh }: { value: Review; what: string; save: (status: Review) => Promise<unknown>; refresh: string }) {
  const review = useAction<Review>({ run: save, refresh: [refresh, "audit"], success: "Review saved" });
  const set = (status: Review, text: string) => (
    <Button aria-label={`${text} ${what}`} disabled={review.isPending} onClick={() => review.mutate(status)}>{text}</Button>
  );
  return (
    <div className="flex flex-wrap gap-2">
      {value === "possible" ? <>{set("confirmed", "Confirm")}{set("rejected", "Reject")}</> : set("possible", "Undo review")}
    </div>
  );
}
