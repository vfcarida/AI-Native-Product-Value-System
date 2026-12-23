import crypto from "node:crypto";

const ALLOWED_ALGS = new Set(["RS256", "ES256"]);
const CLOCK_SKEW_SECONDS = 30;

export class OidcVerificationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OidcVerificationError";
  }
}

interface JwkEntry extends crypto.JsonWebKey {
  kid?: string;
  alg?: string;
  use?: string;
}

function decodeBase64UrlToBuffer(segment: string): Buffer {
  if (!/^[A-Za-z0-9_-]+$/.test(segment)) {
    throw new OidcVerificationError("Malformed base64url segment in JWT");
  }
  const padded = segment.replace(/-/g, "+").replace(/_/g, "/");
  const padLen = (4 - (padded.length % 4)) % 4;
  return Buffer.from(padded + "=".repeat(padLen), "base64");
}

function parseJsonSegment(segment: string, label: string): Record<string, unknown> {
  try {
    const parsed = JSON.parse(decodeBase64UrlToBuffer(segment).toString("utf8"));
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("not an object");
    }
    return parsed as Record<string, unknown>;
  } catch {
    throw new OidcVerificationError(`Invalid JWT ${label} encoding`);
  }
}

function selectJwk(keys: JwkEntry[], kid: string | undefined): JwkEntry {
  if (kid) {
    const match = keys.find((k) => k.kid === kid);
    if (!match) {
      throw new OidcVerificationError("Unknown OIDC JWKS signing key id");
    }
    return match;
  }
  if (keys.length === 1 && keys[0]) {
    return keys[0];
  }
  throw new OidcVerificationError("OIDC JWT missing kid for multi-key JWKS");
}

function verifyAudience(audClaim: unknown, expectedAudience: string): boolean {
  if (typeof audClaim === "string") {
    return audClaim === expectedAudience;
  }
  if (Array.isArray(audClaim)) {
    return audClaim.some((item) => String(item) === expectedAudience);
  }
  return false;
}

function verifyNonceConstantTime(actual: unknown, expected: string): boolean {
  if (typeof actual !== "string" || !actual) return false;
  const a = Buffer.from(actual, "utf8");
  const b = Buffer.from(expected, "utf8");
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

/**
 * Fetch provider JWKS and verify an OIDC RS256/ES256 JWT signature, exp, nbf, iss, aud, and nonce
 * using Node.js native `crypto.createPublicKey({ format: "jwk" })` (zero external dependencies).
 */
export async function verifyOidcJwt(options: {
  token: string;
  jwksUri: string;
  expectedIssuer: string;
  expectedAudience: string;
  expectedNonce?: string;
}): Promise<Record<string, unknown>> {
  const { token, jwksUri, expectedIssuer, expectedAudience, expectedNonce } = options;
  const parts = token.split(".");
  if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) {
    throw new OidcVerificationError("Malformed OIDC JWT structure");
  }

  const header = parseJsonSegment(parts[0], "header");
  const payload = parseJsonSegment(parts[1], "payload");
  const alg = String(header.alg ?? "");
  if (!ALLOWED_ALGS.has(alg)) {
    throw new OidcVerificationError(`Disallowed OIDC JWT algorithm: ${alg}`);
  }

  const jwksRes = await fetch(jwksUri, { cache: "no-store" });
  if (!jwksRes.ok) {
    throw new OidcVerificationError(`Failed to fetch OIDC JWKS (HTTP ${jwksRes.status})`);
  }
  const jwksDoc = (await jwksRes.json()) as { keys?: unknown };
  if (!Array.isArray(jwksDoc.keys) || jwksDoc.keys.length === 0) {
    throw new OidcVerificationError("OIDC JWKS document missing keys array");
  }

  const kid = typeof header.kid === "string" && header.kid.trim() ? header.kid.trim() : undefined;
  const jwk = selectJwk(jwksDoc.keys as JwkEntry[], kid);

  let publicKey: crypto.KeyObject;
  try {
    publicKey = crypto.createPublicKey({ key: jwk, format: "jwk" });
  } catch {
    throw new OidcVerificationError("Invalid JWK public key material");
  }

  const signingInput = Buffer.from(`${parts[0]}.${parts[1]}`, "ascii");
  const signature = decodeBase64UrlToBuffer(parts[2]);
  const verifyTarget =
    alg === "ES256"
      ? { key: publicKey, dsaEncoding: "ieee-p1363" as const }
      : publicKey;
  const validSig = crypto.verify("sha256", signingInput, verifyTarget, signature);
  if (!validSig) {
    throw new OidcVerificationError("Invalid OIDC JWT signature");
  }

  const nowSec = Math.floor(Date.now() / 1000);
  if (typeof payload.exp !== "number" || nowSec > payload.exp + CLOCK_SKEW_SECONDS) {
    throw new OidcVerificationError("OIDC JWT token expired or missing exp");
  }
  if (typeof payload.nbf === "number" && nowSec < payload.nbf - CLOCK_SKEW_SECONDS) {
    throw new OidcVerificationError("OIDC JWT token not yet valid");
  }

  const normalizedExpectedIss = expectedIssuer.replace(/\/+$/, "");
  const actualIss = String(payload.iss ?? "").replace(/\/+$/, "");
  if (!normalizedExpectedIss || actualIss !== normalizedExpectedIss) {
    throw new OidcVerificationError("OIDC JWT issuer mismatch");
  }
  if (!verifyAudience(payload.aud, expectedAudience)) {
    throw new OidcVerificationError("OIDC JWT audience mismatch");
  }
  if (expectedNonce && !verifyNonceConstantTime(payload.nonce, expectedNonce)) {
    throw new OidcVerificationError("OIDC JWT nonce mismatch");
  }

  return payload;
}
