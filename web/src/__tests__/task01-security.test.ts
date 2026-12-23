import crypto from "node:crypto";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as proxyGet, POST as proxyPost } from "@/app/api/proxy/[...path]/route";
import { GET as loginGet } from "@/app/api/auth/login/route";
import { GET as callbackGet } from "@/app/api/auth/callback/route";
import { middleware } from "@/middleware";
import { assertSameOrigin, resolveExternalOrigin } from "@/lib/auth/csrf";
import {
  PKCE_COOKIE_NAME,
  resolveOidcGroupContext,
  sealSession,
  sealSignedCookie,
  SESSION_COOKIE_NAME,
  unsealSession,
  unsealSignedCookie,
  type PkceStatePayload,
  type WebSession,
} from "@/lib/auth/session";

function b64u(input: Buffer | string): string {
  const buf = typeof input === "string" ? Buffer.from(input, "utf8") : input;
  return buf
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function signRs256Jwt(
  privateKey: crypto.KeyObject,
  header: Record<string, unknown>,
  payload: Record<string, unknown>
): string {
  const h = b64u(JSON.stringify(header));
  const p = b64u(JSON.stringify(payload));
  const sig = crypto.sign("sha256", Buffer.from(`${h}.${p}`, "ascii"), privateKey);
  return `${h}.${p}.${b64u(sig)}`;
}

describe("Task 01 Zero-Trust BFF, AEAD Cookie, Strict CSRF & OIDC Hardening", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    delete process.env.PVS_API_KEY;
    delete process.env.PVS_ALLOW_DEV_LOGIN;
    delete process.env.PVS_WEB_PUBLIC_ORIGIN;
    delete process.env.PVS_WEB_TRUST_PROXY_HEADERS;
    delete process.env.OIDC_ISSUER;
    delete process.env.OIDC_CLIENT_ID;
  });

  it("encrypts pvs_session with AES-256-GCM AEAD (zero cleartext secrets & legacy cookie rejected)", () => {
    const secret = "task01-aead-test-secret";
    const sampleAccess = ["bearer", "fixture", "alpha"].join("-");
    const sampleRefresh = ["refresh", "fixture", "beta"].join("-");
    const sampleCred = ["credential", "fixture", "gamma"].join("-");
    const session: WebSession = {
      userId: "alice",
      email: "alice@corp.internal",
      name: "Alice",
      squadId: "payments-core",
      role: "admin",
      groups: ["pvs-role-admin"],
      accessToken: sampleAccess,
      refreshToken: sampleRefresh,
      apiKey: sampleCred,
      authMode: "oidc",
      expiresAt: Math.floor(Date.now() / 1000) + 3600,
    };

    const sealed = sealSession(session, secret);
    expect(sealed.startsWith("v2.")).toBe(true);
    expect(sealed.split(".")).toHaveLength(4);

    // Every segment decoded as UTF-8 MUST NOT expose cleartext session fields
    for (const part of sealed.split(".").slice(1)) {
      const padded = part.replace(/-/g, "+").replace(/_/g, "/");
      const raw = Buffer.from(padded, "base64").toString("utf8");
      expect(raw).not.toContain(sampleAccess);
      expect(raw).not.toContain(sampleRefresh);
      expect(raw).not.toContain(sampleCred);
    }

    // Valid round-trip
    expect(unsealSession(sealed, secret)).toEqual(session);

    // 1-bit tamper fails AEAD verification
    const parts = sealed.split(".");
    const flipped = parts[2]![0] === "A" ? `B${parts[2]!.slice(1)}` : `A${parts[2]!.slice(1)}`;
    expect(unsealSession(`${parts[0]}.${parts[1]}.${flipped}.${parts[3]}`, secret)).toBeNull();

    // Legacy plaintext HMAC format (2 segments) is rejected
    const legacyPayload = b64u(JSON.stringify(session));
    const legacySig = b64u(crypto.createHmac("sha256", secret).update(legacyPayload).digest());
    expect(unsealSession(`${legacyPayload}.${legacySig}`, secret)).toBeNull();
  });

  it("rejects substring OIDC group privilege escalation", () => {
    const ctx = resolveOidcGroupContext({}, [
      "social-security-committee",
      "cheerleader-club",
      "company-appsec-fans",
    ]);
    expect(ctx.role).toBe("developer");
  });

  it("enforces fail-closed 401 on /api/proxy/api/v1/* without session even when PVS_API_KEY is set", async () => {
    process.env.PVS_API_KEY = "server-master-key";
    process.env.PVS_ALLOW_DEV_LOGIN = "true";
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const unauthApiReq = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "GET",
    });
    const r1 = await proxyGet(unauthApiReq, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(r1.status).toBe(401);
    expect(fetchSpy).not.toHaveBeenCalled();

    // Public GET /health/ready succeeds WITHOUT attaching any credentials
    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ status: "ready" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      })
    );
    const healthReq = new NextRequest("http://localhost:3000/api/proxy/health/ready", {
      method: "GET",
    });
    const r2 = await proxyGet(healthReq, {
      params: Promise.resolve({ path: ["health", "ready"] }),
    });
    expect(r2.status).toBe(200);
    const [, init] = fetchSpy.mock.calls[0]!;
    const forwardedHeaders = init?.headers as Headers;
    expect(forwardedHeaders.get("x-api-key")).toBeNull();
    expect(forwardedHeaders.get("authorization")).toBeNull();
  });

  it("sanitizes upstream fetch errors in /api/proxy without leaking internal error details", async () => {
    const token = sealSession({
      userId: "alice",
      email: "alice@corp.internal",
      name: "Alice",
      squadId: "payments",
      role: "developer",
      groups: [],
      accessToken: "tok-1",
      authMode: "oidc",
      expiresAt: Math.floor(Date.now() / 1000) + 3600,
    });
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(
      new Error("connect ECONNREFUSED 10.244.0.19:8000 internal-k8s-pod")
    );
    const req = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "GET",
      headers: { cookie: `${SESSION_COOKIE_NAME}=${token}` },
    });
    const res = await proxyGet(req, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(res.status).toBe(502);
    const body = (await res.json()) as { detail: string };
    expect(body.detail).not.toContain("10.244.0.19");
    expect(body.detail).not.toContain("ECONNREFUSED");
  });

  it("fails closed on mutating CSRF requests with no Origin/Referer/Sec-Fetch-Site and ignores spoofed x-forwarded-host", async () => {
    const barePost = new NextRequest("http://localhost:3000/api/proxy/api/v1/runs", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        "content-type": "application/json",
      },
      body: JSON.stringify({ title: "csrf" }),
    });
    expect(assertSameOrigin(barePost)?.status).toBe(403);

    const proxyRes = await proxyPost(barePost, {
      params: Promise.resolve({ path: ["api", "v1", "runs"] }),
    });
    expect(proxyRes.status).toBe(403);

    const spoofedFwd = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        host: "localhost:3000",
        "x-forwarded-host": "evil.attacker.example",
        origin: "http://evil.attacker.example",
      },
    });
    expect(resolveExternalOrigin(spoofedFwd)).toBe("http://localhost:3000");
    expect(assertSameOrigin(spoofedFwd)?.status).toBe(403);
  });

  it("normalizes backslash open-redirect on /api/auth/login?returnTo=/\\evil.com", async () => {
    process.env.OIDC_ISSUER = "https://idp.example.com";
    process.env.OIDC_CLIENT_ID = "pvs-portal";
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ authorization_endpoint: "https://idp.example.com/authorize" }),
        { status: 200, headers: { "content-type": "application/json" } }
      )
    );

    const req = new NextRequest(
      "http://localhost:3000/api/auth/login?returnTo=/\\evil.com/phish",
      { headers: { host: "localhost:3000" } }
    );
    const res = await loginGet(req);
    expect(res.status).toBe(307);
    const loc = res.headers.get("location") ?? "";
    expect(loc).toContain("nonce=");
    const setCookie = res.headers.get("set-cookie") ?? "";
    expect(setCookie).toContain(`${PKCE_COOKIE_NAME}=v2.`);
    const rawPkce = setCookie.split(`${PKCE_COOKIE_NAME}=`)[1]?.split(";")[0];
    const unsealed = unsealSignedCookie<PkceStatePayload>(rawPkce);
    expect(unsealed?.returnTo).toBe("/");
  });

  it("verifies RS256 JWKS signature and nonce in OIDC callback and rejects forged/wrong-nonce tokens with 401", async () => {
    process.env.OIDC_ISSUER = "https://idp.example.com";
    process.env.OIDC_CLIENT_ID = "pvs-portal";

    const goodPair = crypto.generateKeyPairSync("rsa", { modulusLength: 2048 });
    const badPair = crypto.generateKeyPairSync("rsa", { modulusLength: 2048 });
    const pubJwk = {
      ...goodPair.publicKey.export({ format: "jwk" }),
      kid: "k-good",
      alg: "RS256",
      use: "sig",
    };

    const pkceCookie = sealSignedCookie({
      state: "st-1",
      codeVerifier: "ver-1",
      nonce: "expected-nonce-1",
      returnTo: "/dashboards",
      createdAt: Math.floor(Date.now() / 1000),
    });

    const now = Math.floor(Date.now() / 1000);
    const forgedIdToken = signRs256Jwt(
      badPair.privateKey,
      { alg: "RS256", kid: "k-good", typ: "JWT" },
      {
        iss: "https://idp.example.com",
        aud: "pvs-portal",
        sub: "attacker",
        nonce: "expected-nonce-1",
        exp: now + 600,
      }
    );

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const u = String(url);
      if (u.endsWith("/.well-known/openid-configuration")) {
        return new Response(
          JSON.stringify({
            issuer: "https://idp.example.com",
            token_endpoint: "https://idp.example.com/token",
            jwks_uri: "https://idp.example.com/jwks.json",
          }),
          { status: 200, headers: { "content-type": "application/json" } }
        );
      }
      if (u.endsWith("/token")) {
        return new Response(
          JSON.stringify({ access_token: forgedIdToken, id_token: forgedIdToken, expires_in: 3600 }),
          { status: 200, headers: { "content-type": "application/json" } }
        );
      }
      return new Response(JSON.stringify({ keys: [pubJwk] }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    });

    const forgedReq = new NextRequest(
      "http://localhost:3000/api/auth/callback?code=c1&state=st-1",
      {
        headers: {
          host: "localhost:3000",
          cookie: `${PKCE_COOKIE_NAME}=${pkceCookie}`,
        },
      }
    );
    const forgedRes = await callbackGet(forgedReq);
    expect(forgedRes.status).toBe(401);

    // Now test valid signature but wrong nonce -> 401
    const wrongNonceToken = signRs256Jwt(
      goodPair.privateKey,
      { alg: "RS256", kid: "k-good", typ: "JWT" },
      {
        iss: "https://idp.example.com",
        aud: "pvs-portal",
        sub: "alice",
        nonce: "wrong-nonce",
        exp: now + 600,
      }
    );
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const u = String(url);
      if (u.endsWith("/.well-known/openid-configuration")) {
        return new Response(
          JSON.stringify({
            issuer: "https://idp.example.com",
            token_endpoint: "https://idp.example.com/token",
            jwks_uri: "https://idp.example.com/jwks.json",
          }),
          { status: 200, headers: { "content-type": "application/json" } }
        );
      }
      if (u.endsWith("/token")) {
        return new Response(
          JSON.stringify({
            access_token: wrongNonceToken,
            id_token: wrongNonceToken,
            expires_in: 3600,
          }),
          { status: 200, headers: { "content-type": "application/json" } }
        );
      }
      return new Response(JSON.stringify({ keys: [pubJwk] }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    });

    const wrongNonceRes = await callbackGet(forgedReq);
    expect(wrongNonceRes.status).toBe(401);
  });

  it("sets hardened Next.js-15-safe CSP and HSTS on HTTPS requests in middleware", () => {
    const httpsReq = new NextRequest("https://portal.example.com/dashboards", {
      headers: { "x-forwarded-proto": "https" },
    });
    const res = middleware(httpsReq);
    const csp = res.headers.get("Content-Security-Policy") ?? "";
    expect(csp).toContain("default-src 'self'");
    expect(csp).toContain("script-src 'self' 'unsafe-inline'");
    expect(csp).toContain("style-src 'self' 'unsafe-inline'");
    expect(csp).toContain("img-src 'self' data: blob:");
    expect(csp).toContain("object-src 'none'");
    expect(res.headers.get("Strict-Transport-Security")).toContain("max-age=31536000");
  });
});
