"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  ExternalLink,
  FileCode2,
  FileText,
  FlaskConical,
  Info,
  Kanban,
  Layers,
  MessageSquareMore,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  FourAgentSpecReview,
  ProductADRRecord,
  ProductSpecRecord,
  SpecDrivenEvalResponse,
  SpecGitSyncResponse,
  SpecInterviewResponse,
} from "@/lib/api/types";

const DEFAULT_UX_STATES = ["loading", "empty", "error", "accessibility", "mobile"];

function isPopulatedReview(
  review: ProductSpecRecord["four_agent_review"]
): review is FourAgentSpecReview {
  return (
    Boolean(review) &&
    typeof review === "object" &&
    "perspectives" in review &&
    Array.isArray(review.perspectives) &&
    review.perspectives.length > 0
  );
}

function verdictStyle(verdict: string): string {
  if (verdict === "approve") {
    return "border-emerald-500/40 bg-emerald-500/10 text-emerald-200";
  }
  if (verdict === "approve_with_conditions") {
    return "border-amber-500/40 bg-amber-500/10 text-amber-200";
  }
  return "border-rose-500/40 bg-rose-500/10 text-rose-200";
}

function scoreColor(score: number): string {
  if (score >= 70) return "text-emerald-300";
  if (score >= 45) return "text-amber-300";
  return "text-rose-300";
}

function scoreBarColor(score: number): string {
  if (score >= 70) return "bg-emerald-500";
  if (score >= 45) return "bg-amber-500";
  return "bg-rose-500";
}

