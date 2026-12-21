import { NextRequest, NextResponse } from "next/server";
import { assertSameOrigin } from "@/lib/auth/csrf";
import {
  cookieOptions,
  isOidcConfigured,
  resolveOidcServerIssuer,
  sealSession,
  selectOidcBearerToken,
  SESSION_COOKIE_NAME,
  toInternalOidcUrl,
  unsealSession,
  type WebSession,
} from "@/lib/auth/session";

export async function POST(request: NextRequest) {
  const csrfBlocked = assertSameOrigin(request);
  if (csrfBlocked) return csrfBlocked;

  if (!isOidcConfigured()) {
    return NextResponse.json(
      { error: "Enterprise OIDC is not configured." },
      { status: 503 }
    );
  }

  const current = unsealSession(request.cookies.get(SESSION_COOKIE_NAME)?.value);
  if (!current || current.authMode !== "oidc" || !current.refreshToken) {
    return NextResponse.json(
      { error: "No refreshable Enterprise OIDC session active." },
      { status: 401 }
    );
  }

  const serverIssuer = resolveOidcServerIssuer();
  const clientId = process.env.OIDC_CLIENT_ID!.trim();
  const clientSecret = process.env.OIDC_CLIENT_SECRET?.trim() || "";

  try {
    const discRes = await fetch(`${serverIssuer}/.well-known/openid-configuration`, {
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
      grant_type: "refresh_token",
      refresh_token: current.refreshToken,
      client_id: clientId,
    });
    if (clientSecret) {
      form.set("client_secret", clientSecret);
    }

    const tokenRes = await fetch(toInternalOidcUrl(disc.token_endpoint), {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form.toString(),
      cache: "no-store",
    });
    if (!tokenRes.ok) {
      return NextResponse.json(
        { error: `OIDC refresh rejected (HTTP ${tokenRes.status})` },
        { status: 401 }
      );
    }

    const tokens = (await tokenRes.json()) as {
      access_token?: string;
      id_token?: string;
      refresh_token?: string;
      expires_in?: number;
    };
    const nextBearer = selectOidcBearerToken(tokens) ?? current.accessToken;
    const ttlSeconds = Math.min(Math.max(Number(tokens.expires_in ?? 3600), 300), 28800);
    const nowSec = Math.floor(Date.now() / 1000);

    const updated: WebSession = {
      ...current,
      accessToken: nextBearer,
      refreshToken: tokens.refresh_token || current.refreshToken,
      expiresAt: nowSec + ttlSeconds,
    };

    const response = NextResponse.json(
      {
        refreshed: true,
        user: {
          userId: updated.userId,
          email: updated.email,
          name: updated.name,
          squadId: updated.squadId,
          role: updated.role,
          groups: updated.groups,
          authMode: updated.authMode,
        },
        expiresAt: updated.expiresAt,
      },
      { headers: { "Cache-Control": "no-store" } }
    );
    response.cookies.set(
      SESSION_COOKIE_NAME,
      sealSession(updated),
      cookieOptions(ttlSeconds)
    );
    return response;
  } catch (err) {
    const message = err instanceof Error ? err.message : "OIDC session refresh failed";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
