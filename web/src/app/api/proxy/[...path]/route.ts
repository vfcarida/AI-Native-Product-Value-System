import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, unsealSession } from "@/lib/auth/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const ALLOWED_TOP_SEGMENTS = new Set(["api", "devx", "health", "slos"]);

function getBackendBaseUrl(): string {
  return (
    process.env.PVS_API_BASE_URL?.trim().replace(/\/+$/, "") ||
    "http://127.0.0.1:8000"
  );
}

function buildTargetUrl(segments: string[], search: string): string | null {
  if (segments.length === 0) return null;
  const first = segments[0];
  if (!first || !ALLOWED_TOP_SEGMENTS.has(first)) return null;
  for (const seg of segments) {
    if (!seg || seg === "." || seg === ".." || seg.includes("\\")) {
      return null;
    }
  }
  const encodedPath = segments.map((s) => encodeURIComponent(s)).join("/");
  return `${getBackendBaseUrl()}/${encodedPath}${search}`;
}

async function handleProxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<Response> {
  const { path: segments } = await context.params;
  const targetUrl = buildTargetUrl(segments, request.nextUrl.search);
  if (!targetUrl) {
    return NextResponse.json(
      { detail: "Target backend path is not permitted by BFF allowlist" },
      { status: 400 }
    );
  }

  const session = unsealSession(request.cookies.get(SESSION_COOKIE_NAME)?.value);
  const headers = new Headers();

  const accept = request.headers.get("accept");
  if (accept) headers.set("accept", accept);
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const lastEventId = request.headers.get("last-event-id");
  if (lastEventId) headers.set("last-event-id", lastEventId);

  // Attach credentials strictly server-side (never exposed to browser JS)
  if (session?.accessToken) {
    headers.set("authorization", `Bearer ${session.accessToken}`);
  } else if (session?.apiKey) {
    headers.set("x-api-key", session.apiKey);
  } else if (process.env.PVS_API_KEY?.trim()) {
    headers.set("x-api-key", process.env.PVS_API_KEY.trim());
  }

  if (session?.squadId) {
    headers.set("x-tenant-id", session.squadId);
  }

  const method = request.method.toUpperCase();
  const hasBody = !["GET", "HEAD"].includes(method);
  const body = hasBody ? await request.arrayBuffer() : undefined;

  let upstream: Response;
  try {
    upstream = await fetch(targetUrl, {
      method,
      headers,
      body,
      cache: "no-store",
      signal: request.signal,
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Upstream Control Plane unreachable";
    return NextResponse.json(
      { detail: `Control Plane BFF proxy error: ${message}` },
      { status: 502 }
    );
  }

  const upstreamContentType = upstream.headers.get("content-type") || "";
  const isSse = upstreamContentType.includes("text/event-stream");

  const outHeaders = new Headers();
  if (upstreamContentType) {
    outHeaders.set("content-type", upstreamContentType);
  }
  const tenantHdr = upstream.headers.get("x-tenant-id");
  if (tenantHdr) outHeaders.set("x-tenant-id", tenantHdr);
  const retryAfter = upstream.headers.get("retry-after");
  if (retryAfter) outHeaders.set("retry-after", retryAfter);

  if (isSse) {
    outHeaders.set("cache-control", "no-cache, no-transform");
    outHeaders.set("connection", "keep-alive");
    outHeaders.set("x-accel-buffering", "no");
    return new Response(upstream.body, {
      status: upstream.status,
      headers: outHeaders,
    });
  }

  outHeaders.set("cache-control", "no-store");
  const respBuffer = await upstream.arrayBuffer();
  return new Response(respBuffer, {
    status: upstream.status,
    headers: outHeaders,
  });
}

export const GET = handleProxy;
export const POST = handleProxy;
export const PUT = handleProxy;
export const PATCH = handleProxy;
export const DELETE = handleProxy;
