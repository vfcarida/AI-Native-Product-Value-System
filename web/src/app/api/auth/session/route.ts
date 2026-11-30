import { NextRequest, NextResponse } from "next/server";
import { assertSameOrigin } from "@/lib/auth/csrf";
import {
  cookieOptions,
  isDevLoginAllowed,
  isOidcConfigured,
  sealSession,
  SESSION_COOKIE_NAME,
  unsealSession,
  type PlatformRole,
  type WebSession,
} from "@/lib/auth/session";

const VALID_ROLES: ReadonlySet<string> = new Set([
  "viewer",
  "developer",
  "approver",
  "appsec",
  "admin",
  "platform_admin",
]);

function publicSessionPayload(session: WebSession | null) {
  return {
    authenticated: session !== null,
    oidc_configured: isOidcConfigured(),
    dev_login_allowed: isDevLoginAllowed(),
    user: session
      ? {
          userId: session.userId,
          email: session.email,
          name: session.name,
          squadId: session.squadId,
          role: session.role,
          groups: session.groups,
          authMode: session.authMode,
        }
      : null,
  };
}

export async function GET(request: NextRequest) {
  const token = request.cookies.get(SESSION_COOKIE_NAME)?.value;
  const session = unsealSession(token);
  return NextResponse.json(publicSessionPayload(session), {
    headers: { "Cache-Control": "no-store" },
  });
}

export async function POST(request: NextRequest) {
  const csrfBlocked = assertSameOrigin(request);
  if (csrfBlocked) return csrfBlocked;

  if (!isDevLoginAllowed()) {
    return NextResponse.json(
      { error: "Local dev login is disabled. Use Enterprise OIDC sign-in." },
      { status: 403 }
    );
  }

  let body: Record<string, unknown>;
  try {
    body = (await request.json()) as Record<string, unknown>;
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const userId = String(body.userId ?? "").trim() || "dev-engineer";
  const email = String(body.email ?? "").trim() || `${userId}@internal.corp`;
  const squadId = String(body.squadId ?? "").trim() || "payments-core";
  const rawRole = String(body.role ?? "developer").trim().toLowerCase();
  const role: PlatformRole = VALID_ROLES.has(rawRole)
    ? (rawRole as PlatformRole)
    : "developer";
  const apiKey = String(body.apiKey ?? "").trim() || undefined;

  const ttlSeconds = 8 * 3600;
  const session: WebSession = {
    userId,
    email,
    name: String(body.name ?? userId),
    squadId,
    role,
    groups: [`pvs-${squadId}-${role}`],
    apiKey,
    authMode: "dev",
    expiresAt: Math.floor(Date.now() / 1000) + ttlSeconds,
  };

  const response = NextResponse.json(publicSessionPayload(session), {
    headers: { "Cache-Control": "no-store" },
  });
  response.cookies.set(
    SESSION_COOKIE_NAME,
    sealSession(session),
    cookieOptions(ttlSeconds)
  );
  return response;
}
