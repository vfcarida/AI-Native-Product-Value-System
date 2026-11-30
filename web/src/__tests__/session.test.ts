import { describe, expect, it } from "vitest";
import { parseRunSsePayload } from "@/lib/api/client";
import {
  generatePkcePair,
  sealSession,
  unsealSession,
  type WebSession,
} from "@/lib/auth/session";

describe("BFF HttpOnly session signing and PKCE", () => {
  const testSecret = "unit-test-hmac-signing-key";

  it("seals and unseals a valid session cookie", () => {
    const session: WebSession = {
      userId: "lead-1",
      email: "lead@corp.internal",
      name: "Tech Lead",
      squadId: "payments-core",
      role: "approver",
      groups: ["pvs-payments-leads"],
      authMode: "oidc",
      expiresAt: Math.floor(Date.now() / 1000) + 3600,
    };

    const sealed = sealSession(session, testSecret);
    const restored = unsealSession(sealed, testSecret);
    expect(restored).toEqual(session);
  });

  it("rejects tampered cookies and expired sessions", () => {
    const validSession: WebSession = {
      userId: "dev-1",
      email: "dev@corp.internal",
      name: "Dev",
      squadId: "payments-core",
      role: "developer",
      groups: [],
      authMode: "dev",
      expiresAt: Math.floor(Date.now() / 1000) + 3600,
    };

    const sealed = sealSession(validSession, testSecret);
    const tampered = `${sealed.slice(0, -2)}AA`;
    expect(unsealSession(tampered, testSecret)).toBeNull();
    expect(unsealSession(sealed, "wrong-secret")).toBeNull();

    const expired = sealSession(
      { ...validSession, expiresAt: Math.floor(Date.now() / 1000) - 10 },
      testSecret
    );
    expect(unsealSession(expired, testSecret)).toBeNull();
  });

  it("generates RFC 7636 PKCE verifier and S256 challenge", () => {
    const pair = generatePkcePair();
    expect(pair.state.length).toBeGreaterThanOrEqual(24);
    expect(pair.codeVerifier.length).toBeGreaterThanOrEqual(40);
    expect(pair.codeChallenge.length).toBeGreaterThanOrEqual(40);
    expect(pair.codeChallenge).not.toEqual(pair.codeVerifier);
  });

  it("parses backend SSE JSON payloads cleanly", () => {
    const evt = parseRunSsePayload(
      JSON.stringify({
        seq: 7,
        event_type: "hitl.approval_progress",
        stage_name: "decision_gate",
        timestamp: "2026-11-30T12:00:00Z",
        payload: { approvals_received: 1, required_approvals: 2 },
      })
    );
    expect(evt).not.toBeNull();
    expect(evt?.seq).toBe(7);
    expect(evt?.event_type).toBe("hitl.approval_progress");
    expect(parseRunSsePayload("not-json")).toBeNull();
  });
});
