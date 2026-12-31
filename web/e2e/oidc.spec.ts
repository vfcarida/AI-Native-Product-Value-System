import { expect, test } from "@playwright/test";

test.describe("Enterprise OIDC PKCE (RS256 JWKS) Real Browser E2E", () => {
  test("OIDC-01 — Full PKCE S256 SSO Login, Zero-Token HttpOnly Cookie, Live JWKS API, SSE Stream, Token Refresh & Logout", async ({
    page,
  }) => {
    await page.goto("/dashboards");

    // 1. Dev login must be disabled; Enterprise SSO CTA must be rendered
    await expect(page.getByText("Local Dev Session")).toHaveCount(0);
    const ssoBtn = page.getByTestId("oidc-sso-login-btn");
    await expect(ssoBtn).toBeVisible();

    // 2. Click Enterprise SSO -> redirected to real RS256 OIDC IdP with PKCE S256
    await ssoBtn.click();
    await page.waitForURL(/\/authorize\?.*code_challenge_method=S256/);
    await expect(
      page.getByText("Enterprise OIDC Identity Provider (RS256 + PKCE S256)")
    ).toBeVisible();

    // 3. Authenticate as Platform Admin (payments-core) -> BFF verifies PKCE S256 & seals HttpOnly cookie
    await page.getByTestId("idp-login-admin").click();
    await page.waitForURL(/127\.0\.0\.1:3014\//);

    // 4. Verify sidebar displays OIDC identity mapped from JWT groups
    await expect(page.getByText("Ana Silva (OIDC SSO)")).toBeVisible();
    await expect(page.getByText("squad: payments-core")).toBeVisible();
    await expect(page.getByText("platform_admin (oidc)")).toBeVisible();

    // 5. Zero-Token Browser Invariant: document.cookie MUST NOT expose pvs_session or any JWT
    const clientCookies = await page.evaluate(() => document.cookie);
    expect(clientCookies).not.toContain("pvs_session");
    expect(clientCookies).not.toContain("eyJ");

    // 6. Verify Live IDP SSE Event Stream connected through authenticated OIDC BFF
    await expect(page.getByTestId("idp-live-stream-pill")).toContainText(
      /SSE:\s*live/i,
      { timeout: 15_000 }
    );

    // 7. Verify FastAPI verifies the RS256 JWT via live JWKS HTTP fetch on Catalog & Autonomous Sweep
    await page.goto("/software-catalog");
    await expect(page.getByText("Payments & Pix Core API")).toBeVisible();

    await page.goto("/automations");
    await expect(page.getByTestId("idp-scheduler-status-bar")).toBeVisible();
    await page.getByTestId("run-idp-sweep-btn").click();
    await expect(
      page.getByText(/Sweep Autônomo \(TTL \+ SLA\) concluído/i)
    ).toBeVisible();

    // 8. Rotate OIDC session via POST /api/auth/refresh
    await page.getByTestId("oidc-refresh-btn").click();
    await expect(page.getByText(/Sessão OIDC renovada/i)).toBeVisible();

    // 9. Logout clears HttpOnly session cleanly
    await page.getByTestId("sign-out-btn").click();
    await expect(page.getByTestId("oidc-sso-login-btn")).toBeVisible();
  });

  test("OIDC-02 — Group-Scoped Viewer Persona Enforces Least-Privilege Read-Only RBAC on FastAPI", async ({
    page,
  }) => {
    await page.goto("/dashboards");
    await page.getByTestId("oidc-sso-login-btn").click();
    await page.waitForURL(/\/authorize\?/);

    // Sign in as read-only checkout viewer
    await page.getByTestId("idp-login-viewer").click();
    await page.waitForURL(/127\.0\.0\.1:3014\//);

    await expect(page.getByText("Lucas Viewer (OIDC SSO)")).toBeVisible();
    await expect(page.getByText("squad: checkout")).toBeVisible();
    await expect(page.getByText("viewer (oidc)")).toBeVisible();

    // Read-only Software Catalog succeeds under real RS256 JWKS verification
    await page.goto("/software-catalog");
    await expect(page.getByText("Payments & Pix Core API")).toBeVisible();

    // Mutating write endpoint MUST be rejected with HTTP 403 by FastAPI RBAC
    const sweepStatus = await page.evaluate(async () => {
      const resp = await fetch("/api/proxy/api/v1/idp/ops/sweep", {
        method: "POST",
      });
      return resp.status;
    });
    expect(sweepStatus).toBe(403);

    // Wave 25 & 26 read-only views succeed while mutating POSTs fail-closed with HTTP 403
    await page.goto("/pr-governance");
    await expect(page.getByTestId("page-heading")).toBeVisible();
    const prGovMutateStatus = await page.evaluate(async () => {
      const resp = await fetch("/api/proxy/api/v1/pr-governance/runtime-shields", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          finding_id: "f-viewer-attempt",
          repo: "bank/pix-gateway",
          service_name: "pix-gateway",
          technology: "ebpf_tetragon",
        }),
      });
      return resp.status;
    });
    expect(prGovMutateStatus).toBe(403);

    await page.goto("/calibration");
    await expect(page.getByTestId("blind-review-workbench")).toBeVisible();
    const calMutateStatus = await page.evaluate(async () => {
      const resp = await fetch("/api/proxy/api/v1/calibration/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "Unauthorized viewer session",
          mode: "grounding",
          items: [{ item_id: "v1", claim_text: "Unauthorized mutation attempt" }],
        }),
      });
      return resp.status;
    });
    expect(calMutateStatus).toBe(403);
  });
});
