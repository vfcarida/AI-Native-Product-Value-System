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
  refreshToken?: string;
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

/**
 * Resolve squadId and highest PlatformRole from OIDC claims and groups
 * matching Python's OIDCGroupMappingConfig conventions (pvs-squad-<squad>-<role>, pvs-role-<role>).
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
    if (lower.includes("platform-admin") || lower.includes("platform_admin")) {
      promote("platform_admin");
    } else if (lower.includes("appsec") || lower.includes("security")) {
      promote("appsec");
    } else if (lower.includes("lead") || lower.includes("approver")) {
      promote("approver");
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
