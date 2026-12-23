import { NextRequest, NextResponse } from "next/server";

function getAllowedForwardedHosts(): Set<string> {
  const raw = process.env.PVS_WEB_ALLOWED_HOSTS?.trim() ?? "";
  return new Set(
    raw
      .split(",")
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean)
  );
}

/**
 * Resolve the public-facing origin behind trusted EKS ALB / NGINX Ingress proxies.
 * Ignores untrusted `x-forwarded-host` unless `PVS_WEB_PUBLIC_ORIGIN`,
 * `PVS_WEB_TRUST_PROXY_HEADERS=true`, or an explicit `PVS_WEB_ALLOWED_HOSTS` entry permits it.
 */
export function resolveExternalOrigin(request: NextRequest): string {
  const configured = process.env.PVS_WEB_PUBLIC_ORIGIN?.trim().replace(/\/+$/, "");
  if (configured) return configured;

  const trustProxy =
    process.env.PVS_WEB_TRUST_PROXY_HEADERS?.trim().toLowerCase() === "true";
  const allowedHosts = getAllowedForwardedHosts();
  const forwardedHost = request.headers
    .get("x-forwarded-host")
    ?.split(",")[0]
    ?.trim();
  const rawProto =
    request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim().toLowerCase() ||
    request.nextUrl.protocol.replace(":", "").toLowerCase();
  const safeProto = rawProto === "https" ? "https" : "http";

  if (
    forwardedHost &&
    (trustProxy || allowedHosts.has(forwardedHost.toLowerCase()))
  ) {
    return `${safeProto}://${forwardedHost}`;
  }

  const host = request.headers.get("host")?.trim();
  if (host) {
    const proto = request.nextUrl.protocol.replace(":", "") || "http";
    return `${proto}://${host}`;
  }
  return request.nextUrl.origin;
}

/**
 * Enforce fail-closed Same-Origin CSRF protection on state-changing BFF requests
 * (`POST`, `PUT`, `PATCH`, `DELETE`). Returns a 403 NextResponse if blocked,
 * or `null` if the request is allowed.
 */
export function assertSameOrigin(request: NextRequest): NextResponse | null {
  const method = request.method.toUpperCase();
  if (method === "GET" || method === "HEAD" || method === "OPTIONS") {
    return null;
  }

  const secFetchSite = request.headers.get("sec-fetch-site")?.trim().toLowerCase();
  if (secFetchSite === "cross-site") {
    return NextResponse.json(
      { detail: "Cross-site state-changing request blocked (CSRF protection)" },
      { status: 403 }
    );
  }

  const expectedOrigin = resolveExternalOrigin(request).toLowerCase();
  const originHeader = request.headers.get("origin")?.trim();
  if (originHeader) {
    if (originHeader.toLowerCase() !== expectedOrigin) {
      return NextResponse.json(
        { detail: "Cross-origin state-changing request blocked (CSRF protection)" },
        { status: 403 }
      );
    }
    return null;
  }

  const refererHeader = request.headers.get("referer")?.trim();
  if (refererHeader) {
    try {
      const refOrigin = new URL(refererHeader).origin.toLowerCase();
      if (refOrigin !== expectedOrigin) {
        return NextResponse.json(
          { detail: "Cross-origin referer blocked (CSRF protection)" },
          { status: 403 }
        );
      }
      return null;
    } catch {
      return NextResponse.json(
        { detail: "Malformed referer header rejected (CSRF protection)" },
        { status: 403 }
      );
    }
  }

  if (secFetchSite === "same-origin") {
    return null;
  }

  return NextResponse.json(
    { detail: "Missing Origin/Referer header on state-changing request (CSRF protection)" },
    { status: 403 }
  );
}
