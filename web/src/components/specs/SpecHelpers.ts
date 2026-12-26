import type { FourAgentSpecReview, ProductSpecRecord } from "@/lib/api/types";

export const DEFAULT_UX_STATES = [
  "loading",
  "empty",
  "error",
  "accessibility",
  "mobile",
] as const;

export function isPopulatedReview(
  review: ProductSpecRecord["four_agent_review"]
): review is FourAgentSpecReview {
  return (
    Boolean(review) &&
    typeof review === "object" &&
    "perspectives" in review &&
    Array.isArray(review.perspectives) &&
    review.perspectives.length > 0
  );
}

export function verdictStyle(verdict: string): string {
  if (verdict === "approve") {
    return "border-emerald-500/40 bg-emerald-500/10 text-emerald-200";
  }
  if (verdict === "approve_with_conditions") {
    return "border-amber-500/40 bg-amber-500/10 text-amber-200";
  }
  return "border-rose-500/40 bg-rose-500/10 text-rose-200";
}

export function scoreColor(score: number): string {
  if (score >= 70) return "text-emerald-300";
  if (score >= 45) return "text-amber-300";
  return "text-rose-300";
}

export function scoreBarColor(score: number): string {
  if (score >= 70) return "bg-emerald-500";
  if (score >= 45) return "bg-amber-500";
  return "bg-rose-500";
}
