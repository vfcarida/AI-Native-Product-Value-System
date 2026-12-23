import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as proxyGet, POST as proxyPost } from "@/app/api/proxy/[...path]/route";
import { extractErrorDetail, pvsApi, PvsApiError } from "@/lib/api/client";
import { sealSession, SESSION_COOKIE_NAME, type WebSession } from "@/lib/auth/session";

function makeSessionCookie(overrides: Partial<WebSession> = {}): string {
  const session: WebSession = {
    userId: "eng-1",
    email: "eng@corp.internal",
    name: "Staff Engineer",
    squadId: "platform-core",
    role: "platform_admin",
    groups: ["pvs-role-platform-admin"],
    authMode: "dev",
    expiresAt: Math.floor(Date.now() / 1000) + 3600,
    ...overrides,
  };
  return sealSession(session);
}

describe("Portal API Client & BFF Proxy Edge Cases", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    delete process.env.PVS_API_KEY;
    delete process.env.PVS_ALLOW_DEV_LOGIN;
  });

  it("extracts error details across FastAPI strings, validation arrays, nested objects, and fallbacks", () => {
    expect(extractErrorDetail({ detail: "Quota exceeded" }, "fallback")).toEqual({
      detail: "Quota exceeded",
    });

    expect(
      extractErrorDetail(
        {
          detail: [
            { loc: ["body", "title"], msg: "Field required" },
            { loc: ["query", "limit"], msg: "must be >= 1" },
          ],
        },
        "fallback"
      )
    ).toEqual({
      detail: "title: Field required; query.limit: must be >= 1",
      code: "validation_error",
    });

    expect(
      extractErrorDetail(
        { detail: { message: "Hard budget cap hit", error_code: "FINOPS_402" } },
        "fallback"
      )
    ).toEqual({
      detail: "Hard budget cap hit",
      code: "FINOPS_402",
    });

    expect(extractErrorDetail({ error: "Upstream error" }, "fallback")).toEqual({
      detail: "Upstream error",
    });
    expect(extractErrorDetail({ message: "Gateway timeout" }, "fallback")).toEqual({
      detail: "Gateway timeout",
    });
    expect(extractErrorDetail(null, "Default failure")).toEqual({
      detail: "Default failure",
    });
  });

  it("throws structured PvsApiError with status and code on failed JSON responses", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: { message: "Daily spend limit reached", error_code: "BUDGET_HARD_CAP" },
        }),
        { status: 402, headers: { "content-type": "application/json" } }
      )
    );

    await expect(pvsApi.listRuns({ status: "running", limit: 10 })).rejects.toMatchObject({
      name: "PvsApiError",
      status: 402,
      detail: "Daily spend limit reached",
      code: "BUDGET_HARD_CAP",
    });
    expect(new PvsApiError(500, "boom").message).toBe("PVS API HTTP 500: boom");
  });

  it("builds properly encoded audit export URLs and evaluates flags with JSON attributes", async () => {
    expect(pvsApi.getAuditExportUrl("csv", "run")).toBe(
      "/api/proxy/api/v1/audit/export?export_format=csv&resource_type=run"
    );
    expect(pvsApi.getAuditExportUrl("json")).toBe(
      "/api/proxy/api/v1/audit/export?export_format=json"
    );

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          flag_key: "rollout/v7",
          enabled: true,
          value: true,
          reason: "targeting_rule",
        }),
        { status: 200, headers: { "content-type": "application/json" } }
      )
    );

    const result = await pvsApi.evaluateFlag("rollout/v7", "user-42", { tier: "enterprise" });
    expect(result.enabled).toBe(true);
    const [calledUrl] = fetchSpy.mock.calls[0]!;
    expect(String(calledUrl)).toContain("/api/proxy/api/v1/flags/rollout%2Fv7/evaluate?");
    expect(String(calledUrl)).toContain("user_id=user-42");
  });

  it("rejects non-allowlisted backend paths with HTTP 400 before checking session", async () => {
    const req = new NextRequest("http://localhost:3000/api/proxy/metrics", {
      method: "GET",
    });
    const res = await proxyGet(req, {
      params: Promise.resolve({ path: ["metrics"] }),
    });
    expect(res.status).toBe(400);
  });

  it("rejects proxy payloads larger than 1 MiB with HTTP 413", async () => {
    const token = makeSessionCookie();
    const req = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        origin: "http://localhost:3000",
        cookie: `${SESSION_COOKIE_NAME}=${token}`,
        "content-length": String(1_048_577),
        "content-type": "application/json",
      },
      body: JSON.stringify({ title: "too big" }),
    });
    const res = await proxyPost(req, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(res.status).toBe(413);
  });

  it("forwards server-side PVS_API_KEY only for authenticated dev sessions when dev login is enabled", async () => {
    const syntheticKey = ["dev", "proxy", "key", "test"].join("-");
    process.env.PVS_API_KEY = syntheticKey;
    process.env.PVS_ALLOW_DEV_LOGIN = "true";

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ runs: [] }), {
        status: 200,
        headers: {
          "content-type": "application/json",
          "x-request-id": "req-abc",
        },
      })
    );

    const token = makeSessionCookie({ authMode: "dev", squadId: "squad-alpha" });
    const req = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "GET",
      headers: { cookie: `${SESSION_COOKIE_NAME}=${token}` },
    });
    const res = await proxyGet(req, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("x-request-id")).toBe("req-abc");
    expect(res.headers.get("cache-control")).toBe("no-store");

    const [, init] = fetchSpy.mock.calls[0]!;
    const forwardedHeaders = init?.headers as Headers;
    expect(forwardedHeaders.get("x-api-key")).toBe(syntheticKey);
    expect(forwardedHeaders.get("x-tenant-id")).toBe("squad-alpha");
  });

  it("returns 204 when an upstream fetch is aborted by the client", async () => {
    const abortErr = new Error("Client closed connection");
    abortErr.name = "AbortError";
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(abortErr);

    const token = makeSessionCookie();
    const req = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "GET",
      headers: { cookie: `${SESSION_COOKIE_NAME}=${token}` },
    });
    const res = await proxyGet(req, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(res.status).toBe(204);
  });
});
