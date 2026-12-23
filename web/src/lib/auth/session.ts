import crypto from "node:crypto";

export const SESSION_COOKIE_NAME = "pvs_session";
export const PKCE_COOKIE_NAME = "pvs_oidc_pkce";

const COOKIE_FORMAT_VERSION = "v2";
const COOKIE_AAD = Buffer.from("pvs.cookie.v2", "utf8");
const HKDF_SALT = Buffer.from("pvs-web-session-salt-v2", "utf8");
const HKDF_INFO = Buffer.from("pvs-aead-aes256gcm-v2", "utf8");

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
  refreshToken?: string;
  apiKey?: string;
  authMode: "oidc" | "dev";
  expiresAt: number; // Unix epoch seconds
}

export interface PkceStatePayload {
  state: string;
  codeVerifier: string;
  nonce: string;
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

function deriveAeadKey(secret: string): Buffer {
  const raw = crypto.hkdfSync(
    "sha256",
    Buffer.from(secret, "utf8"),
    HKDF_SALT,
    HKDF_INFO,
    32
  );
  return Buffer.from(raw);
}

function base64UrlEncode(input: Buffer | string): string {
  const buf = typeof input === "string" ? Buffer.from(input, "utf8") : input;
  return buf
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function base64UrlDecodeBuffer(input: string): Buffer | null {
  if (!/^[A-Za-z0-9_-]+$/.test(input)) return null;
  const padded = input.replace(/-/g, "+").replace(/_/g, "/");
  const padLen = (4 - (padded.length % 4)) % 4;
  return Buffer.from(padded + "=".repeat(padLen), "base64");
}

/**
 * Sanitize a post-login `returnTo` redirect path to prevent open redirects
 * (including protocol-relative `//evil.com` and backslash `/\evil.com` forms).
 */
export function sanitizeReturnTo(raw: string | null | undefined): string {
  if (!raw) return "/";
  const trimmed = raw.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.includes("\\") ||
    /[\r\n\0]/.test(trimmed)
  ) {
    return "/";
  }
  try {
    const resolved = new URL(trimmed, "http://pvs.local");
    if (resolved.origin !== "http://pvs.local") return "/";
    return `${resolved.pathname}${resolved.search}${resolved.hash}`;
  } catch {
    return "/";
  }
}

/**
 * Encrypt and authenticate a JSON payload using AES-256-GCM AEAD into an opaque cookie token.
 */
export function sealSignedCookie<T extends object>(
  payload: T,
  secret?: string
): string {
  const key = deriveAeadKey(secret ?? getSigningSecret());
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  cipher.setAAD(COOKIE_AAD);
  const plaintext = Buffer.from(JSON.stringify(payload), "utf8");
  const ciphertext = Buffer.concat([cipher.update(plaintext), cipher.final()]);
  const authTag = cipher.getAuthTag();
  return [
    COOKIE_FORMAT_VERSION,
    base64UrlEncode(iv),
    base64UrlEncode(ciphertext),
    base64UrlEncode(authTag),
  ].join(".");
}

/**
 * Decrypt and verify an AES-256-GCM AEAD cookie token. Legacy unencrypted tokens are rejected.
 */
export function unsealSignedCookie<T extends object>(
  token: string | undefined,
  secret?: string
): T | null {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 4 || parts[0] !== COOKIE_FORMAT_VERSION) return null;
  const [, ivB64, ctB64, tagB64] = parts;
  if (!ivB64 || !ctB64 || !tagB64) return null;

  let key: Buffer;
  try {
    key = deriveAeadKey(secret ?? getSigningSecret());
  } catch {
    return null;
  }

  const iv = base64UrlDecodeBuffer(ivB64);
  const ciphertext = base64UrlDecodeBuffer(ctB64);
  const authTag = base64UrlDecodeBuffer(tagB64);
  if (!iv || !ciphertext || !authTag || iv.length !== 12 || authTag.length !== 16) {
    return null;
  }

