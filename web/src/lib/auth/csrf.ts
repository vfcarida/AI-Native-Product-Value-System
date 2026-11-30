import { NextRequest, NextResponse } from "next/server";

/**
 * Resolve the public-facing origin behind EKS ALB / NGINX Ingress proxies.
 */
export function resolveExternalOrigin(request: NextRequest): string {
  const configured = process.env.PVS_WEB_PUBLIC_ORIGIN?.trim().replace(/\/+$/, "");
  if (configured) return configured;

  const forwardedHost = request.headers.get("x-forwarded-host")?.split(",")[0]?.trim();
  const forwardedProto =
    request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim() ||
    request.nextUrl.protocol.replace(":", "");
  if (forwardedHost) {
    return `${forwardedProto}://${forwardedHost}`;
  }

  const host = request.headers.get("host")?.trim();
  if (host) {
    const proto = request.nextUrl.protocol.replace(":", "") || "http";
    return `${proto}://${host}`;
  }
  return request.nextUrl.origin;
}

/**
 * Enforce Same-Origin CSRF protection on state-changing BFF requests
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
    } catch {
      return NextResponse.json(
        { detail: "Malformed referer header rejected (CSRF protection)" },
        { status: 403 }
      );
    }
  }

  return null;
}
