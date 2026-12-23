"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Flame,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Terminal,
  Trash2,
  XCircle,
} from "lucide-react";
import { useLocale } from "@/components/LocaleProvider";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  FederatedExecResult,
  HarnessDescriptor,
  LiveDispatchReceipt,
  RuleApplyResult,
  RuleProposalRecord,
  ShadowParityReportResponse,
  SREIncidentRunRecord,
} from "@/lib/api/types";

export function FabricWave19Panels() {
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();
  const { t } = useLocale();

  const [proposals, setProposals] = useState<RuleProposalRecord[]>([]);
  const [sreRuns, setSreRuns] = useState<SREIncidentRunRecord[]>([]);
  const [harnesses, setHarnesses] = useState<HarnessDescriptor[]>([]);
  const [busy, setBusy] = useState(false);

  const [selectedHarness, setSelectedHarness] = useState("claude-code");
  const [execTask, setExecTask] = useState(
    "Add structured audit logging and verify multi-tenant RLS isolation on fabric routes"
  );
  const [execEnv, setExecEnv] = useState<"local_worktree" | "cloud_microvm">("local_worktree");
  const [execResult, setExecResult] = useState<FederatedExecResult | null>(null);
  const [ruleDiffPreview, setRuleDiffPreview] = useState<RuleApplyResult | null>(null);
  const [sreReceipts, setSreReceipts] = useState<Record<string, LiveDispatchReceipt>>({});
  const [liveShadowResult, setLiveShadowResult] = useState<ShadowParityReportResponse | null>(null);

  const loadEvolutionState = useCallback(async () => {
    try {
      const [ret, sre, har] = await Promise.all([
        pvsApi.listRetrospectives(),
        pvsApi.listSreRuns(),
        pvsApi.listFederatedHarnesses(),
      ]);
      setProposals(ret.proposals);
      setSreRuns(sre.runs);
      setHarnesses(har.harnesses);
    } catch {
      // unauthenticated or offline
    }
  }, []);

  useEffect(() => {
    void loadEvolutionState();
  }, [loadEvolutionState, sessionVersion]);

  async function handleRunRetrospective() {
    setBusy(true);
    try {
      const res = await pvsApi.runRetrospectiveCycle({
        guard_violations: [{ rule_id: "assertion.semantic-weakened" }],
        review_feedback: [
          { rule_id: "legacy.verbose-imports", vote: "down" },
          { rule_id: "legacy.verbose-imports", vote: "down" },
          { rule_id: "legacy.verbose-imports", vote: "down" },
        ],
      });
      pushToast(
        "success",
        "Outermost Loop compilado",
        `${res.compiled_count} proposta(s) validada(s) com Baseline vs. With-Skill.`
      );
      await loadEvolutionState();
    } catch (err) {
      pushToast("error", "Falha no Retrospective Engine", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDecideProposal(proposalId: string, decision: "approve" | "reject") {
    setBusy(true);
    try {
      const res = await pvsApi.decideRetrospectiveProposal(proposalId, decision, true, {
        applyToWorkspace: decision === "approve",
        applyDryRun: true,
      });
      if (res.workspace_apply) {
        setRuleDiffPreview(res.workspace_apply);
      }
      pushToast(
        "success",
        `Proposta ${res.proposal.status.toUpperCase()}`,
        res.promoted_tile_id
          ? `Promovida para Skills Registry (${res.promoted_tile_id}).`
          : `Decisão gravada com auditoria HMAC.`
      );
      await loadEvolutionState();
    } catch (err) {
      pushToast("error", "Falha na decisão", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDispatchSreLive(runId: string) {
    setBusy(true);
    try {
      const res = await pvsApi.dispatchSreLiveAction(runId, { connector: "auto" });
      setSreReceipts((prev) => ({ ...prev, [runId]: res.receipt }));
      pushToast(
        res.receipt.status === "blocked" ? "warning" : "success",
        `Live Connector (${res.receipt.connector}): ${res.receipt.status}`,
        res.receipt.external_ref || res.receipt.receipt_id
      );
    } catch (err) {
      pushToast("error", "Falha no Live SRE Dispatch", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLiveShadowProbe() {
    setBusy(true);
    try {
      const report = await pvsApi.runLiveShadowReplay({
        service_name: "control-plane-api",
        endpoint: "/api/v1/fabric/shadow/probe",
        method: "GET",
        side_effects_isolated: true,
        primary_payload: {
          status: "ok",
          customer_email: "alice@example.com",
          session_cookie: "demo-cookie-redacted",
          emoji: "\u2705",
        },
        candidate_payload: {
          status: "ok",
          customer_email: "alice@example.com",
          session_cookie: "demo-cookie-redacted",
          emoji: "\u2705",
        },
      });
      setLiveShadowResult(report);
      pushToast(
        "success",
        `Live Shadow Probe (${report.parity_pct}%)`,
        `Decisão: ${report.cutover_decision} · PII scrubbed.`
      );
    } catch (err) {
      pushToast("error", "Falha no Live Shadow Probe", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTriggerCve() {
    setBusy(true);
    try {
      const res = await pvsApi.triggerCveRemediation({
        cve_id: "CVE-2026-59210",
        package_name: "fastapi",
        installed_version: "0.115.0",
        fixed_version: "0.115.8",
        severity: "critical",
        service_name: "control-plane-api",
        create_board_item: false,
      });
      pushToast(
        "success",
        `CVE Draft PR pronto (${res.run.recommended_action})`,
        `Verification Guard: ${res.run.verification_guard_passed ? "PASS" : "HOLD"} · HITL pendente.`
      );
      await loadEvolutionState();
    } catch (err) {
      pushToast("error", "Falha no CVE SRE Agent", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTriggerSlo() {
    setBusy(true);
    try {
      const res = await pvsApi.triggerSloIncident({
        incident_id: "INC-2026-904",
        service_name: "checkout-api",
        alert_name: "CheckoutP99LatencyBurn",
        error_rate_pct: 4.5,
        p99_latency_ms: 1850,
        burn_rate: 7.4,
        recent_commit_sha: "73c1237",
      });
      pushToast(
        "info",
        `SLO Incident RCA (${res.run.recommended_action})`,
        `Flagger Canary Rollback preparado aguardando HITL.`
      );
      await loadEvolutionState();
    } catch (err) {
      pushToast("error", "Falha no SLO SRE Agent", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleResolveSreHitl(runId: string, decision: "approve" | "reject") {
    setBusy(true);
    try {
      const res = await pvsApi.resolveSreHitl(runId, decision);
      pushToast("success", `SRE HITL: ${res.run.hitl_status.toUpperCase()}`, res.run.title);
      await loadEvolutionState();
    } catch (err) {
      pushToast("error", "Falha no HITL SRE", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleExecuteHarness(e: React.FormEvent) {
    e.preventDefault();
    if (!execTask.trim()) return;
    setBusy(true);
    try {
      const res = await pvsApi.executeFederatedHarness({
        harness_id: selectedHarness,
        task: execTask.trim(),
        target_paths: ["src/product_value_system/api/routes/evolution.py"],
        budget_usd: 1.0,
        environment: execEnv,
        dry_run: true,
      });
      setExecResult(res);
      pushToast(
        res.exit_code === 0 ? "success" : "warning",
        `BYO Harness [${res.harness_id}]: ${res.status}`,
        `Handoff ${res.handoff_bundle.source_env} → ${res.handoff_bundle.target_env}`
      );
    } catch (err) {
      pushToast("error", "Falha no BYO Harness", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* W19-01: Outermost Memory Loop — Retrospective & AGENTS.md Rule Compiler */}
      <section
        className="pvs-card p-5 space-y-4 border-purple-500/35"
        data-testid="retrospective-compiler-panel"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-purple-400" aria-hidden="true" />
              {t("fabric.retro.title")}
            </h2>
            <p className="text-xs text-slate-400">
              Compila comentários de inline-diff, violações bloqueadas pelos Guards AST e clusters
              do Shadow Parity em regras versionadas (<code>AGENTS.md</code>,{" "}
              <code>.pvs/review-rules.yaml</code>, Context Tiles) + poda regras ruidosas.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="run-retrospective-btn"
              disabled={busy}
              onClick={() => void handleRunRetrospective()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-purple-600 px-3 py-2 text-xs font-semibold text-white hover:bg-purple-500 disabled:opacity-50"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              {t("fabric.retro.run")}
            </button>
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-3 text-xs">
          {[...proposals]
            .sort((a, b) => (a.status === "pending" ? 0 : 1) - (b.status === "pending" ? 0 : 1))
            .slice(0, 12)
            .map((prop) => (
            <div
              key={prop.proposal_id}
              data-testid={`proposal-card-${prop.proposal_id}`}
              className="rounded-lg border border-slate-800 bg-slate-900/70 p-3.5 space-y-2 flex flex-col justify-between"
            >
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-1 font-mono text-[10px]">
                  <span className="rounded bg-purple-500/20 px-1.5 py-0.5 text-purple-200">
                    {prop.kind}
                  </span>
                  <span
                    className={`uppercase font-semibold ${
                      prop.status === "approved"
                        ? "text-emerald-300"
                        : prop.status === "rejected"
                        ? "text-rose-300"
                        : "text-amber-300"
                    }`}
                  >
                    {prop.status}
                  </span>
                </div>
                <div className="font-semibold text-white leading-snug">{prop.title}</div>
                <div className="font-mono text-[10px] text-sky-300 truncate">
                  target: {prop.target_file} · delta: {prop.empirical_delta_pct >= 0 ? "+" : ""}
                  {prop.empirical_delta_pct}% ({prop.empirical_verdict})
                </div>
                <p className="text-[11px] text-slate-400 line-clamp-2">{prop.rationale}</p>
              </div>
              {prop.status === "pending" && (
                <div className="flex items-center gap-2 pt-2 border-t border-slate-800">
                  <button
                    type="button"
                    data-testid={`approve-proposal-${prop.proposal_id}`}
                    disabled={busy}
                    onClick={() => void handleDecideProposal(prop.proposal_id, "approve")}
                    className="inline-flex items-center gap-1 rounded bg-emerald-600/80 px-2 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                  >
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    Aprovar
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleDecideProposal(prop.proposal_id, "reject")}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                  >
                    {prop.kind === "prune_rule" ? (
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                    ) : (
                      <XCircle className="h-3 w-3" aria-hidden="true" />
                    )}
                    Rejeitar
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>

        {ruleDiffPreview && (
          <div
            data-testid="live-rule-diff-preview"
            className="rounded-lg border border-purple-500/40 bg-purple-950/20 p-3 text-[11px] font-mono space-y-1"
          >
            <div className="text-purple-200 font-semibold">
              LiveRuleWriter Preview · target: {ruleDiffPreview.target_path} · dry_run:{" "}
              {String(ruleDiffPreview.dry_run)} · changed: {String(ruleDiffPreview.changed)}
            </div>
            <pre className="max-h-32 overflow-auto whitespace-pre-wrap text-slate-300">
              {ruleDiffPreview.unified_diff || "(no diff — rule already present)"}
            </pre>
          </div>
        )}
      </section>

      {/* W19-02: Autonomous CVE Remediation & Incident/Reliability SRE Agent */}
      <section
        className="pvs-card p-5 space-y-4 border-rose-500/35"
        data-testid="autonomous-sre-panel"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Flame className="h-4 w-4 text-rose-400" aria-hidden="true" />
              {t("fabric.sre.title")}
            </h2>
            <p className="text-xs text-slate-400">
              Cruza alertas SBOM/CVE e SLO Burn-Rate no Context Graph, gera RCA + patch verificado
              por AST Guard e prepara Draft PR ou Flagger Canary Rollback sob aprovação HITL.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="trigger-cve-sre-btn"
              disabled={busy}
              onClick={() => void handleTriggerCve()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
            >
              <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
              {t("fabric.sre.cve_btn")}
            </button>
            <button
              type="button"
              data-testid="trigger-slo-sre-btn"
              disabled={busy}
              onClick={() => void handleTriggerSlo()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-500/25"
            >
              <Flame className="h-3.5 w-3.5" aria-hidden="true" />
              {t("fabric.sre.slo_btn")}
            </button>
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-2 text-xs">
          {[...sreRuns]
            .sort(
              (a, b) =>
                (a.hitl_status === "pending_approval" ? 0 : 1) -
                (b.hitl_status === "pending_approval" ? 0 : 1)
            )
            .slice(0, 8)
            .map((run) => {
            const receipt = sreReceipts[run.run_id];
            return (
              <div
                key={run.run_id}
                data-testid={`sre-run-card-${run.run_id}`}
                className="rounded-lg border border-slate-800 bg-slate-900/70 p-3.5 space-y-2"
              >
                <div className="flex items-center justify-between gap-2 font-mono text-[10px]">
                  <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-rose-200 uppercase">
                    {run.severity} · {run.recommended_action}
                  </span>
                  <span
                    className={
                      run.hitl_status === "approved" ? "text-emerald-300" : "text-amber-300"
                    }
                  >
                    HITL: {run.hitl_status}
                  </span>
                </div>
                <div className="font-semibold text-white">{run.title}</div>
                <p className="text-[11px] text-slate-300">{run.rca_summary}</p>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800 text-[11px]">
                  <span className="font-mono text-sky-300">
                    blast={run.blast_radius_score} · guard=
                    {run.verification_guard_passed ? "PASS" : "BLOCKED"}
                  </span>
                  {run.hitl_status === "pending_approval" && (
                    <button
                      type="button"
                      data-testid={`approve-sre-${run.run_id}`}
                      disabled={busy}
                      onClick={() => void handleResolveSreHitl(run.run_id, "approve")}
                      className="rounded bg-emerald-600 px-2.5 py-1 font-semibold text-white hover:bg-emerald-500"
                    >
                      Aprovar HITL
                    </button>
                  )}
                  {run.hitl_status === "approved" && (
                    <button
                      type="button"
                      data-testid={`dispatch-sre-${run.run_id}`}
                      disabled={busy}
                      onClick={() => void handleDispatchSreLive(run.run_id)}
                      className="rounded bg-sky-600 px-2.5 py-1 font-semibold text-white hover:bg-sky-500"
                    >
                      Dispatch Live Connector
                    </button>
                  )}
                </div>
                {receipt && (
                  <div
                    data-testid={`sre-receipt-${run.run_id}`}
                    className="rounded border border-sky-500/35 bg-sky-950/25 px-2.5 py-1.5 font-mono text-[10px] text-sky-200"
                  >
                    connector: {receipt.connector} · status: {receipt.status} · ref:{" "}
                    {receipt.external_ref || receipt.receipt_id}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* W19-03: Multi-Harness BYO Agent Federation (pvs exec & Local <-> Cloud Handoff) */}
      <section
        className="pvs-card p-5 space-y-4 border-sky-500/35"
        data-testid="byo-harness-panel"
      >
        <div>
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Terminal className="h-4 w-4 text-sky-400" aria-hidden="true" />
            {t("fabric.harness.title")}
          </h2>
          <p className="text-xs text-slate-400">
            Rode <strong>PVS Native</strong>, <strong>Claude Code</strong>,{" "}
            <strong>Codex</strong>, <strong>Cursor CLI</strong> ou{" "}
            <strong>Antigravity</strong> sob o mesmo Control Plane (Cedar + FinOps + Context X-Ray
            + AST Guards) com handoff contínuo Local Git Worktree ↔ Cloud MicroVM.
          </p>
        </div>

        <div className="grid gap-2 sm:grid-cols-5 text-[11px]">
          {harnesses.map((h) => (
            <button
              key={h.harness_id}
              type="button"
              onClick={() => setSelectedHarness(h.harness_id)}
              className={`text-left rounded-lg border p-2.5 space-y-1 transition-colors ${
                selectedHarness === h.harness_id
                  ? "border-sky-400 bg-sky-950/30"
                  : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
              }`}
            >
              <div className="font-mono font-bold text-white flex items-center gap-1">
                <Cpu className="h-3 w-3 text-sky-400" aria-hidden="true" />
                {h.harness_id}
              </div>
              <div className="text-[10px] text-slate-400 truncate">{h.vendor}</div>
              <div className="font-mono text-[10px] text-emerald-300">
                ~${h.avg_cost_per_task_usd.toFixed(2)}/task
              </div>
            </button>
          ))}
        </div>

        <form onSubmit={handleExecuteHarness} className="grid gap-2.5 md:grid-cols-12 text-xs">
          <input
            aria-label="BYO Harness task"
            className="pvs-input md:col-span-7 px-3 py-2"
            value={execTask}
            onChange={(e) => setExecTask(e.target.value)}
            placeholder="Objetivo para executar via pvs exec governado..."
          />
          <select
            aria-label="Execution environment"
            className="pvs-input md:col-span-2 px-2.5 py-2 font-mono"
            value={execEnv}
            onChange={(e) =>
              setExecEnv(e.target.value as "local_worktree" | "cloud_microvm")
            }
          >
            <option value="local_worktree">local_worktree</option>
            <option value="cloud_microvm">cloud_microvm</option>
          </select>
          <button
            type="submit"
            data-testid="run-byo-harness-btn"
            disabled={busy}
            className="md:col-span-3 rounded-lg bg-sky-600 px-3 py-2 font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {t("fabric.harness.run")}
          </button>
        </form>

        {execResult && (
          <div
            data-testid="byo-harness-result"
            className="rounded-lg border border-sky-500/40 bg-sky-950/25 p-3.5 text-xs space-y-1.5 font-mono"
          >
            <div className="text-sky-200 font-semibold">
              harness: {execResult.harness_id} · status: {execResult.status} · cedar_allowed:{" "}
              {String(execResult.cedar_allowed)} · cost: ${execResult.estimated_cost_usd.toFixed(4)}
              /${execResult.budget_usd.toFixed(2)}
            </div>
            <div className="text-emerald-300">
              handoff: {execResult.handoff_bundle.handoff_id} (
              {execResult.handoff_bundle.source_env} → {execResult.handoff_bundle.target_env}) ·
              branch: {execResult.handoff_bundle.worktree_branch}
            </div>
            <div className="text-slate-400">
              context_manifest_sha256: {execResult.context_manifest_sha256} · tokens:{" "}
              {execResult.context_tokens}
            </div>
          </div>
        )}

        <div className="pt-3 border-t border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <div className="text-[11px] text-slate-400">
            <strong>Wave 20 Live Split-Replay Middleware</strong>: dispara probe ASGI/HTTP
            somente-leitura com redação automática de PII/tokens antes da comparação de paridade.
          </div>
          <button
            type="button"
            data-testid="live-shadow-replay-btn"
            disabled={busy}
            onClick={() => void handleLiveShadowProbe()}
            className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
          >
            Executar Live Shadow Probe (Zero-PII)
          </button>
        </div>

        {liveShadowResult && (
          <div
            data-testid="live-shadow-replay-result"
            className="rounded-lg border border-emerald-500/40 bg-emerald-950/20 p-3 font-mono text-[11px] text-emerald-200"
          >
            run: {liveShadowResult.run_id} · parity: {liveShadowResult.parity_pct}% · decision:{" "}
            {liveShadowResult.cutover_decision} · privacy_safe:{" "}
            {String(liveShadowResult.privacy_safe)}
          </div>
        )}
      </section>
    </div>
  );
}