  try {
    const decipher = crypto.createDecipheriv("aes-256-gcm", key, iv);
    decipher.setAAD(COOKIE_AAD);
    decipher.setAuthTag(authTag);
    const plaintext = Buffer.concat([
      decipher.update(ciphertext),
      decipher.final(),
    ]);
    return JSON.parse(plaintext.toString("utf8")) as T;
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
 * Generate RFC 7636 PKCE verifier, S256 challenge, CSRF state, and OIDC ID token nonce.
 */
export function generatePkcePair(): {
  state: string;
  codeVerifier: string;
  codeChallenge: string;
  nonce: string;
} {
  const state = base64UrlEncode(crypto.randomBytes(24));
  const codeVerifier = base64UrlEncode(crypto.randomBytes(32));
  const codeChallenge = base64UrlEncode(
    crypto.createHash("sha256").update(codeVerifier).digest()
  );
  const nonce = base64UrlEncode(crypto.randomBytes(24));
  return { state, codeVerifier, codeChallenge, nonce };
}

export function isOidcConfigured(): boolean {
  return Boolean(
    process.env.OIDC_ISSUER?.trim() && process.env.OIDC_CLIENT_ID?.trim()
  );
}

/**
 * Return the server-side OIDC issuer URL (supports Docker/K8s split-horizon via OIDC_INTERNAL_ISSUER).
 */
export function resolveOidcServerIssuer(): string {
  const internal = process.env.OIDC_INTERNAL_ISSUER?.trim();
  const external = process.env.OIDC_ISSUER?.trim() ?? "";
  return (internal || external).replace(/\/+$/, "");
}

/**
 * Rewrite a discovery endpoint URL from the public issuer origin to the internal server issuer origin.
 */
export function toInternalOidcUrl(endpointUrl: string): string {
  const internal = process.env.OIDC_INTERNAL_ISSUER?.trim().replace(/\/+$/, "");
  const external = process.env.OIDC_ISSUER?.trim().replace(/\/+$/, "");
  if (internal && external && endpointUrl.startsWith(external)) {
    return `${internal}${endpointUrl.slice(external.length)}`;
  }
  return endpointUrl;
}

/**
 * Rewrite a discovery authorization URL back to the browser-reachable public issuer origin.
 */
export function toExternalOidcUrl(endpointUrl: string): string {
  const internal = process.env.OIDC_INTERNAL_ISSUER?.trim().replace(/\/+$/, "");
  const external = process.env.OIDC_ISSUER?.trim().replace(/\/+$/, "");
  if (internal && external && endpointUrl.startsWith(internal)) {
    return `${external}${endpointUrl.slice(internal.length)}`;
  }
  return endpointUrl;
}

/**
 * Select the best RS256/ES256 JWT bearer token from an OIDC token response.
 * Supports IdPs like Dex (opaque access_token + JWT id_token) as well as Okta/Entra/Keycloak.
 */
export function selectOidcBearerToken(tokens: {
  access_token?: string;
  id_token?: string;
}): string | null {
  const pref = process.env.OIDC_BEARER_TOKEN_SOURCE?.trim().toLowerCase();
  const isJwt = (v?: string): boolean => Boolean(v && v.split(".").length === 3);
  if (pref === "id_token") return tokens.id_token || tokens.access_token || null;
  if (pref === "access_token") return tokens.access_token || tokens.id_token || null;
  if (isJwt(tokens.access_token)) return tokens.access_token!;
  if (isJwt(tokens.id_token)) return tokens.id_token!;
  return tokens.access_token || tokens.id_token || null;
}

const ROLE_PRECEDENCE: Record<PlatformRole, number> = {
  viewer: 10,
  developer: 20,
  approver: 30,
  appsec: 40,
  admin: 50,
  platform_admin: 60,
};

const SUFFIX_ROLE_MAP: Record<string, PlatformRole> = {
  viewer: "viewer",
  dev: "developer",
  developer: "developer",
  lead: "approver",
  approver: "approver",
  appsec: "appsec",
  admin: "admin",
};

const EXACT_ROLE_GROUPS: Record<string, PlatformRole> = {
  "platform-admin": "platform_admin",
  platform_admin: "platform_admin",
  "pvs-platform-admin": "platform_admin",
  appsec: "appsec",
  "pvs-appsec": "appsec",
  approver: "approver",
  "pvs-approver": "approver",
};

/**
 * Resolve squadId and highest PlatformRole from OIDC claims and groups
 * matching Python's OIDCGroupMappingConfig conventions (pvs-squad-<squad>-<role>, pvs-role-<role>).
 * Uses exact allowlisted group names rather than permissive substring checks.
 */
export function resolveOidcGroupContext(
  claims: Record<string, unknown>,
  groups: string[]
): { squadId: string; role: PlatformRole } {
  let squadId = String(claims.tenant_id ?? claims.squad_id ?? claims.org_id ?? "").trim();
  const directRole = String(claims.role ?? "").trim().toLowerCase();
  let role: PlatformRole | null =
    directRole in ROLE_PRECEDENCE ? (directRole as PlatformRole) : null;

  const promote = (cand: PlatformRole) => {
    if (!role || ROLE_PRECEDENCE[cand] > ROLE_PRECEDENCE[role]) {
      role = cand;
    }
  };

  for (const rawGrp of groups) {
    const lower = rawGrp.trim().toLowerCase();
    if (lower.startsWith("pvs-role-")) {
      const parsed = lower.slice("pvs-role-".length).replace(/-/g, "_");
      if (parsed in ROLE_PRECEDENCE) promote(parsed as PlatformRole);
      continue;
    }
    if (lower.startsWith("pvs-squad-")) {
      const rest = lower.slice("pvs-squad-".length);
      const lastDash = rest.lastIndexOf("-");
      if (lastDash > 0) {
        const suffix = rest.slice(lastDash + 1);
        const mapped = SUFFIX_ROLE_MAP[suffix];
        if (mapped) {
          if (!squadId) squadId = rest.slice(0, lastDash);
          promote(mapped);
          continue;
        }
      }
      if (!squadId && rest) squadId = rest;
      continue;
    }
    const exactMapped = EXACT_ROLE_GROUPS[lower];
    if (exactMapped) {
      promote(exactMapped);
    }
  }

  return { squadId: squadId || "default", role: role ?? "developer" };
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
  const explicitSecure = process.env.PVS_WEB_COOKIE_SECURE?.trim().toLowerCase();
  const secure =
    explicitSecure === "false" || explicitSecure === "0"
      ? false
      : explicitSecure === "true" || explicitSecure === "1"
        ? true
        : wantsCrossSiteEmbed || process.env.NODE_ENV === "production";
  return {
    httpOnly: true,
    sameSite: wantsCrossSiteEmbed ? ("none" as const) : ("lax" as const),
    secure,
    path: "/",
    maxAge: maxAgeSeconds,
  };
}