export default function SpecStudioPage() {
  const { t } = useLocale();
  const { activeInitiativeId, initiatives, openCopilot, sessionVersion } =
    usePortalSession();
  const { pushToast } = useToast();

  const [specs, setSpecs] = useState<ProductSpecRecord[]>([]);
  const [adrs, setAdrs] = useState<ProductADRRecord[]>([]);
  const [selectedSpecId, setSelectedSpecId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [decomposing, setDecomposing] = useState(false);
  const [lastDecomposedCount, setLastDecomposedCount] = useState<number | null>(
    null
  );

  // Create new spec quick form
  const [showNewSpecForm, setShowNewSpecForm] = useState(false);
  const [newSpecTitle, setNewSpecTitle] = useState("");
  const [newSpecProblem, setNewSpecProblem] = useState("");

  // Active spec editor state
  const [editTitle, setEditTitle] = useState("");
  const [editStatus, setEditStatus] = useState<"draft" | "in_review" | "approved">(
    "draft"
  );
  const [editProblem, setEditProblem] = useState("");
  const [editCriteria, setEditCriteria] = useState<string[]>([]);
  const [newCriterion, setNewCriterion] = useState("");
  const [editUxUrl, setEditUxUrl] = useState("");
  const [editUxStates, setEditUxStates] = useState<string[]>([]);
  const [customUxState, setCustomUxState] = useState("");

  // Manual ADR creation form
  const [showAdrForm, setShowAdrForm] = useState(false);
  const [adrTitle, setAdrTitle] = useState("");
  const [adrContext, setAdrContext] = useState("");
  const [adrDecision, setAdrDecision] = useState("");

  // Wave 17: Clarifying Interview Gate, spec-driven-eval & Spec-Anchored Git Sync
  const [interviewRes, setInterviewRes] = useState<SpecInterviewResponse | null>(null);
  const [interviewAnswers, setInterviewAnswers] = useState<Record<string, string>>({});
  const [interviewLoading, setInterviewLoading] = useState(false);

  const [evalFiles, setEvalFiles] = useState(
    "src/product_value_system/api/routes/specs_and_board.py, tests/unit/test_wave18_registry_and_spec_sync.py"
  );
  const [evalSummary, setEvalSummary] = useState("");
  const [specEvalRes, setSpecEvalRes] = useState<SpecDrivenEvalResponse | null>(null);
  const [evalLoading, setEvalLoading] = useState(false);

  const [gitSyncRes, setGitSyncRes] = useState<SpecGitSyncResponse | null>(null);
  const [syncingGit, setSyncingGit] = useState(false);

  const activeInitiative =
    initiatives.find((i) => i.initiative_id === activeInitiativeId) ?? null;

  const syncEditorFromSpec = useCallback((spec: ProductSpecRecord | null) => {
    if (!spec) return;
    setEditTitle(spec.title);
    setEditStatus(spec.status);
    setEditProblem(spec.problem_statement);
    setEditCriteria(spec.acceptance_criteria);
    setEditUxUrl(spec.ux_prototype_url);
    setEditUxStates(spec.ux_states);
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [specsRes, adrsRes] = await Promise.all([
        pvsApi.listSpecs(activeInitiativeId ?? undefined),
        pvsApi.listAdrs({ initiativeId: activeInitiativeId ?? undefined }),
      ]);
      setSpecs(specsRes.specs);
      setAdrs(adrsRes.adrs);
      setSelectedSpecId((prev) => {
        const stillExists = specsRes.specs.find((s) => s.spec_id === prev);
        const target = stillExists ?? specsRes.specs[0] ?? null;
        if (target) syncEditorFromSpec(target);
        return target ? target.spec_id : null;
      });
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, [activeInitiativeId, syncEditorFromSpec]);

  useEffect(() => {
    void loadData();
  }, [loadData, sessionVersion]);

  const selectedSpec =
    specs.find((s) => s.spec_id === selectedSpecId) ?? null;

  function handleSelectSpec(spec: ProductSpecRecord) {
    setSelectedSpecId(spec.spec_id);
    syncEditorFromSpec(spec);
    setLastDecomposedCount(null);
    setInterviewRes(null);
    setSpecEvalRes(null);
    setGitSyncRes(null);
  }

  async function handleStartInterview() {
    if (!selectedSpec) return;
    setInterviewLoading(true);
    try {
      const res = await pvsApi.runSpecInterview(selectedSpec.spec_id);
      setInterviewRes(res);
      const seeded: Record<string, string> = {};
      for (const q of res.questions) {
        seeded[q.question_id] = q.suggested_answer;
      }
      setInterviewAnswers(seeded);
    } catch (err) {
      pushToast(
        "error",
        "Falha na Entrevista Clarificadora",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setInterviewLoading(false);
    }
  }

  async function handleApplyInterview() {
    if (!selectedSpec) return;
    setInterviewLoading(true);
    try {
      const res = await pvsApi.runSpecInterview(selectedSpec.spec_id, interviewAnswers);
      setInterviewRes(res);
      setSpecs((prev) =>
        prev.map((s) => (s.spec_id === res.spec.spec_id ? res.spec : s))
      );
      syncEditorFromSpec(res.spec);
      pushToast(
        "success",
        `Entrevista aplicada (${res.applied_changes.length} melhorias)`,
        `Nova completude: ${res.spec.completeness_score}/100.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao aplicar respostas",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setInterviewLoading(false);
    }
  }

  async function handleRunSpecEval(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedSpec) return;
    setEvalLoading(true);
    try {
      const res = await pvsApi.runSpecDrivenEval(selectedSpec.spec_id, {
        changed_files: evalFiles
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        implementation_summary:
          evalSummary.trim() ||
          `Implemented ${selectedSpec.title}: ${selectedSpec.acceptance_criteria.join(" ")}`,
      });
      setSpecEvalRes(res);
      pushToast(
        res.recommendation === "ship" ? "success" : "info",
        `spec-driven-eval: ${res.spec_compliance_score}/100 (${res.recommendation})`,
        `${res.passed_count} PASS · ${res.partial_count} PARTIAL · ${res.failed_count} FAIL.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha no spec-driven-eval",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setEvalLoading(false);
    }
  }

  async function handleSyncSpecGit() {
    if (!selectedSpec) return;
    setSyncingGit(true);
    try {
      const res = await pvsApi.syncSpecGit(selectedSpec.spec_id, {
        direction: "export_to_git",
        dry_run: true,
      });
      setGitSyncRes(res);
    } catch (err) {
      pushToast(
        "error",
        "Falha no Spec-Anchored Git Sync",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setSyncingGit(false);
    }
  }

  async function handleCreateSpec(e: React.FormEvent) {
    e.preventDefault();
    if (!newSpecTitle.trim()) return;
    setSaving(true);
    try {
      const created = await pvsApi.createSpec({
        title: newSpecTitle.trim(),
        initiative_id: activeInitiativeId,
        problem_statement: newSpecProblem.trim(),
        acceptance_criteria: [
          "Usuário completa fluxo principal em menos de 60 segundos com confirmação auditável",
        ],
        ux_states: ["loading", "empty", "error"],
      });
      setSpecs((prev) => [created, ...prev]);
      handleSelectSpec(created);
      setNewSpecTitle("");
      setNewSpecProblem("");
      setShowNewSpecForm(false);
      pushToast(
        "success",
        "Executable Spec criada",
        `Completude inicial: ${created.completeness_score}/100.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar Spec",
        err instanceof Error ? err.message : "Erro ao criar especificação."
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveSpec(e?: React.FormEvent) {
    e?.preventDefault();
    if (!selectedSpec) return;
    setSaving(true);
    try {
      const updated = await pvsApi.updateSpec(selectedSpec.spec_id, {
        title: editTitle.trim(),
        status: editStatus,
        problem_statement: editProblem.trim(),
        acceptance_criteria: editCriteria.filter((c) => c.trim().length > 0),
        ux_prototype_url: editUxUrl.trim(),
        ux_states: editUxStates,
      });
      setSpecs((prev) =>
        prev.map((s) => (s.spec_id === updated.spec_id ? updated : s))
      );
      syncEditorFromSpec(updated);
      pushToast(
        "success",
        "Spec atualizada",
        `Score de completude recalculado: ${updated.completeness_score}/100.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao salvar Spec",
        err instanceof Error ? err.message : "Não foi possível salvar."
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleFourAgentReview() {
    if (!selectedSpec) return;
    setReviewing(true);
    try {
      const res = await pvsApi.reviewSpec(selectedSpec.spec_id, true);
      setSpecs((prev) =>
        prev.map((s) => (s.spec_id === res.spec.spec_id ? res.spec : s))
      );
      syncEditorFromSpec(res.spec);
      if (res.adr) {
        setAdrs((prev) => [res.adr!, ...prev]);
      }
      pushToast(
        "success",
        "Revisão dos 4 Agentes concluída",
        `Veredito: ${res.review.overall_recommendation}${
          res.adr ? ` · ADR ${res.adr.adr_id} proposto` : ""
        }.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha na Revisão dos 4 Agentes",
        err instanceof Error ? err.message : "Erro ao revisar spec."
      );
    } finally {
      setReviewing(false);
    }
  }

  async function handleDecomposeToBoard() {
    if (!selectedSpec) return;
    setDecomposing(true);
    try {
      const res = await pvsApi.decomposeSpec(selectedSpec.spec_id);
      setLastDecomposedCount(res.created_count);
      pushToast(
        "success",
        "Spec decomposta no Delivery Board",
        `${res.created_count} card(s) criados na coluna Spec Ready.`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao decompor Spec",
        err instanceof Error ? err.message : "Não foi possível gerar cards."
      );
    } finally {
      setDecomposing(false);
    }
  }

  async function handleCreateAdr(e: React.FormEvent) {
    e.preventDefault();
    if (!adrTitle.trim()) return;
    try {
      const created = await pvsApi.createAdr({
        title: adrTitle.trim(),
        initiative_id: activeInitiativeId,
        spec_id: selectedSpec?.spec_id ?? null,
        context: adrContext.trim(),
        decision: adrDecision.trim(),
        consequences: ["Documentado no Spec Studio com rastreabilidade completa"],
      });
      setAdrs((prev) => [created, ...prev]);
      setAdrTitle("");
      setAdrContext("");
      setAdrDecision("");
      setShowAdrForm(false);
      pushToast("success", "ADR criado", `${created.title} (${created.status}).`);
    } catch (err) {
      pushToast(
        "error",
        "Falha ao criar ADR",
        err instanceof Error ? err.message : "Erro ao registrar ADR."
      );
    }
  }

  async function handleAdrStatusChange(
    adrId: string,
    status: ProductADRRecord["status"]
  ) {
    try {
      const updated = await pvsApi.updateAdr(adrId, { status });
      setAdrs((prev) =>
        prev.map((a) => (a.adr_id === updated.adr_id ? updated : a))
      );
      pushToast("success", "ADR atualizado", `Status alterado para ${status}.`);
    } catch (err) {
      pushToast(
        "error",
        "Erro ao atualizar ADR",
        err instanceof Error ? err.message : "Falha ao atualizar status."
      );
    }
  }

  function addCriterion() {
    const clean = newCriterion.trim();
    if (!clean) return;
    setEditCriteria((prev) => [...prev, clean]);
    setNewCriterion("");
  }

  function toggleUxState(st: string) {
    setEditUxStates((prev) =>
      prev.includes(st) ? prev.filter((x) => x !== st) : [...prev, st]
    );
  }

  function addCustomUxState() {
    const clean = customUxState.trim().toLowerCase();
    if (!clean || editUxStates.includes(clean)) return;
    setEditUxStates((prev) => [...prev, clean]);
    setCustomUxState("");
  }

  const visibleAdrs = selectedSpec
    ? adrs.filter(
        (a) => !a.spec_id || a.spec_id === selectedSpec.spec_id
      )
    : adrs;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <FileText className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.specs.title")}</h1>
          <p className="text-sm text-slate-400">
            Co-autoria de especificações executáveis (PM + Designer + Engenheiros) com
            score 0–100, Revisão Independente de 4 Agentes e decomposição 1-click no Board.
            {activeInitiative ? ` · Iniciativa: ${activeInitiative.title}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() =>
              openCopilot(
                `Ajude a refinar critérios de aceitação e estados de UX para a Spec ${
                  selectedSpec?.title ?? activeInitiative?.title ?? ""
                }`
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Co-editar com AI Co-Pilot
          </button>
          <button
            type="button"
            onClick={() => setShowNewSpecForm((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nova Spec Executável
          </button>
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Atualizar
          </button>
        </div>
      </header>

      {/* New Spec Quick Form */}
      {showNewSpecForm && (
        <form
          onSubmit={handleCreateSpec}
          className="pvs-card p-5 space-y-4 border-indigo-500/40"
        >
          <div className="text-sm font-semibold text-white">
            Criar Nova Spec Executável
          </div>
          <div className="grid gap-3 md:grid-cols-2 text-xs">
            <label className="block space-y-1">
              <span className="text-slate-300">Título da Especificação</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="Ex.: Cobrança Recorrente via Pix com Retry Automático"
                value={newSpecTitle}
                onChange={(e) => setNewSpecTitle(e.target.value)}
                required
                minLength={3}
              />
            </label>
            <label className="block space-y-1">
              <span className="text-slate-300">Resumo do Problema & Valor</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="Qual dor do cliente e outcome mensurável esta spec resolve?"
                value={newSpecProblem}
                onChange={(e) => setNewSpecProblem(e.target.value)}
              />
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowNewSpecForm(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {saving ? "Criando..." : "Criar Spec"}
            </button>
          </div>
        </form>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left Sidebar: Spec List */}
        <aside className="lg:col-span-4 space-y-3">
          <div className="pvs-card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Specs ({specs.length})
              </h2>
              <Link
                href="/board"
                className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-300 hover:text-indigo-200"
              >
                Ver Board
                <ArrowRight className="h-3 w-3" aria-hidden="true" />
              </Link>
            </div>

            {specs.length === 0 && !loading ? (
              <div className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-400 space-y-2">
                <p>Nenhuma Spec Executável cadastrada para esta iniciativa.</p>
                <button
                  type="button"
                  onClick={() => setShowNewSpecForm(true)}
                  className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  Criar Primeira Spec
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                {specs.map((sp) => {
                  const active = sp.spec_id === selectedSpecId;
                  return (
                    <button
                      key={sp.spec_id}
                      type="button"
                      onClick={() => handleSelectSpec(sp)}
                      className={`w-full text-left rounded-lg border p-3 transition-colors space-y-1.5 ${
                        active
                          ? "border-indigo-500/50 bg-indigo-500/15"
                          : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-xs font-semibold text-white line-clamp-2">
                          {sp.title}
                        </span>
                        <span
                          className={`shrink-0 font-mono text-xs font-bold ${scoreColor(
                            sp.completeness_score
                          )}`}
                        >
                          {sp.completeness_score}/100
                        </span>
                      </div>
                      <div className="flex items-center justify-between text-[10px] text-slate-400">
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 uppercase tracking-wide text-slate-300">
                          {sp.status}
                        </span>
                        <span>
                          {sp.acceptance_criteria.length} critério(s) ·{" "}
                          {sp.ux_states.length} UX states
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Linked ADRs Card */}
          <div className="pvs-card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                <Layers className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
                Architecture Decisions ({visibleAdrs.length})
              </h2>
              <button
                type="button"
                onClick={() => setShowAdrForm((v) => !v)}
                className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-200 hover:bg-slate-800"
              >
                <Plus className="h-3 w-3" aria-hidden="true" />
                ADR
              </button>
            </div>

            {showAdrForm && (
              <form
                onSubmit={handleCreateAdr}
                className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-2 text-xs"
              >
                <input
                  className="pvs-input w-full px-2.5 py-1.5"
                  placeholder="Título do ADR (ex.: Idempotency Keys em Pagamentos)"
                  value={adrTitle}
                  onChange={(e) => setAdrTitle(e.target.value)}
                  required
                />
                <textarea
                  className="pvs-input w-full px-2.5 py-1.5"
                  rows={2}
                  placeholder="Contexto arquitetural"
                  value={adrContext}
                  onChange={(e) => setAdrContext(e.target.value)}
                />
                <textarea
                  className="pvs-input w-full px-2.5 py-1.5"
                  rows={2}
                  placeholder="Decisão tomada"
                  value={adrDecision}
                  onChange={(e) => setAdrDecision(e.target.value)}
                />
                <div className="flex justify-end gap-1.5">
                  <button
                    type="button"
                    onClick={() => setShowAdrForm(false)}
                    className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    className="rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white"
                  >
                    Salvar ADR
                  </button>
                </div>
              </form>
            )}

            <div className="space-y-2">
              {visibleAdrs.map((adr) => (
                <div
                  key={adr.adr_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-2 text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="font-semibold text-slate-100">{adr.title}</div>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-mono uppercase ${
                        adr.status === "accepted"
                          ? "bg-emerald-500/20 text-emerald-300"
                          : adr.status === "proposed"
                          ? "bg-amber-500/20 text-amber-300"
                          : "bg-slate-800 text-slate-400"
                      }`}
                    >
                      {adr.status}
                    </span>
                  </div>
                  {adr.decision && (
                    <p className="text-[11px] text-slate-300 leading-relaxed">
                      {adr.decision}
                    </p>
                  )}
                  {adr.consequences.length > 0 && (
                    <ul className="list-disc pl-4 text-[11px] text-slate-400 space-y-0.5">
                      {adr.consequences.slice(0, 3).map((c, idx) => (
                        <li key={idx}>{c}</li>
                      ))}
                    </ul>
                  )}
                  {adr.status === "proposed" && (
                    <div className="flex gap-1.5 pt-1">
                      <button
                        type="button"
                        onClick={() =>
                          void handleAdrStatusChange(adr.adr_id, "accepted")
                        }
                        className="rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                      >
                        Aceitar ADR
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          void handleAdrStatusChange(adr.adr_id, "deprecated")
                        }
                        className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                      >
                        Deprecar
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {visibleAdrs.length === 0 && (
                <p className="text-[11px] text-slate-500">
                  Execute a Revisão dos 4 Agentes para propor ADRs automaticamente ou
                  adicione um ADR manual acima.
                </p>
              )}
            </div>
          </div>
        </aside>

        {/* Right Main Editor: Co-Authoring + Completeness + 4-Agent Review */}
        <section className="lg:col-span-8 space-y-5">
          {!selectedSpec ? (
            <div className="pvs-card p-10 text-center space-y-3">
              <FileText
                className="h-10 w-10 text-indigo-400 mx-auto"
                aria-hidden="true"
              />
              <h2 className="text-base font-semibold text-white">
                Selecione ou crie uma Spec Executável
              </h2>
              <p className="text-xs text-slate-400 max-w-md mx-auto">
                Transforme aprendizados do Discovery e Digital Twin Lab em contratos
                testáveis com pontuação 0–100, estados de UX e revisão independente de 4
                agentes.
              </p>
            </div>
          ) : (
            <>
              {/* Live Completeness Gauge + Actions */}
              <div className="pvs-card p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="text-xs uppercase tracking-wider text-slate-400">
                      Completude da Especificação Executável
                    </div>
                    <div className="flex items-baseline gap-2">
                      <span
                        data-testid="spec-completeness-score"
                        className={`text-3xl font-bold font-mono ${scoreColor(
                          selectedSpec.completeness_score
                        )}`}
                      >
                        {selectedSpec.completeness_score}
                      </span>
                      <span className="text-xs text-slate-400">/ 100 pontos</span>
                      <span className="text-[11px] text-slate-400">
                        (meta &gt;= 70 para Green Lane)
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={reviewing}
                      onClick={() => void handleFourAgentReview()}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-purple-400/40 bg-purple-500/15 px-3 py-2 text-xs font-semibold text-purple-200 hover:bg-purple-500/25 disabled:opacity-50"
                    >
                      <Bot className="h-3.5 w-3.5" aria-hidden="true" />
                      {reviewing ? "Revisando..." : "Rodar Revisão dos 4 Agentes"}
                    </button>
                    <button
                      type="button"
                      disabled={decomposing}
                      onClick={() => void handleDecomposeToBoard()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      <Kanban className="h-3.5 w-3.5" aria-hidden="true" />
                      {decomposing ? "Decompondo..." : "Decompor no Board"}
                    </button>
                  </div>
                </div>

                <div className="h-2.5 w-full rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className={`h-full transition-all duration-300 ${scoreBarColor(
                      selectedSpec.completeness_score
                    )}`}
                    style={{ width: `${Math.min(100, selectedSpec.completeness_score)}%` }}
                  />
                </div>

                {lastDecomposedCount !== null && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2 text-xs text-emerald-200">
                    <span>
                      {lastDecomposedCount} card(s) criados no Product Delivery Board
                      com rastreabilidade para <code>{selectedSpec.spec_id}</code>.
                    </span>
                    <Link
                      href="/board"
                      className="inline-flex items-center gap-1 font-semibold underline hover:text-white"
                    >
                      Abrir Product Delivery Board
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                )}

                {selectedSpec.validation_issues.length > 0 && (
                  <div className="space-y-1.5">
                    {selectedSpec.validation_issues.map((iss, i) => (
                      <div
                        key={i}
                        className={`flex items-start gap-2 rounded-md border px-3 py-1.5 text-xs ${
                          iss.severity === "error"
                            ? "border-rose-500/30 bg-rose-500/10 text-rose-200"
                            : iss.severity === "warning"
                            ? "border-amber-500/30 bg-amber-500/10 text-amber-200"
                            : "border-sky-500/30 bg-sky-500/10 text-sky-200"
                        }`}
                      >
                        {iss.severity === "info" ? (
                          <Info className="h-3.5 w-3.5 mt-0.5 shrink-0" aria-hidden="true" />
                        ) : (
                          <AlertTriangle
                            className="h-3.5 w-3.5 mt-0.5 shrink-0"
                            aria-hidden="true"
                          />
                        )}
                        <span>
                          <strong className="font-mono">{iss.location}:</strong>{" "}
                          {iss.message}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Co-Authoring Form */}
              <form onSubmit={handleSaveSpec} className="pvs-card p-5 space-y-5 text-xs">
                <div className="grid gap-4 md:grid-cols-3">
                  <label className="md:col-span-2 block space-y-1">
                    <span className="text-slate-300 font-medium">Título da Spec</span>
                    <input
                      className="pvs-input w-full px-3 py-2"
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      required
                    />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-slate-300 font-medium">Status</span>
                    <select
                      className="pvs-input w-full px-3 py-2"
                      value={editStatus}
                      onChange={(e) =>
                        setEditStatus(
                          e.target.value as "draft" | "in_review" | "approved"
                        )
                      }
                    >
                      <option value="draft">draft</option>
                      <option value="in_review">in_review</option>
                      <option value="approved">approved</option>
                    </select>
                  </label>
                </div>

                <label className="block space-y-1">
                  <span className="text-slate-300 font-medium">
                    Problem Statement & Contexto de Valor (mín. 40 caracteres para +25 pts)
                  </span>
                  <textarea
                    rows={3}
                    className="pvs-input w-full px-3 py-2"
                    value={editProblem}
                    onChange={(e) => setEditProblem(e.target.value)}
                    placeholder="Descreva a dor validada no Discovery, o público-alvo e o outcome esperado..."
                  />
                </label>

                {/* Acceptance Criteria */}
                <div className="space-y-2">
                  <span className="text-slate-300 font-medium block">
                    Critérios de Aceitação Testáveis (3+ critérios = +30 pts)
                  </span>
                  <div className="space-y-1.5">
                    {editCriteria.map((crit, idx) => (
                      <div
                        key={idx}
                        className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-1.5"
                      >
                        <CheckCircle2
                          className="h-3.5 w-3.5 text-emerald-400 shrink-0"
                          aria-hidden="true"
                        />
                        <span className="flex-1 text-slate-200">{crit}</span>
                        <button
                          type="button"
                          aria-label="Remover critério"
                          onClick={() =>
                            setEditCriteria((prev) =>
                              prev.filter((_, i) => i !== idx)
                            )
                          }
                          className="text-slate-500 hover:text-rose-400"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <input
                      className="pvs-input flex-1 px-3 py-1.5"
                      placeholder="Dado [contexto], quando [ação], então [resultado verificável]..."
                      value={newCriterion}
                      onChange={(e) => setNewCriterion(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          addCriterion();
                        }
                      }}
                    />
                    <button
                      type="button"
                      onClick={addCriterion}
                      className="rounded-lg border border-slate-700 px-3 py-1.5 font-medium text-slate-200 hover:bg-slate-800"
                    >
                      + Adicionar
                    </button>
                  </div>
                </div>

                {/* Designer UX Prototype & States */}
                <div className="grid gap-4 md:grid-cols-2 pt-2 border-t border-slate-800">
                  <div className="space-y-1">
                    <span className="text-slate-300 font-medium block">
                      Designer UX Prototype URL (Figma / v0 — +15 pts)
                    </span>
                    <div className="flex gap-2">
                      <input
                        type="url"
                        className="pvs-input flex-1 px-3 py-1.5"
                        placeholder="https://figma.com/file/..."
                        value={editUxUrl}
                        onChange={(e) => setEditUxUrl(e.target.value)}
                      />
                      {editUxUrl && (
                        <a
                          href={editUxUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-indigo-300 hover:bg-slate-800"
                        >
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <span className="text-slate-300 font-medium block">
                      UI & Accessibility States (3+ estados = +15 pts)
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {Array.from(new Set([...DEFAULT_UX_STATES, ...editUxStates])).map(
                        (st) => {
                          const active = editUxStates.includes(st);
                          return (
                            <button
                              key={st}
                              type="button"
                              onClick={() => toggleUxState(st)}
                              className={`rounded-full px-2.5 py-0.5 text-[11px] font-mono border transition-colors ${
                                active
                                  ? "border-indigo-400/50 bg-indigo-500/20 text-indigo-200"
                                  : "border-slate-800 bg-slate-900/60 text-slate-500"
                              }`}
                            >
                              {st}
                            </button>
                          );
                        }
                      )}
                    </div>
                    <div className="flex gap-1.5">
                      <input
                        className="pvs-input flex-1 px-2.5 py-1 text-[11px]"
                        placeholder="Outro estado (ex.: offline, rtl)"
                        value={customUxState}
                        onChange={(e) => setCustomUxState(e.target.value)}
                      />
                      <button
                        type="button"
                        onClick={addCustomUxState}
                        className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                      >
                        + Estado
                      </button>
                    </div>
                  </div>
                </div>

                <div className="flex justify-end">
                  <button
                    type="submit"
                    disabled={saving}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                  >
                    {saving ? "Salvando..." : "Salvar & Recalcular Completude"}
                  </button>
                </div>
              </form>

              {/* 4-Agent Independent Review Results */}
              {isPopulatedReview(selectedSpec.four_agent_review) && (
                <section
                  data-testid="four-agent-review-panel"
                  className="pvs-card p-5 space-y-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                      <ShieldCheck
                        className="h-4 w-4 text-purple-400"
                        aria-hidden="true"
                      />
                      Revisão Independente dos 4 Agentes
                    </h2>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-mono uppercase ${verdictStyle(
                        selectedSpec.four_agent_review.overall_recommendation
                      )}`}
                    >
                      {selectedSpec.four_agent_review.overall_recommendation}
                    </span>
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    {selectedSpec.four_agent_review.perspectives.map((p) => (
                      <div
                        key={p.agent}
                        className="rounded-lg border border-slate-800 bg-slate-900/70 p-3.5 space-y-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div>
                            <div className="font-semibold text-white">
                              {p.perspective}
                            </div>
                            <div className="font-mono text-[10px] text-slate-500">
                              {p.agent}
                            </div>
                          </div>
                          <span
                            className={`rounded border px-2 py-0.5 text-[10px] font-mono ${verdictStyle(
                              p.verdict
                            )}`}
                          >
                            {p.verdict}
                          </span>
                        </div>
                        <ul className="list-disc pl-4 space-y-1 text-slate-300">
                          {p.findings.map((f, idx) => (
                            <li key={idx}>{f}</li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* Wave 17: Clarifying Interview Gate, spec-driven-eval & Spec-Anchored Git Sync */}
              <div className="grid gap-5 lg:grid-cols-2">
                {/* Clarifying Interview Gate */}
                <section
                  data-testid="spec-interview-panel"
                  className="pvs-card p-5 space-y-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                      <MessageSquareMore
                        className="h-4 w-4 text-sky-400"
                        aria-hidden="true"
                      />
                      Spec Interview Gate
                    </h2>
                    <button
                      type="button"
                      data-testid="start-spec-interview-btn"
                      disabled={interviewLoading}
                      onClick={() => void handleStartInterview()}
                      className="rounded-lg bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
                    >
                      {interviewLoading ? "Analisando..." : "Entrevista Clarificadora"}
                    </button>
                  </div>
                  <p className="text-slate-400">
                    Fecha ambiguidades de falha, SLO, multi-tenancy e estados de UX antes da
                    decomposição em tarefas autônomas.
                  </p>
                  {interviewRes && (
                    <div className="space-y-3 pt-1">
                      <div className="font-mono text-[11px] text-sky-300">
                        Status: {interviewRes.readiness} · {interviewRes.question_count}{" "}
                        lacuna(s) detectada(s)
                      </div>
                      {interviewRes.questions.map((q) => (
                        <div
                          key={q.question_id}
                          className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 space-y-1.5"
                        >
                          <div className="font-semibold text-slate-100">{q.question}</div>
                          <div className="text-[11px] text-slate-400">{q.why_it_matters}</div>
                          <textarea
                            rows={2}
                            className="pvs-input w-full px-2.5 py-1.5 text-[11px]"
                            value={interviewAnswers[q.question_id] ?? ""}
                            onChange={(e) =>
                              setInterviewAnswers((prev) => ({
                                ...prev,
                                [q.question_id]: e.target.value,
                              }))
                            }
                          />
                        </div>
                      ))}
                      {interviewRes.questions.length > 0 && (
                        <button
                          type="button"
                          data-testid="apply-spec-interview-btn"
                          disabled={interviewLoading}
                          onClick={() => void handleApplyInterview()}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          Aplicar Respostas na Spec
                        </button>
                      )}
                    </div>
                  )}
                </section>

                {/* spec-driven-eval + Spec-Anchored Git Sync */}
                <section
                  data-testid="spec-driven-eval-panel"
                  className="pvs-card p-5 space-y-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                      <FlaskConical
                        className="h-4 w-4 text-emerald-400"
                        aria-hidden="true"
                      />
                      spec-driven-eval &amp; Git Sync
                    </h2>
                    <button
                      type="button"
                      data-testid="sync-spec-git-btn"
                      disabled={syncingGit}
                      onClick={() => void handleSyncSpecGit()}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
                    >
                      <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
                      {syncingGit ? "Syncing..." : "Preview Git Spec"}
                    </button>
                  </div>
                  <form onSubmit={handleRunSpecEval} className="space-y-2">
                    <input
                      aria-label="Changed files for spec eval"
                      className="pvs-input w-full px-2.5 py-1.5 font-mono text-[11px]"
                      value={evalFiles}
                      onChange={(e) => setEvalFiles(e.target.value)}
                      placeholder="Arquivos alterados no PR (CSV)..."
                    />
                    <textarea
                      rows={2}
                      className="pvs-input w-full px-2.5 py-1.5 text-[11px]"
                      value={evalSummary}
                      onChange={(e) => setEvalSummary(e.target.value)}
                      placeholder="Resumo da implementação ou trecho de diff (vazio usa auto-check dos critérios)..."
                    />
                    <button
                      type="submit"
                      data-testid="run-spec-driven-eval-btn"
                      disabled={evalLoading}
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      {evalLoading ? "Avaliando PR..." : "Avaliar PR contra Spec"}
                    </button>
                  </form>

                  {specEvalRes && (
                    <div
                      data-testid="spec-driven-eval-results"
                      className="rounded-lg border border-emerald-500/35 bg-slate-950/70 p-3 space-y-2"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-bold text-emerald-300">
                          Compliance: {specEvalRes.spec_compliance_score}/100
                        </span>
                        <span className="rounded bg-indigo-500/20 px-2 py-0.5 font-mono uppercase text-[10px] text-indigo-200">
                          {specEvalRes.recommendation}
                        </span>
                      </div>
                      <div className="space-y-1">
                        {specEvalRes.criteria_results.map((cr) => (
                          <div
                            key={cr.criterion_index}
                            className="flex items-center justify-between gap-2 text-[11px]"
                          >
                            <span className="text-slate-300 truncate">
                              AC-{cr.criterion_index}: {cr.criterion}
                            </span>
                            <span
                              className={`font-mono uppercase shrink-0 ${
                                cr.status === "pass"
                                  ? "text-emerald-300"
                                  : cr.status === "partial"
                                  ? "text-amber-300"
                                  : "text-rose-300"
                              }`}
                            >
                              {cr.status}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {gitSyncRes && (
                    <div
                      data-testid="spec-git-sync-preview"
                      className="rounded-lg border border-slate-800 bg-slate-950 p-3 space-y-1.5"
                    >
                      <div className="font-mono text-[11px] text-sky-300">
                        {gitSyncRes.file_path} · drift: {gitSyncRes.drift_status}
                      </div>
                      <pre className="max-h-36 overflow-auto font-mono text-[10px] text-slate-300 whitespace-pre-wrap">
                        {gitSyncRes.markdown_preview}
                      </pre>
                    </div>
                  )}
                </section>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
