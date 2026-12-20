import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as sessionGet, POST as sessionPost } from "@/app/api/auth/session/route";
import { POST as logoutPost } from "@/app/api/auth/logout/route";
import {
  GET as proxyGet,
  POST as proxyPost,
} from "@/app/api/proxy/[...path]/route";
import { buildTargetUrl } from "@/lib/auth/proxy-allowlist";
import { sealSession, SESSION_COOKIE_NAME } from "@/lib/auth/session";

describe("BFF Route Handlers & CSRF Hardening", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    delete process.env.PVS_ALLOW_DEV_LOGIN;
  });

  it("blocks cross-origin POST requests on session, logout, and proxy (CSRF)", async () => {
    const evilSessionReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        origin: "https://attacker.example",
        "content-type": "application/json",
      },
      body: JSON.stringify({ userId: "evil" }),
    });
    const r1 = await sessionPost(evilSessionReq);
    expect(r1.status).toBe(403);

    const evilLogoutReq = new NextRequest("http://localhost:3000/api/auth/logout", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        "sec-fetch-site": "cross-site",
      },
    });
    const r2 = await logoutPost(evilLogoutReq);
    expect(r2.status).toBe(403);

    const evilProxyReq = new NextRequest(
      "http://localhost:3000/api/proxy/api/v1/runs",
      {
        method: "POST",
        headers: {
          host: "localhost:3000",
          origin: "https://evil.internal",
          "content-type": "application/json",
        },
        body: JSON.stringify({ problem_id: "P-1", title: "X" }),
      }
    );
    const r3 = await proxyPost(evilProxyReq, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(r3.status).toBe(403);
  });

  it("enforces strict proxy allowlist and rejects webhooks/mcp/traversal paths", () => {
    expect(buildTargetUrl(["api", "v1", "runs"], "")).toContain("/api/v1/runs");
    expect(buildTargetUrl(["api", "v1", "squads"], "")).toContain("/api/v1/squads");
    expect(buildTargetUrl(["api", "v1", "flags"], "")).toContain("/api/v1/flags");
    expect(buildTargetUrl(["health", "ready"], "")).toContain("/health/ready");

    // Blocked internal/unsafe routes
    expect(buildTargetUrl(["api", "v1", "webhooks", "jira"], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "mcp"], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "..", "metrics"], "")).toBeNull();
    expect(buildTargetUrl(["metrics"], "")).toBeNull();
  });

  it("sets HttpOnly cookie on same-origin dev login and reads authenticated session", async () => {
    process.env.PVS_ALLOW_DEV_LOGIN = "true";
    const loginReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        origin: "http://localhost:3000",
        "content-type": "application/json",
      },
      body: JSON.stringify({
        userId: "lead-ana",
        email: "ana@corp.internal",
        squadId: "payments",
        role: "approver",
      }),
    });
    const loginRes = await sessionPost(loginReq);
    expect(loginRes.status).toBe(200);
    const setCookie = loginRes.headers.get("set-cookie") ?? "";
    expect(setCookie).toContain(`${SESSION_COOKIE_NAME}=`);
    expect(setCookie.toLowerCase()).toContain("httponly");

    const rawToken = setCookie.split(`${SESSION_COOKIE_NAME}=`)[1]?.split(";")[0];
    const getReq = new NextRequest("http://localhost:3000/api/auth/session", {
      headers: { cookie: `${SESSION_COOKIE_NAME}=${rawToken}` },
    });
    const getRes = await sessionGet(getReq);
    const data = (await getRes.json()) as {
      authenticated: boolean;
      user: { userId: string; squadId: string; role: string } | null;
    };
    expect(data.authenticated).toBe(true);
    expect(data.user?.userId).toBe("lead-ana");
    expect(data.user?.squadId).toBe("payments");
  });

  it("injects server-side Bearer + X-Tenant-ID and strips HTTP/2-unsafe connection header on SSE", async () => {
    const sampleToken = "mock-jwt";
    const token = sealSession({
      userId: "alice",
      email: "alice@corp.internal",
      name: "Alice",
      squadId: "payments-core",
      role: "appsec",
      groups: ["pvs-payments-appsec"],
      accessToken: sampleToken,
      authMode: "oidc",
      expiresAt: Math.floor(Date.now() / 1000) + 3600,
    });

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("event: run.started\ndata: {}\n\n", {
        status: 200,
        headers: {
          "content-type": "text/event-stream",
          "x-tenant-id": "payments-core",
        },
      })
    );

    const req = new NextRequest(
      "http://localhost:3000/api/proxy/api/v1/runs/run-1/events",
      {
        method: "GET",
        headers: { cookie: `${SESSION_COOKIE_NAME}=${token}` },
      }
    );
    const res = await proxyGet(req, {
      params: Promise.resolve({ path: ["api", "v1", "runs", "run-1", "events"] }),
    });

    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("text/event-stream");
    expect(res.headers.get("connection")).toBeNull();
    expect(res.headers.get("x-accel-buffering")).toBe("no");

    const [, init] = fetchSpy.mock.calls[0]!;
    const forwardedHeaders = init?.headers as Headers;
    expect(forwardedHeaders.get("authorization")).toBe(`Bearer ${sampleToken}`);
    expect(forwardedHeaders.get("x-tenant-id")).toBe("payments-core");
  });

  it("permits /api/v1/fabric and Wave 11 Product Platform routes through the BFF allowlist", () => {
    const url = buildTargetUrl(["api", "v1", "fabric", "config"], "?paths=src/app.py");
    expect(url).toContain("/api/v1/fabric/config?paths=src/app.py");
    for (const prefix of [
      "copilot",
      "initiatives",
      "memory",
      "discovery",
      "simulations",
      "experiments",
      "specs",
      "adrs",
      "board",
      "outcomes",
      "governance",
      "idp",
    ]) {
      const target = buildTargetUrl(["api", "v1", prefix], "");
      expect(target).toContain(`/api/v1/${prefix}`);
    }
  });
});
