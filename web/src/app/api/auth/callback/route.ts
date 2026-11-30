import { NextRequest, NextResponse } from "next/server";
import { resolveExternalOrigin } from "@/lib/auth/csrf";
import {
  cookieOptions,
  isOidcConfigured,
  PKCE_COOKIE_NAME,
  sealSession,
  SESSION_COOKIE_NAME,
  unsealSignedCookie,
  type PkceStatePayload,
  type PlatformRole,
  type WebSession,
} from "@/lib/auth/session";

const MAX_PKCE_AGE_SECONDS = 600;

function decodeJwtPayload(jwtToken: string): Record<string, unknown> {
  const parts = jwtToken.split(".");
  if (parts.length < 2 || !parts[1]) return {};
  try {
    const padded = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padLen = (4 - (padded.length % 4)) % 4;
    const decoded = Buffer.from(padded + "=".repeat(padLen), "base64").toString(
      "utf8"
    );
    return JSON.parse(decoded) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function inferRole(claims: Record<string, unknown>, groups: string[]): PlatformRole {
  const directRole = String(claims.role ?? "").toLowerCase();
  const validRoles: PlatformRole[] = [
    "platform_admin",
    "admin",
    "appsec",
    "approver",
    "developer",
    "viewer",
  ];
  if (validRoles.includes(directRole as PlatformRole)) {
    return directRole as PlatformRole;
  }
  const lowered = groups.map((g) => g.toLowerCase());
  if (lowered.some((g) => g.includes("platform-admin") || g.includes("platform_admin"))) {
    return "platform_admin";
  }
  if (lowered.some((g) => g.includes("appsec") || g.includes("security"))) {
    return "appsec";
  }
  if (lowered.some((g) => g.includes("lead") || g.includes("approver"))) {
    return "approver";
  }
  return "developer";
}

export async function GET(request: NextRequest) {
  if (!isOidcConfigured()) {
    return NextResponse.json(
      { error: "Enterprise OIDC is not configured." },
      { status: 503 }
    );
  }

  const code = request.nextUrl.searchParams.get("code");
  const state = request.nextUrl.searchParams.get("state");
  const oidcError = request.nextUrl.searchParams.get("error");

  if (oidcError) {
    return NextResponse.json(
      {
        error: oidcError,
        description: request.nextUrl.searchParams.get("error_description") ?? "",
      },
      { status: 400 }
    );
  }

  const pkceRaw = request.cookies.get(PKCE_COOKIE_NAME)?.value;
  const pkce = unsealSignedCookie<PkceStatePayload>(pkceRaw);
  const nowSec = Math.floor(Date.now() / 1000);
  if (
    !code ||
    !state ||
    !pkce ||
    pkce.state !== state ||
    typeof pkce.createdAt !== "number" ||
    nowSec - pkce.createdAt > MAX_PKCE_AGE_SECONDS
  ) {
    return NextResponse.json(
      { error: "Invalid or expired OIDC PKCE state." },
      { status: 400 }
    );
  }

  const issuer = process.env.OIDC_ISSUER!.trim().replace(/\/+$/, "");
  const clientId = process.env.OIDC_CLIENT_ID!.trim();
  const clientSecret = process.env.OIDC_CLIENT_SECRET?.trim() || "";
  const externalOrigin = resolveExternalOrigin(request);
  const redirectUri =
    process.env.OIDC_REDIRECT_URI?.trim() ||
    `${externalOrigin}/api/auth/callback`;

  try {
    const discRes = await fetch(`${issuer}/.well-known/openid-configuration`, {
      cache: "no-store",
    });
    if (!discRes.ok) {
      throw new Error(`OIDC discovery returned HTTP ${discRes.status}`);
    }
    const disc = (await discRes.json()) as { token_endpoint?: string };
    if (!disc.token_endpoint) {
      throw new Error("OIDC discovery document missing token_endpoint");
    }

    const form = new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: redirectUri,
      client_id: clientId,
      code_verifier: pkce.codeVerifier,
    });
    if (clientSecret) {
      form.set("client_secret", clientSecret);
    }

    const tokenRes = await fetch(disc.token_endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
      cache: "no-store",
    });
    if (!tokenRes.ok) {
      throw new Error(`OIDC token exchange returned HTTP ${tokenRes.status}`);
    }

    const tokens = (await tokenRes.json()) as {
      access_token?: string;
      id_token?: string;
      expires_in?: number;
    };
    const bearer = tokens.access_token || tokens.id_token;
    if (!bearer) {
      throw new Error("OIDC token endpoint did not return an access or ID token");
    }

    const claims = {
      ...decodeJwtPayload(tokens.id_token ?? ""),
      ...decodeJwtPayload(tokens.access_token ?? ""),
    };
    const groups = Array.isArray(claims.groups)
      ? claims.groups.map((g) => String(g))
      : [];
    const ttlSeconds = Math.min(Math.max(Number(tokens.expires_in ?? 3600), 300), 28800);

    const session: WebSession = {
      userId: String(claims.sub ?? claims.preferred_username ?? "oidc-user"),
      email: String(claims.email ?? claims.preferred_username ?? ""),
      name: String(claims.name ?? claims.preferred_username ?? "Engineer"),
      squadId: String(claims.tenant_id ?? claims.squad_id ?? "default"),
      role: inferRole(claims, groups),
      groups,
      accessToken: bearer,
      authMode: "oidc",
      expiresAt: nowSec + ttlSeconds,
    };

    const dest = new URL(pkce.returnTo || "/", externalOrigin);
    const response = NextResponse.redirect(dest);
    response.cookies.set(
      SESSION_COOKIE_NAME,
      sealSession(session),
      cookieOptions(ttlSeconds)
    );
    response.cookies.set(PKCE_COOKIE_NAME, "", cookieOptions(0));
    return response;
  } catch (err) {
    const message = err instanceof Error ? err.message : "OIDC callback failed";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
