import { NextRequest, NextResponse } from "next/server";
import { resolveExternalOrigin } from "@/lib/auth/csrf";
import {
  cookieOptions,
  generatePkcePair,
  isOidcConfigured,
  PKCE_COOKIE_NAME,
  resolveOidcServerIssuer,
  sanitizeReturnTo,
  sealSignedCookie,
  toExternalOidcUrl,
  type PkceStatePayload,
} from "@/lib/auth/session";

async function discoverAuthorizationEndpoint(serverIssuer: string): Promise<string> {
  const normalized = serverIssuer.replace(/\/+$/, "");
  const discoveryUrl = `${normalized}/.well-known/openid-configuration`;
  const res = await fetch(discoveryUrl, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`OIDC discovery failed (${res.status})`);
  }
  const metadata = (await res.json()) as { authorization_endpoint?: string };
  if (!metadata.authorization_endpoint) {
    throw new Error("OIDC discovery document missing authorization_endpoint");
  }
  return toExternalOidcUrl(metadata.authorization_endpoint);
}

export async function GET(request: NextRequest) {
  if (!isOidcConfigured()) {
    return NextResponse.json(
      {
        error:
          "Enterprise OIDC is not configured (set OIDC_ISSUER and OIDC_CLIENT_ID).",
      },
      { status: 503 }
    );
  }

  const serverIssuer = resolveOidcServerIssuer();
  const clientId = process.env.OIDC_CLIENT_ID!.trim();
  const externalOrigin = resolveExternalOrigin(request);
  const redirectUri =
    process.env.OIDC_REDIRECT_URI?.trim() ||
    `${externalOrigin}/api/auth/callback`;
  const scopes =
    process.env.OIDC_SCOPES?.trim() || "openid profile email groups offline_access";

  const safeReturnTo = sanitizeReturnTo(
    request.nextUrl.searchParams.get("returnTo")
  );

  try {
    const authEndpoint = await discoverAuthorizationEndpoint(serverIssuer);
    const { state, codeVerifier, codeChallenge, nonce } = generatePkcePair();

    const authorizeUrl = new URL(authEndpoint);
    authorizeUrl.searchParams.set("response_type", "code");
    authorizeUrl.searchParams.set("client_id", clientId);
    authorizeUrl.searchParams.set("redirect_uri", redirectUri);
    authorizeUrl.searchParams.set("scope", scopes);
    authorizeUrl.searchParams.set("state", state);
    authorizeUrl.searchParams.set("nonce", nonce);
    authorizeUrl.searchParams.set("code_challenge", codeChallenge);
    authorizeUrl.searchParams.set("code_challenge_method", "S256");

    const pkceCookie: PkceStatePayload = {
      state,
      codeVerifier,
      nonce,
      returnTo: safeReturnTo,
      createdAt: Math.floor(Date.now() / 1000),
    };

    const response = NextResponse.redirect(authorizeUrl.toString());
    response.cookies.set(
      PKCE_COOKIE_NAME,
      sealSignedCookie(pkceCookie),
      cookieOptions(600)
    );
    return response;
  } catch (err) {
    console.error("[pvs-bff] OIDC login error", {
      error: err instanceof Error ? err.name : "UnknownError",
    });
    return NextResponse.json(
      { error: "OIDC identity provider unavailable" },
      { status: 502 }
    );
  }
}
