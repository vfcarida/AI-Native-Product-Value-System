import { NextRequest, NextResponse } from "next/server";
import { resolveExternalOrigin } from "@/lib/auth/csrf";
import { OidcVerificationError, verifyOidcJwt } from "@/lib/auth/oidc-jwt";
import {
  cookieOptions,
  isOidcConfigured,
  PKCE_COOKIE_NAME,
  resolveOidcGroupContext,
  resolveOidcServerIssuer,
  sanitizeReturnTo,
  sealSession,
  selectOidcBearerToken,
  SESSION_COOKIE_NAME,
  toInternalOidcUrl,
  unsealSignedCookie,
  type PkceStatePayload,
  type WebSession,
} from "@/lib/auth/session";

const MAX_PKCE_AGE_SECONDS = 600;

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

  const serverIssuer = resolveOidcServerIssuer();
  const expectedIssuer = (
    process.env.OIDC_ISSUER?.trim() || serverIssuer
  ).replace(/\/+$/, "");
  const clientId = process.env.OIDC_CLIENT_ID!.trim();
  const clientSecret = process.env.OIDC_CLIENT_SECRET?.trim() || "";
  const externalOrigin = resolveExternalOrigin(request);
  const redirectUri =
    process.env.OIDC_REDIRECT_URI?.trim() ||
    `${externalOrigin}/api/auth/callback`;

  try {
    const discRes = await fetch(
      `${serverIssuer}/.well-known/openid-configuration`,
      { cache: "no-store" }
    );
    if (!discRes.ok) {
      throw new Error(`OIDC discovery returned HTTP ${discRes.status}`);
    }
    const disc = (await discRes.json()) as {
      issuer?: string;
      token_endpoint?: string;
      jwks_uri?: string;
    };
    if (!disc.token_endpoint || !disc.jwks_uri) {
      throw new Error(
        "OIDC discovery document missing token_endpoint or jwks_uri"
      );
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

    const tokenRes = await fetch(toInternalOidcUrl(disc.token_endpoint), {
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
      refresh_token?: string;
      expires_in?: number;
    };
    const bearer = selectOidcBearerToken(tokens);
    if (!bearer) {
      throw new Error(
        "OIDC token endpoint did not return an access or ID token"
      );
    }

    const internalJwksUri = toInternalOidcUrl(disc.jwks_uri);
    const idTokenToVerify = tokens.id_token || bearer;
    const verifiedClaims = await verifyOidcJwt({
      token: idTokenToVerify,
      jwksUri: internalJwksUri,
      expectedIssuer: expectedIssuer || (disc.issuer ?? ""),
      expectedAudience: clientId,
      expectedNonce: pkce.nonce || undefined,
    });

    const groups = Array.isArray(verifiedClaims.groups)
      ? verifiedClaims.groups.map((g) => String(g))
      : [];
    const { squadId, role } = resolveOidcGroupContext(verifiedClaims, groups);
    const ttlSeconds = Math.min(
      Math.max(Number(tokens.expires_in ?? 3600), 300),
      28800
    );

    const session: WebSession = {
      userId: String(
        verifiedClaims.sub ?? verifiedClaims.preferred_username ?? "oidc-user"
      ),
      email: String(
        verifiedClaims.email ?? verifiedClaims.preferred_username ?? ""
      ),
      name: String(
        verifiedClaims.name ?? verifiedClaims.preferred_username ?? "Engineer"
      ),
      squadId,
      role,
      groups,
      accessToken: bearer,
      refreshToken: tokens.refresh_token || undefined,
      authMode: "oidc",
      expiresAt: nowSec + ttlSeconds,
    };

    const dest = new URL(sanitizeReturnTo(pkce.returnTo), externalOrigin);
    const response = NextResponse.redirect(dest);
    response.cookies.set(
      SESSION_COOKIE_NAME,
      sealSession(session),
      cookieOptions(ttlSeconds)
    );
    response.cookies.set(PKCE_COOKIE_NAME, "", cookieOptions(0));
    return response;
  } catch (err) {
    if (err instanceof OidcVerificationError) {
      return NextResponse.json(
        { error: "OIDC token verification failed" },
        { status: 401, headers: { "Cache-Control": "no-store" } }
      );
    }
    console.error("[pvs-bff] OIDC callback error", {
      error: err instanceof Error ? err.name : "UnknownError",
    });
    return NextResponse.json(
      { error: "OIDC callback exchange failed" },
      { status: 502, headers: { "Cache-Control": "no-store" } }
    );
  }
}
