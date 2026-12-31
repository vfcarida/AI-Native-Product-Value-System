import { expect, test, type Page } from "@playwright/test";

async function signInLocalDev(page: Page, startPath = "/dashboards"): Promise<void> {
  await page.goto(startPath);
  await expect(page.getByTestId("control-plane-health")).toContainText("Control Plane Ready");

  const signOutBtn = page.getByRole("button", { name: "Sign Out" });
  if (await signOutBtn.isVisible().catch(() => false)) {
    return;
  }

  await page.getByRole("button", { name: "Local Dev Session", exact: true }).click();
  const modal = page.getByRole("dialog", { name: /Local Developer Session/i });
  await expect(modal).toBeVisible();
  await modal.getByRole("button", { name: "Start Session" }).click();
  await expect(modal).toBeHidden();
  await expect(page.getByText("platform_admin (dev)")).toBeVisible();
}

test.describe("AI-Native Product Value Platform — Real Browser E2E", () => {
  test("01 — BFF Dev Login, Spotlight Search (⌘P) & Entity Detail Topology Graph", async ({
    page,
  }) => {
    await signInLocalDev(page, "/dashboards");

    await expect(page.getByTestId("my-work-waiting")).toBeVisible();

    await page.getByTestId("open-spotlight-button").click();
    const spotlight = page.getByTestId("spotlight-modal");
    await expect(spotlight).toBeVisible();

    const searchInput = spotlight.locator("input");
    await searchInput.fill("payments");
    await expect(spotlight.getByText("Payments & Pix Core API")).toBeVisible();
    await spotlight.getByText("Payments & Pix Core API").click();

    await expect(page).toHaveURL(/\/software-catalog\/service\/payments-api$/);
    await expect(page.getByRole("heading", { name: "Payments & Pix Core API" })).toBeVisible();
    await expect(
      page.getByRole("heading", { name: /Computed Properties/i })
    ).toBeVisible();

    await page.getByRole("button", { name: /Related Entities/i }).click();
    await expect(page.locator(".react-flow")).toBeVisible();
  });

  test("02 — Spec Studio 4-Agent Review, Board Decomposition & Autonomous Agent Dispatch", async ({
    page,
  }) => {
    await signInLocalDev(page, "/specs");

    await page.getByRole("button", { name: "Nova Spec Executável" }).click();
    await page
      .getByPlaceholder(/Cobrança Recorrente via Pix/i)
      .fill("Pix Recorrente E2E Playwright");
    await page
      .getByPlaceholder(/Qual dor do cliente/i)
      .fill("Reduzir churn de PMEs em 30% com cobrança recorrente auditável via Pix.");
    await page.getByRole("button", { name: "Criar Spec" }).click();

    await expect(page.getByTestId("spec-completeness-score")).toBeVisible();
    await expect(page.getByText("Pix Recorrente E2E Playwright").first()).toBeVisible();

    await page.getByRole("button", { name: "Rodar Revisão dos 4 Agentes" }).click();
    await expect(page.getByText("approve_with_conditions").first()).toBeVisible();
    await expect(page.getByText(/ADR: Architectural Contract/i).first()).toBeVisible();

    await page.getByRole("button", { name: "Decompor no Board" }).click();
    await expect(page.getByRole("link", { name: "Abrir Product Delivery Board" })).toBeVisible();
    await page.getByRole("link", { name: "Abrir Product Delivery Board" }).click();

    await expect(page).toHaveURL(/\/board$/);
    const specReadyCol = page.getByTestId("board-col-spec_ready");
    await expect(specReadyCol).toContainText("Pix Recorrente E2E Playwright");

    await specReadyCol.getByText(/Pix Recorrente E2E Playwright/i).first().click();
    const drawer = page.getByTestId("board-card-drawer");
    await expect(drawer).toBeVisible();

    await drawer.getByRole("button", { name: "Disparar Agente Autônomo" }).click();
    await expect(drawer.getByRole("link", { name: /Abrir Run/i })).toBeVisible();
  });

  test("03 — Self-Service Dynamic JSON-Schema Modal, Scorecards & Automations TTL Sweep", async ({
    page,
  }) => {
    await signInLocalDev(page, "/self-service");

    const scaleCard = page.getByTestId("action-card-scale_service_replicas");
    await expect(scaleCard).toBeVisible();
    await scaleCard.getByRole("button", { name: /Scale/i }).click();

    const modal = page.getByTestId("self-service-modal");
    await expect(modal).toBeVisible();
    await modal.getByLabel(/Change Rationale/i).fill("E2E peak traffic autoscaling test");
    await modal.getByRole("button", { name: "Scale" }).click();

    await expect(modal).toBeHidden();
    await expect(page.locator("table")).toContainText("Scale Service Replicas (Day-2)");
    await expect(page.locator("table")).toContainText("succeeded");

    await page.goto("/scorecards");
    await expect(page.getByText("Production Readiness").first()).toBeVisible();

    await page.goto("/automations");
    await expect(
      page.getByText("Auto-Cleanup Expired Ephemeral Environments (TTL)").first()
    ).toBeVisible();
    await page.getByRole("button", { name: "Executar Trigger Agora" }).click();
    await expect(page.getByText(/runs:\s*[1-9]/i).first()).toBeVisible();
  });

  test("04 — Dashboards Natural-Language AI Widget Builder", async ({ page }) => {
    await signInLocalDev(page, "/dashboards");
    await expect(page.getByTestId("my-work-waiting")).toBeVisible();

    const promptInput = page.getByLabel("Ask AI to build a dashboard widget");
    await promptInput.fill("Add a donut chart of AI Agent Governance scorecard");
    await page.getByRole("button", { name: "+ AI Widget" }).click();

    await expect(
      page.getByText("Add a donut chart of AI Agent Governance scorecard").first()
    ).toBeVisible();
  });

  test("05 — Outcomes Causal Calibration & Governance Cedar Policy Simulator", async ({
    page,
  }) => {
    await signInLocalDev(page, "/outcomes");

    await page.getByRole("button", { name: "Registrar Outcome & Calibrar Memória" }).click();
    await expect(page.getByTestId("twin-calibration-banner")).toBeVisible();
    await expect(page.getByTestId("twin-calibration-banner")).toContainText(
      "Learning Loop ativo"
    );

    await page.goto("/governance");
    await expect(page.getByTestId("owasp-posture-grid")).toContainText("OWASP 10/10");

    const sim = page.getByTestId("cedar-policy-simulator");
    await sim.getByRole("button", { name: "Evaluate Cedar Policy" }).click();
    await expect(page.getByTestId("cedar-simulation-result")).toContainText("Decision:");
  });

  test("06 — Conversational AG-UI Co-Pilot SSE Streaming, GenUI Card & Memory Approval", async ({
    page,
  }) => {
    await signInLocalDev(page, "/studio");

    await page.getByTestId("open-copilot-button").click();
    const drawer = page.getByTestId("copilot-drawer");
    await expect(drawer).toBeVisible();

    const composer = drawer.getByLabel("Mensagem para o AI Co-Pilot");
    await composer.fill(
      "Lembre que clientes PME exigem Pix sem fidelidade e monte um Focus Group com gêmeos digitais"
    );
    await drawer.getByRole("button", { name: "Enviar mensagem" }).click();

    await expect(drawer.getByText("Painel Sugerido de Gêmeos Digitais")).toBeVisible({
      timeout: 25_000,
    });
    await expect(drawer.getByText("Memory Inbox Proposal")).toBeVisible();

    await drawer.getByRole("button", { name: "Aprovar na Memória" }).click();
    await expect(drawer.getByText("Status: Aprovada na memória")).toBeVisible();
  });

  test("07 — Scorecard Rules Studio: Add Rule, Live Dry-Run Preview & Persist", async ({
    page,
  }) => {
    await signInLocalDev(page, "/scorecards");

    await page.getByTestId("tab-rules-studio").click();
    await expect(page.getByTestId("scorecard-rules-studio")).toBeVisible();

    const addForm = page.getByTestId("add-scorecard-rule-form");
    await addForm.getByPlaceholder(/Cobertura de Testes/i).fill("Cobertura Mínima E2E >= 85%");
    await addForm.getByLabel(/Propriedade da Entidade/i).fill("test_coverage_pct");
    await addForm.getByLabel(/Operador/i).selectOption("gte");
    await addForm.getByLabel(/Valor Esperado/i).fill("85");
    await addForm.getByRole("button", { name: "Adicionar Regra" }).click();

    await expect(
      page.getByTestId("scorecard-rules-studio").getByText("Cobertura Mínima E2E >= 85%")
    ).toBeVisible();

    await page.getByTestId("scorecard-dry-run-btn").click();
    const previewPanel = page.getByTestId("scorecard-dry-run-panel");
    await expect(previewPanel).toContainText("projected");
    await expect(previewPanel).toContainText("Impacto por Entidade");

    await page.getByTestId("scorecard-save-rules-btn").click();
    await expect(page.getByText("Regras do Scorecard salvas")).toBeVisible();

    await page.reload();
    await page.getByTestId("tab-rules-studio").click();
    await expect(
      page.getByTestId("scorecard-rules-studio").getByText("Cobertura Mínima E2E >= 85%")
    ).toBeVisible();
  });

  test("08 — Blueprint Property Builder, Self-Service Form Builder & Reactive Automation Builder", async ({
    page,
  }) => {
    await signInLocalDev(page, "/blueprints");

    await page.getByTestId("toggle-blueprint-prop-builder").click();
    const bpBuilder = page.getByTestId("blueprint-prop-builder");
    await expect(bpBuilder).toBeVisible();
    await bpBuilder.getByPlaceholder(/compliance_tier/i).fill("compliance_tier");
    await bpBuilder.getByRole("button", { name: "Salvar no Blueprint" }).click();
    await expect(page.getByText("compliance_tier").first()).toBeVisible();

    await page.goto("/self-service");
    await page.getByTestId("open-action-builder-btn").click();
    const actionModal = page.getByTestId("action-builder-modal");
    await expect(actionModal).toBeVisible();
    await expect(actionModal).toContainText("Live Developer Form Preview");
    await actionModal.getByPlaceholder("rotate_service_secrets").fill("e2e_rotate_keys");
    await actionModal.getByPlaceholder("Rotate Service Secrets").fill("Rotate Keys E2E");
    await actionModal.getByRole("button", { name: "Publicar Self-Service Action" }).click();
    await expect(actionModal).toBeHidden();
    await expect(page.getByTestId("action-card-e2e_rotate_keys")).toBeVisible();

    await page.goto("/automations");
    await page.getByTestId("open-automation-builder-btn").click();
    const autoForm = page.getByTestId("automation-builder-form");
    await expect(autoForm).toBeVisible();
    await autoForm.getByPlaceholder(/Abrir Card no Board/i).fill("Auto-Board Card CVE E2E");
    await autoForm.getByRole("button", { name: "Criar Automação Reativa" }).click();
    await expect(autoForm).toBeHidden();
    await expect(page.getByText("Auto-Board Card CVE E2E").first()).toBeVisible();
    await expect(page.locator(".react-flow")).toBeVisible();
  });

  test("09 — Live IDP SSE Stream, Autonomous TTL+SLA Sweep, External Backends & Ocean Live Webhook Panel", async ({
    page,
  }) => {
    await signInLocalDev(page, "/automations");

    // 1. Live SSE indicator connects over authenticated BFF proxy
    await expect(page.getByTestId("idp-live-stream-pill")).toContainText(
      /SSE:\s*live/i,
      { timeout: 15_000 }
    );

    // 2. Autonomous Scheduler status bar & manual TTL + SLA sweep
    const schedBar = page.getByTestId("idp-scheduler-status-bar");
    await expect(schedBar).toBeVisible();
    await page.getByTestId("run-idp-sweep-btn").click();
    await expect(
      page.getByText(/Sweep Autônomo \(TTL \+ SLA\) concluído/i)
    ).toBeVisible();

    // 3. Self-Service Action Form Builder exposes real external Execution Backends
    await page.goto("/self-service");
    await page.getByTestId("open-action-builder-btn").click();
    const backendSel = page.getByTestId("action-backend-select");
    await expect(backendSel).toBeVisible();
    await backendSel.selectOption("webhook");
    await expect(
      page.getByPlaceholder("https://hooks.internal.corp/deploy")
    ).toBeVisible();
    await backendSel.selectOption("github_workflow");
    await expect(page.getByPlaceholder("deploy-service.yml")).toBeVisible();
    await page.getByTestId("action-builder-modal").getByRole("button", { name: "Cancelar" }).click();

    // 4. Integrations Hub exposes Ocean Live Pull mode & Signed Webhook endpoint
    await page.goto("/integrations");
    await expect(page.getByTestId("ocean-sync-mode-select")).toBeVisible();
    await expect(page.getByText(/\/api\/v1\/webhooks\/ocean\//)).toBeVisible();
    await page.getByRole("button", { name: /Save & Sync Catalog/i }).click();
    await expect(page.getByText(/Sincronização Ocean concluída/i)).toBeVisible();
  });

  test("10 — Factory Blueprint Studio, Zero-FDE Preview, 7-Pillar Agent Readiness Radar & Context X-Ray", async ({
    page,
  }) => {
    await signInLocalDev(page, "/fabric");

    // 1. Factory Blueprint Studio renders ReactFlow DAG and toggles cleanly to factory.yaml
    const studio = page.getByTestId("factory-blueprint-studio");
    await expect(studio).toBeVisible();
    await expect(studio.locator(".react-flow")).toBeVisible();
    await page.getByTestId("toggle-factory-yaml-btn").click();
    const yamlBlock = page.getByTestId("factory-yaml-code");
    await expect(yamlBlock).toBeVisible();
    await expect(yamlBlock).toContainText("apiVersion: pvs.io/v1alpha1");
    await expect(yamlBlock).toContainText("SoftwareFactory");
    await page.getByTestId("toggle-blueprint-canvas-btn").click();

    // 2. Zero-FDE pvs init Preview
    await page.getByTestId("run-factory-init-preview-btn").click();
    const previewPanel = page.getByTestId("factory-init-preview-panel");
    await expect(previewPanel).toBeVisible();
    await expect(previewPanel).toContainText("python");

    // 3. 7-Pillar Repository Agent Readiness Radar + Catalog Sync
    await page.getByTestId("scan-readiness-btn").click();
    const readinessPanel = page.getByTestId("agent-readiness-panel");
    await expect(readinessPanel).toBeVisible();
    await expect(readinessPanel).toContainText("L4_AUTONOMOUS");
    await expect(readinessPanel).toContainText("Style & Linting");
    await expect(readinessPanel).toContainText("Security & Secrets Management");

    // 4. Context X-Ray Manifest & Transparent Cost-per-PR Inspector
    await page.getByTestId("run-context-xray-btn").click();
    const xrayResults = page.getByTestId("context-xray-results");
    await expect(xrayResults).toBeVisible();
    await expect(xrayResults).toContainText("AGENTS.md:");
    await expect(xrayResults).toContainText("Cost-per-PR (USD Real)");

    // 5. IDP Maturity Scorecards exposes native agent-readiness 7-Pillar Scorecard
    await page.goto("/scorecards");
    await expect(page.getByText(/Repository Agent Readiness/i).first()).toBeVisible();
  });

  test("11 — Context & Skills Registry, Baseline vs. With-Skill Eval, MCP AutoCrawler & Spec Interview/Eval", async ({
    page,
  }) => {
    await signInLocalDev(page, "/registry");

    // 1. Seeded Context Tiles & Library Specs render cleanly
    await expect(page.getByTestId("skills-registry-catalog")).toBeVisible();
    await expect(page.getByTestId("tile-card-fastapi-async-patterns")).toBeVisible();
    await expect(page.getByTestId("tile-card-security-guard")).toBeVisible();

    // 2. Run Empirical Baseline vs. With-Skill Task Eval
    await page.getByTestId("eval-tile-fastapi-async-patterns").click();
    const evalPanel = page.getByTestId("skill-eval-comparison-panel");
    await expect(evalPanel).toBeVisible();
    await expect(evalPanel).toContainText(/approved/i);
    await expect(evalPanel).toContainText(/With-Skill/i);

    // 3. Install Preview shows pvs-skills.lock + SHA-256
    await page.getByTestId("install-preview-tile-fastapi-async-patterns").click();
    const installPanel = page.getByTestId("tile-install-preview-panel");
    await expect(installPanel).toBeVisible();
    await expect(installPanel).toContainText("pvs-skills.lock");

    // 4. MCP AutoCrawler: Crawl Sample OpenAPI -> Approve -> Revoke toggle appears
    await page.getByTestId("crawl-sample-openapi-btn").click();
    const approveBtn = page.getByTestId("approve-mcp-internal_payments.refund_charge");
    await expect(approveBtn).toBeVisible();
    await approveBtn.click();
    await expect(
      page.getByTestId("revoke-mcp-internal_payments.refund_charge")
    ).toBeVisible();

    // 5. Spec Studio: Clarifying Interview Gate, spec-driven-eval & Spec-Anchored Git Sync
    await page.goto("/specs");
    await page.getByRole("button", { name: "Nova Spec Executável" }).click();
    await page
      .getByPlaceholder(/Cobrança Recorrente via Pix/i)
      .fill("Wave 17 Spec Interview E2E");
    await page
      .getByPlaceholder(/Qual dor do cliente/i)
      .fill("Proteger API com cota multi-tenant auditável.");
    await page.getByRole("button", { name: "Criar Spec" }).click();

    const interviewBtn = page.getByTestId("start-spec-interview-btn");
    await expect(interviewBtn).toBeVisible();
    await interviewBtn.click();
    const applyBtn = page.getByTestId("apply-spec-interview-btn");
    await expect(applyBtn).toBeVisible();
    await applyBtn.click();

    await page.getByTestId("run-spec-driven-eval-btn").click();
    const evalRes = page.getByTestId("spec-driven-eval-results");
    await expect(evalRes).toBeVisible();
    await expect(evalRes).toContainText(/Compliance:/i);

    await page.getByTestId("sync-spec-git-btn").click();
    const gitPreview = page.getByTestId("spec-git-sync-preview");
    await expect(gitPreview).toBeVisible();
    await expect(gitPreview).toContainText("docs/specs/SPEC-");
  });

  test("12 — Multiplayer Mission Control, Inline Split-Diff Re-Prompt, Shadow Parity Lab & Loops 2/5", async ({
    page,
  }) => {
    await signInLocalDev(page, "/missions");

    // 1. Fleet Task Matrix & Seeded Multi-Milestone Mission with Inline Split-Diff Studio
    await expect(page.getByTestId("fleet-task-matrix")).toBeVisible();
    await expect(page.getByTestId("inline-split-diff-studio")).toBeVisible();

    // 2. Mid-flight Pause -> Resume controls update mission status deterministically
    await page.getByTestId("mission-pause-btn").click();
    await expect(page.getByTestId("selected-mission-status")).toContainText(/paused/i);
    await page.getByTestId("mission-resume-btn").click();
    await expect(page.getByTestId("selected-mission-status")).toContainText(/working/i);

    // 3. Moving-Target Parity Drift Watcher detects overlapping upstream change
    await page.getByTestId("mission-moving-target-btn").click();
    const driftBox = page.getByTestId("moving-target-alert-box");
    await expect(driftBox).toBeVisible();
    await expect(driftBox).toContainText(/main-head-9f2a1c/i);

    // 4. Inline Split-Diff Comment triggers guarded 1-Click Agent Re-Prompt
    await page.getByTestId("inline-diff-reprompt-btn").click();
    const commentsList = page.getByTestId("inline-diff-comments-list");
    await expect(commentsList).toBeVisible();
    await expect(commentsList).toContainText(/re-prompt verified/i);

    // 5. Navigate to /fabric: Shadow Differential Verification & Privacy-Safe Parity Lab
    await page.goto("/fabric");
    await expect(page.getByTestId("shadow-parity-lab")).toBeVisible();
    await page.getByTestId("run-shadow-parity-btn").click();
    const shadowResults = page.getByTestId("shadow-parity-results");
    await expect(shadowResults).toBeVisible();
    await expect(shadowResults).toContainText(/PRIVACY_SAFE/i);
    await expect(shadowResults).toContainText(/encoding_mismatch/i);
    await expect(shadowResults).toContainText(/pii_stripped/i);

    // 6. Live Loop 2 (Self-Healing CI + AST Assertion Guard) & Loop 5 (Merge Queue)
    await expect(page.getByTestId("loops-235-console")).toBeVisible();
    await page.getByTestId("run-self-heal-ci-btn").click();
    const ciResult = page.getByTestId("self-heal-ci-result");
    await expect(ciResult).toBeVisible();
    await expect(ciResult).toContainText(/invariants_passed:\s*false/i);

    await page.getByTestId("submit-merge-queue-btn").click();
    const mqResult = page.getByTestId("merge-queue-result");
    await expect(mqResult).toBeVisible();
    await expect(mqResult).toContainText(/verified-main:/i);
  });

  test("13 — Wave 19: PT-BR/EN i18n Toggle, Outermost Rule Compiler, Autonomous SRE HITL & BYO Harness Federation", async ({
    page,
  }) => {
    await signInLocalDev(page, "/fabric");

    // 1. Unified PT-BR / EN Locale Switcher updates UI live
    const localeBtn = page.getByTestId("locale-toggle-btn");
    await expect(localeBtn).toBeVisible();
    await expect(localeBtn).toContainText("PT-BR");
    await localeBtn.click();
    await expect(localeBtn).toContainText("EN");
    await localeBtn.click();
    await expect(localeBtn).toContainText("PT-BR");

    // 2. Outermost Memory Loop — Retrospective & AGENTS.md Rule Compiler
    await expect(page.getByTestId("retrospective-compiler-panel")).toBeVisible();
    await page.getByTestId("run-retrospective-btn").click();
    const approveProposalBtn = page.getByTestId("approve-proposal-ret_unicode_parity_01");
    await expect(approveProposalBtn).toBeVisible();
    await approveProposalBtn.click();
    await expect(page.getByTestId("proposal-card-ret_unicode_parity_01")).toContainText(
      /approved/i
    );

    // 3. Autonomous CVE & SLO SRE Agent + HITL Approval
    await expect(page.getByTestId("autonomous-sre-panel")).toBeVisible();
    await page.getByTestId("trigger-cve-sre-btn").click();
    await expect(page.getByText(/CVE-2026-59210/i).first()).toBeVisible();
    await page.getByTestId("trigger-slo-sre-btn").click();
    await expect(page.getByText(/CheckoutP99LatencyBurn/i).first()).toBeVisible();
    const approveSreBtn = page.getByTestId("approve-sre-sre_cve_seeded_01");
    await expect(approveSreBtn).toBeVisible();
    await approveSreBtn.click();
    await expect(page.getByTestId("sre-run-card-sre_cve_seeded_01")).toContainText(
      /HITL:\s*approved/i
    );

    // 4. Multi-Harness BYO Agent Federation (pvs exec & Local<->Cloud Handoff)
    await expect(page.getByTestId("byo-harness-panel")).toBeVisible();
    await page.getByTestId("run-byo-harness-btn").click();
    const harnessRes = page.getByTestId("byo-harness-result");
    await expect(harnessRes).toBeVisible();
    await expect(harnessRes).toContainText(/claude-code/i);
    await expect(harnessRes).toContainText(/cedar_allowed:\s*true/i);
    await expect(harnessRes).toContainText(/local_worktree\s*→\s*cloud_microvm/i);
  });

  test("14 — Wave 20: Live RuleWriter Diff Preview, Live SRE Connector Dispatch & Zero-PII Live Shadow Replay Probe", async ({
    page,
  }) => {
    await signInLocalDev(page, "/fabric");

    // 1. Approving a retrospective proposal generates a LiveRuleWriter unified diff preview
    const approveProp = page.getByTestId("approve-proposal-ret_assertion_guard_02");
    await expect(approveProp).toBeVisible();
    await approveProp.click();
    const diffPreview = page.getByTestId("live-rule-diff-preview");
    await expect(diffPreview).toBeVisible();
    await expect(diffPreview).toContainText(/LiveRuleWriter Preview/i);
    await expect(diffPreview).toContainText(/dry_run:\s*true/i);

    // 2. HITL-approved SRE run dispatches through LiveSREConnector (Flagger Canary / GitHub Draft PR)
    const approveSlo = page.getByTestId("approve-sre-sre_slo_seeded_02");
    await expect(approveSlo).toBeVisible();
    await approveSlo.click();
    const dispatchBtn = page.getByTestId("dispatch-sre-sre_slo_seeded_02");
    await expect(dispatchBtn).toBeVisible();
    await dispatchBtn.click();
    const receipt = page.getByTestId("sre-receipt-sre_slo_seeded_02");
    await expect(receipt).toBeVisible();
    await expect(receipt).toContainText(/flagger_canary_rollback/i);
    await expect(receipt).toContainText(/manifest_ready|dispatched/i);

    // 3. Live ASGI/HTTP Zero-PII Shadow Replay Probe executes & returns 100% parity
    await page.getByTestId("live-shadow-replay-btn").click();
    const probeRes = page.getByTestId("live-shadow-replay-result");
    await expect(probeRes).toBeVisible();
    await expect(probeRes).toContainText(/parity:\s*100%/i);
    await expect(probeRes).toContainText(/allow_canary_cutover/i);
    await expect(probeRes).toContainText(/privacy_safe:\s*true/i);
  });

  test("15 — Wave 21: Playwright Visual Proof Bundle, Multiplayer Presence & Bidirectional ChatOps HITL", async ({
    page,
  }) => {
    await signInLocalDev(page, "/missions");

    // 1. Live Multiplayer Presence bar renders active reviewer
    const presenceBar = page.getByTestId("mission-presence-bar");
    await expect(presenceBar).toBeVisible();
    await expect(presenceBar).toContainText(/Live Presence/i);

    // 2. Capture Visual Proof Evidence Bundle (SHA-256 + SVG preview + worker log stream)
    await page.getByTestId("capture-visual-proof-btn").click();
    const proofArtifact = page.getByTestId("visual-proof-artifact");
    await expect(proofArtifact).toBeVisible();
    await expect(proofArtifact).toContainText(/proof_id:\s*vpf_/i);
    await expect(proofArtifact).toContainText(/console_errors:\s*0/i);
    await expect(page.getByTestId("mission-worker-logs")).toContainText(/Visual Proof captured/i);

    // 3. Bidirectional ChatOps HITL Bridge (Slack card preview + /pvs approve execution)
    await expect(page.getByTestId("chatops-hitl-panel")).toBeVisible();
    await page.getByTestId("chatops-notify-btn").click();
    const receiptBox = page.getByTestId("chatops-receipt-box");
    await expect(receiptBox).toBeVisible();
    await expect(receiptBox).toContainText(/preview_ready/i);

    await page.getByTestId("chatops-exec-btn").click();
    const decisionOut = page.getByTestId("chatops-decision-result");
    await expect(decisionOut).toBeVisible();
    await expect(decisionOut).toContainText(/ret_prune_legacy_03\s*=\s*APPROVE/i);
    await expect(decisionOut).toContainText(/chatops:slack:/i);
  });

  test("16 — Wave 22: Full 27-Page Global i18n (PT-BR <-> EN), Light/Dark Theme Toggle & WCAG Mobile Drawer", async ({
    page,
  }) => {
    await signInLocalDev(page, "/dashboards");

    // 1. Default PT-BR translates page heading + sidebar nav live, switches to EN, and persists reload
    await expect(page.getByTestId("page-heading")).toContainText(/Meu Trabalho/i);
    const localeBtn = page.getByTestId("locale-toggle-btn");
    await localeBtn.click();
    await expect(localeBtn).toContainText("EN");
    await expect(page.getByTestId("page-heading")).toContainText(/My Work/i);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");

    // Navigate to /outcomes and verify live EN translation persists across pages & reload
    await page.goto("/outcomes");
    await expect(page.getByTestId("page-heading")).toContainText(/Digital Twin vs\. Reality/i);
    await page.reload();
    await expect(page.getByTestId("page-heading")).toContainText(/Digital Twin vs\. Reality/i);

    // Restore PT-BR cleanly
    await page.getByTestId("locale-toggle-btn").click();
    await expect(page.getByTestId("page-heading")).toContainText(/Gêmeo Digital vs\. Realidade/i);

    // 2. Light/Dark Theme toggle updates data-theme cleanly
    const themeBtn = page.getByTestId("theme-toggle-btn");
    await expect(themeBtn).toBeVisible();
    await themeBtn.click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await themeBtn.click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    // 3. WCAG Skip-to-Main link & Mobile Drawer responsiveness
    await expect(page.getByTestId("skip-to-main-link")).toHaveAttribute("href", "#main-content");
    await expect(page.locator("main#main-content")).toHaveAttribute("tabindex", "-1");
    await page.setViewportSize({ width: 390, height: 844 });
    const mobileBtn = page.getByTestId("mobile-menu-toggle-btn");
    await expect(mobileBtn).toBeVisible();
    await mobileBtn.click();
    await expect(mobileBtn).toHaveAttribute("aria-expanded", "true");
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("17 — v7.0.0: Smoke Navigation Across Remaining Core Portal Routes (Zero Console Errors)", async ({
    page,
  }) => {
    await signInLocalDev(page, "/dashboards");

    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => {
      pageErrors.push(err.message);
    });

    const routes = [
      "/",
      "/approvals",
      "/catalog",
      "/discovery",
      "/experiments",
      "/finops",
      "/flags",
      "/memory",
      "/simulations",
    ];
    for (const route of routes) {
      await page.goto(route);
      await expect(page.locator("main#main-content")).toBeVisible();
      await expect(page.getByTestId("control-plane-health")).toContainText("Control Plane Ready");
    }

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });

  test("18 — Wave 25: EverydayBench Blind Human Calibration Workbench (Anti-Anchoring Unlock & Measurement Science)", async ({
    page,
  }) => {
    await signInLocalDev(page, "/calibration");

    const workbench = page.getByTestId("blind-review-workbench");
    await expect(workbench).toBeVisible();

    // Anti-anchoring safeguard: AI Judge verdict MUST stay locked before all items are reviewed
    await expect(page.getByTestId("ai-verdict-unlocked")).toHaveCount(0);

    // Complete all blind grounding items in the queue
    const saveBtn = page.getByTestId("save-blind-annotation-btn");
    for (let step = 0; step < 8; step += 1) {
      if (await page.getByTestId("ai-verdict-unlocked").isVisible().catch(() => false)) {
        break;
      }
      await page.getByTestId("grounding-opt-2").click();
      await expect(saveBtn).toBeEnabled();
      await saveBtn.click();
      await page.waitForTimeout(250);
    }

    await expect(page.getByTestId("ai-verdict-unlocked")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByTestId("ai-verdict-reveal-card")).toBeVisible();

    // Verify Measurement Science & Pareto Dashboard renders cleanly
    await page.getByRole("button", { name: /3\. Measurement Science/i }).click();
    await expect(page.getByText(/Weighted/i).first()).toBeVisible();
  });

  test("19 — Wave 26/27: Banking PR Governance Console (SoD Four-Eyes, GitOps Shield Manifest, Wave ACA & Blind Audit Bridge)", async ({
    page,
  }) => {
    await signInLocalDev(page, "/pr-governance");

    await expect(page.getByTestId("page-heading")).toBeVisible();
    await expect(page.getByText(/TIER 3/i).first()).toBeVisible();

    // 1. Switch to Gates 0-1 Funnel & Runtime Shields and export Tetragon GitOps manifest
    await page.getByRole("button", { name: /Gates 0–1/i }).click();
    await expect(page.getByText(/Parallel Runtime Containment Shields/i)).toBeVisible();
    await page.getByTestId("export-shield-manifest-btn").first().click();
    const preview = page.getByTestId("shield-manifest-preview");
    await expect(preview).toBeVisible();
    await expect(preview).toContainText(/kind:\s*TracingPolicy/i);
    await expect(preview).toContainText(/sha256:/i);

    // 2. Switch to Gate 6 Trust Ladder & Canary Waves -> run Healthy ACA & sync blind audit to /calibration
    await page.getByRole("button", { name: /Gate 6/i }).click();
    await expect(page.getByText(/Incremental Trust Maturity Ladder/i)).toBeVisible();
    await page.getByRole("button", { name: "Run Healthy ACA" }).first().click();
    await expect(page.getByText(/PROMOTE/i).first()).toBeVisible();

    await page
      .getByRole("button", { name: /Send Weekly Blind Sample to \/calibration/i })
      .click();
    await expect(page.getByText(/Created blind silent-failure audit session/i)).toBeVisible();

    // 3. Switch to Executive 6 Outcome KPIs tab
    await page.getByRole("button", { name: /Executive 6 Outcome KPIs/i }).click();
    await expect(page.getByText(/Tricorder/i).first()).toBeVisible();
  });
});
