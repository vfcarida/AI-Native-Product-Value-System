import crypto from "node:crypto";

export const SESSION_COOKIE_NAME = "pvs_session";
export const PKCE_COOKIE_NAME = "pvs_oidc_pkce";

export type PlatformRole =
  | "viewer"
  | "developer"
  | "approver"
  | "appsec"
  | "admin"
  | "platform_admin";

export interface WebSession {
  userId: string;
  email: string;
  name: string;
  squadId: string;
  role: PlatformRole;
  groups: string[];
  accessToken?: string;
  apiKey?: string;
  authMode: "oidc" | "dev";
  expiresAt: number; // Unix epoch seconds
}

export interface PkceStatePayload {
  state: string;
  codeVerifier: string;
  returnTo: string;
  createdAt: number;
}

function getSigningSecret(): string {
  const configured = process.env.PVS_WEB_SESSION_SECRET?.trim();
  if (configured) return configured;

  if (process.env.NODE_ENV === "production") {
    throw new Error(
      "PVS_WEB_SESSION_SECRET must be set in production (inject via Vault/ESO)"
    );
  }
  return "pvs-local-development-cookie-hmac-key";
}

function base64UrlEncode(input: Buffer | string): string {
  const buf = typeof input === "string" ? Buffer.from(input, "utf8") : input;
  return buf
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function base64UrlDecode(input: string): string {
  const padded = input.replace(/-/g, "+").replace(/_/g, "/");
  const padLen = (4 - (padded.length % 4)) % 4;
  return Buffer.from(padded + "=".repeat(padLen), "base64").toString("utf8");
}

function signPayload(encodedPayload: string, secret: string): string {
  return base64UrlEncode(
    crypto.createHmac("sha256", secret).update(encodedPayload).digest()
  );
}

/**
 * Serialize and HMAC-SHA256 sign a JSON payload into a tamper-evident cookie token.
 */
export function sealSignedCookie<T extends object>(
  payload: T,
  secret?: string
): string {
  const key = secret ?? getSigningSecret();
  const encoded = base64UrlEncode(JSON.stringify(payload));
  const sig = signPayload(encoded, key);
  return `${encoded}.${sig}`;
}

/**
 * Verify and deserialize an HMAC-SHA256 signed cookie token in constant time.
 */
export function unsealSignedCookie<T extends object>(
  token: string | undefined,
  secret?: string
): T | null {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 2) return null;
  const [encoded, providedSig] = parts;
  if (!encoded || !providedSig) return null;

  let key: string;
  try {
    key = secret ?? getSigningSecret();
  } catch {
    return null;
  }

  const expectedSig = signPayload(encoded, key);
  const providedBuf = Buffer.from(providedSig, "utf8");
  const expectedBuf = Buffer.from(expectedSig, "utf8");
  if (
    providedBuf.length !== expectedBuf.length ||
    !crypto.timingSafeEqual(providedBuf, expectedBuf)
  ) {
    return null;
  }

  try {
    return JSON.parse(base64UrlDecode(encoded)) as T;
  } catch {
    return null;
  }
}

export function sealSession(session: WebSession, secret?: string): string {
  return sealSignedCookie(session, secret);
}

export function unsealSession(
  token: string | undefined,
  secret?: string
): WebSession | null {
  const parsed = unsealSignedCookie<WebSession>(token, secret);
  if (!parsed) return null;
  const nowSec = Math.floor(Date.now() / 1000);
  if (typeof parsed.expiresAt !== "number" || parsed.expiresAt <= nowSec) {
    return null;
  }
  return parsed;
}

/**
 * Generate RFC 7636 PKCE verifier, S256 challenge, and CSRF state nonce.
 */
export function generatePkcePair(): {
  state: string;
  codeVerifier: string;
  codeChallenge: string;
} {
  const state = base64UrlEncode(crypto.randomBytes(24));
  const codeVerifier = base64UrlEncode(crypto.randomBytes(32));
  const codeChallenge = base64UrlEncode(
    crypto.createHash("sha256").update(codeVerifier).digest()
  );
  return { state, codeVerifier, codeChallenge };
}

export function isOidcConfigured(): boolean {
  return Boolean(
    process.env.OIDC_ISSUER?.trim() && process.env.OIDC_CLIENT_ID?.trim()
  );
}

export function isDevLoginAllowed(): boolean {
  const raw = process.env.PVS_ALLOW_DEV_LOGIN?.trim().toLowerCase();
  if (raw === "false" || raw === "0") return false;
  if (raw === "true" || raw === "1") return true;
  return !isOidcConfigured();
}

export function cookieOptions(maxAgeSeconds: number) {
  const wantsCrossSiteEmbed =
    process.env.PVS_WEB_COOKIE_SAMESITE?.trim().toLowerCase() === "none";
  return {
    httpOnly: true,
    sameSite: wantsCrossSiteEmbed ? ("none" as const) : ("lax" as const),
    secure: wantsCrossSiteEmbed || process.env.NODE_ENV === "production",
    path: "/",
    maxAge: maxAgeSeconds,
  };
}
