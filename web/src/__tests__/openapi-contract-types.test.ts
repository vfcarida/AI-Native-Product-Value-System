import { describe, expect, it, vi } from "vitest";
import {
  buildProxyUrl,
  CORE_CONTRACT_PATHS,
  typedProxyGet,
  type ApiJsonResponse,
  type ApiPath,
} from "@/lib/api/typed-contract";
import {
  DEFAULT_UX_STATES,
  isPopulatedReview,
  scoreBarColor,
  scoreColor,
  verdictStyle,
} from "@/components/specs/SpecHelpers";

describe("OpenAPI Generated Typed Contract Layer (OPP-09)", () => {
  it("exposes compile-time verified core control-plane endpoints via /api/proxy/*", () => {
    const paths: ApiPath[] = Object.values(CORE_CONTRACT_PATHS);
    expect(paths.length).toBeGreaterThanOrEqual(14);
    expect(buildProxyUrl(CORE_CONTRACT_PATHS.runs, { limit: 10 })).toBe(
      "/api/proxy/api/v1/runs?limit=10"
    );
    expect(buildProxyUrl(CORE_CONTRACT_PATHS.healthReady)).toBe(
      "/api/proxy/health/ready"
    );
  });

  it("performs typedProxyGet through Zero-Token BFF proxy", async () => {
    const mockPayload: ApiJsonResponse<"/health/ready", "get"> = {
      status: "ok",
    };
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(mockPayload), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    try {
      const result = await typedProxyGet("/health/ready");
      expect(result).toEqual(mockPayload);
      expect(fetchSpy).toHaveBeenCalledWith(
        "/api/proxy/health/ready",
        expect.objectContaining({ method: "GET", cache: "no-store" })
      );
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("renders modularized Spec Studio helpers deterministically", () => {
    expect(DEFAULT_UX_STATES).toContain("accessibility");
    expect(verdictStyle("approve")).toContain("emerald");
    expect(verdictStyle("approve_with_conditions")).toContain("amber");
    expect(verdictStyle("reject")).toContain("rose");
    expect(scoreColor(85)).toContain("emerald");
    expect(scoreColor(55)).toContain("amber");
    expect(scoreColor(20)).toContain("rose");
    expect(scoreBarColor(80)).toContain("emerald");
    expect(isPopulatedReview({})).toBe(false);
    expect(
      isPopulatedReview({
        reviewed_at: "2026-12-26T00:00:00Z",
        overall_recommendation: "approve",
        perspectives: [
          {
            agent: "architect",
            perspective: "Architecture",
            verdict: "approve",
            findings: [],
          },
        ],
      })
    ).toBe(true);
  });
});
