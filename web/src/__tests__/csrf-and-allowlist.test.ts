import { NextRequest } from "next/server";
import { afterEach, describe, expect, it } from "vitest";
import { assertSameOrigin, resolveExternalOrigin } from "@/lib/auth/csrf";
import { buildTargetUrl, getBackendBaseUrl } from "@/lib/auth/proxy-allowlist";

describe("CSRF Origin Resolution & Proxy Allowlist Hardening", () => {
  afterEach(() => {
    delete process.env.PVS_WEB_PUBLIC_ORIGIN;
    delete process.env.PVS_WEB_TRUST_PROXY_HEADERS;
    delete process.env.PVS_WEB_ALLOWED_HOSTS;
    delete process.env.PVS_API_BASE_URL;
  });

  it("prefers PVS_WEB_PUBLIC_ORIGIN and strips trailing slashes", () => {
    process.env.PVS_WEB_PUBLIC_ORIGIN = "https://portal.corp.internal///";
    const req = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      headers: { host: "localhost:3000", "x-forwarded-host": "evil.example" },
    });
    expect(resolveExternalOrigin(req)).toBe("https://portal.corp.internal");
  });

  it("honors x-forwarded-host only when explicitly trusted or allowlisted", () => {
    const baseHeaders = {
      host: "internal-pod:3000",
      "x-forwarded-host": "idp.corp.internal, proxy-2",
      "x-forwarded-proto": "https, http",
    };

    const untrustedReq = new NextRequest("http://internal-pod:3000/api/auth/session", {
      headers: baseHeaders,
    });
    expect(resolveExternalOrigin(untrustedReq)).toBe("http://internal-pod:3000");

    process.env.PVS_WEB_ALLOWED_HOSTS = "other.corp.internal, IDP.CORP.INTERNAL";
    const allowlistedReq = new NextRequest("http://internal-pod:3000/api/auth/session", {
      headers: baseHeaders,
    });
    expect(resolveExternalOrigin(allowlistedReq)).toBe("https://idp.corp.internal");

    delete process.env.PVS_WEB_ALLOWED_HOSTS;
    process.env.PVS_WEB_TRUST_PROXY_HEADERS = "true";
    const trustedReq = new NextRequest("http://internal-pod:3000/api/auth/session", {
      headers: baseHeaders,
    });
    expect(resolveExternalOrigin(trustedReq)).toBe("https://idp.corp.internal");
  });

  it("permits safe read methods without Origin/Referer headers", () => {
    for (const method of ["GET", "HEAD", "OPTIONS"]) {
      const req = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
        method,
      });
      expect(assertSameOrigin(req)).toBeNull();
    }
  });

  it("validates Referer header and rejects cross-origin or malformed Referer values", () => {
    const validRef = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "DELETE",
      headers: {
        host: "localhost:3000",
        referer: "http://localhost:3000/runs/run-123",
      },
    });
    expect(assertSameOrigin(validRef)).toBeNull();

    const crossRef = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "PATCH",
      headers: {
        host: "localhost:3000",
        referer: "https://attacker.example/csrf.html",
      },
    });
    expect(assertSameOrigin(crossRef)?.status).toBe(403);

    const malformedRef = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "PUT",
      headers: {
        host: "localhost:3000",
        referer: "not-a-valid-url",
      },
    });
    expect(assertSameOrigin(malformedRef)?.status).toBe(403);
  });

  it("permits Sec-Fetch-Site: same-origin fallback and blocks cross-site even on matching headers", () => {
    const sameOrigin = new NextRequest("http://localhost:3000/api/auth/logout", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        "sec-fetch-site": "same-origin",
      },
    });
    expect(assertSameOrigin(sameOrigin)).toBeNull();

    const crossSite = new NextRequest("http://localhost:3000/api/auth/logout", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        origin: "http://localhost:3000",
        "sec-fetch-site": "cross-site",
      },
    });
    expect(assertSameOrigin(crossSite)?.status).toBe(403);
  });

  it("resolves PVS_API_BASE_URL cleanly and rejects empty or traversal segments in buildTargetUrl", () => {
    expect(getBackendBaseUrl()).toBe("http://127.0.0.1:8000");
    process.env.PVS_API_BASE_URL = "https://api.internal.corp///";
    expect(getBackendBaseUrl()).toBe("https://api.internal.corp");

    expect(buildTargetUrl([], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "."], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "runs", "bad\\seg"], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "runs", "nested/seg"], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "runs", "id with spaces"], "?limit=5")).toBe(
      "https://api.internal.corp/api/v1/runs/id%20with%20spaces?limit=5"
    );
  });

  it("allows Wave 17-22 missions, registry, a2a, and slos prefixes while blocking partial prefix spoofs", () => {
    expect(buildTargetUrl(["api", "v1", "missions", "m-1"], "")).toContain(
      "/api/v1/missions/m-1"
    );
    expect(buildTargetUrl(["api", "v1", "registry", "tiles"], "")).toContain(
      "/api/v1/registry/tiles"
    );
    expect(buildTargetUrl(["slos"], "")).toContain("/slos");
    expect(buildTargetUrl(["healthz"], "")).toBeNull();
    expect(buildTargetUrl(["api", "v1", "runs_admin"], "")).toBeNull();
  });
});
