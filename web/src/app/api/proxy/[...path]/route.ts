import { NextRequest, NextResponse } from "next/server";
import { assertSameOrigin } from "@/lib/auth/csrf";
import { buildTargetUrl } from "@/lib/auth/proxy-allowlist";
import { SESSION_COOKIE_NAME, unsealSession } from "@/lib/auth/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_PROXY_BODY_BYTES = 1_048_576; // 1 MiB ceiling

async function handleProxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<Response> {
  const csrfBlocked = assertSameOrigin(request);
  if (csrfBlocked) return csrfBlocked;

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
  let body: ArrayBuffer | undefined;
  if (hasBody) {
    const contentLen = request.headers.get("content-length");
    if (contentLen && Number(contentLen) > MAX_PROXY_BODY_BYTES) {
      return NextResponse.json(
        { detail: "Request body exceeds 1 MiB BFF limit" },
        { status: 413 }
      );
    }
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_PROXY_BODY_BYTES) {
      return NextResponse.json(
        { detail: "Request body exceeds 1 MiB BFF limit" },
        { status: 413 }
      );
    }
  }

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
    if (
      request.signal.aborted ||
      (err instanceof Error && err.name === "AbortError")
    ) {
      return new Response(null, { status: 204 });
    }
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
  const passthroughHeaders = [
    "x-tenant-id",
    "retry-after",
    "content-disposition",
    "x-pod-name",
    "x-request-id",
  ];
  for (const h of passthroughHeaders) {
    const v = upstream.headers.get(h);
    if (v) outHeaders.set(h, v);
  }

  if (isSse) {
    outHeaders.set("cache-control", "no-cache, no-transform");
    outHeaders.set("x-accel-buffering", "no");

    if (upstream.body) {
      const reader = upstream.body.getReader();
      const stream = new ReadableStream<Uint8Array>({
        async pull(controller) {
          try {
            const { done, value } = await reader.read();
            if (done) {
              controller.close();
            } else {
              controller.enqueue(value);
            }
          } catch {
            controller.close();
          }
        },
        cancel() {
          void reader.cancel().catch(() => {});
        },
      });
      request.signal.addEventListener(
        "abort",
        () => {
          void reader.cancel().catch(() => {});
        },
        { once: true }
      );
      return new Response(stream, {
        status: upstream.status,
        headers: outHeaders,
      });
    }

    return new Response(null, {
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
