"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  GitBranch,
  MessageSquarePlus,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  Send,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  ChatOpsNotificationReceipt,
  MissionListResponse,
  MissionMilestone,
  MissionPresenceParticipant,
  MissionRecord,
  MissionWorkerLogEntry,
} from "@/lib/api/types";

interface SplitDiffRow {
  lineNo: number;
  oldText: string;
  newText: string;
  kind: "context" | "removed" | "added";
}

function parseSplitDiffRows(patch: string): SplitDiffRow[] {
  const rows: SplitDiffRow[] = [];
  let lineNo = 12;
  for (const raw of patch.split("\n")) {
    if (!raw || raw.startsWith("---") || raw.startsWith("+++") || raw.startsWith("@@")) {
      continue;
    }
    if (raw.startsWith("-")) {
      rows.push({ lineNo, oldText: raw.slice(1), newText: "", kind: "removed" });
    } else if (raw.startsWith("+")) {
      rows.push({ lineNo, oldText: "", newText: raw.slice(1), kind: "added" });
      lineNo += 1;
    } else {
      const content = raw.startsWith(" ") ? raw.slice(1) : raw;
      rows.push({ lineNo, oldText: content, newText: content, kind: "context" });
      lineNo += 1;
    }
  }
  return rows;
}

export default function MissionControlPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [data, setData] = useState<MissionListResponse | null>(null);
  const [selectedMissionId, setSelectedMissionId] = useState<string | null>(null);
  const [selectedMilestoneId, setSelectedMilestoneId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // Create new mission form
  const [showNewForm, setShowNewForm] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newObjective, setNewObjective] = useState("");
  const [newIsolation, setNewIsolation] = useState<"git_worktree" | "microvm">("git_worktree");

  // Interactive Plan Editor + Steering
  const [steerNote, setSteerNote] = useState("");
  const [planDraft, setPlanDraft] = useState("");

  // Inline Split-Diff Comment -> 1-Click Agent Re-Prompt
  const [commentLine, setCommentLine] = useState<number>(14);
  const [commentBody, setCommentBody] = useState(
    "Add structured audit checkpoint and validate tenant_id before processing."
  );

  // Wave 21: Multiplayer Presence, Live Worker Logs & ChatOps HITL Bridge
  const [activeReviewers, setActiveReviewers] = useState<MissionPresenceParticipant[]>([]);
  const [workerLogs, setWorkerLogs] = useState<MissionWorkerLogEntry[]>([]);
  const [chatOpsProvider, setChatOpsProvider] = useState<"slack" | "teams" | "github">("slack");
  const [chatOpsReceipt, setChatOpsReceipt] = useState<ChatOpsNotificationReceipt | null>(null);
  const [chatOpsCmd, setChatOpsCmd] = useState("/pvs approve ret_prune_legacy_03");
  const [chatOpsDecisionOut, setChatOpsDecisionOut] = useState<string | null>(null);

  const loadMissions = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.listMissions();
      setData(res);
      setSelectedMissionId((prev) => {
        const exists = res.missions.find((m) => m.mission_id === prev);
        const chosen = exists ?? res.missions[0] ?? null;
        if (chosen) {
          setSelectedMilestoneId((prevMs) => {
            const msExists = chosen.milestones.find((ms) => ms.milestone_id === prevMs);
            const targetMs =
              msExists ??
              chosen.milestones.find((ms) => Boolean(ms.diff_patch)) ??
              chosen.milestones[0] ??
              null;
            if (targetMs) setPlanDraft(targetMs.plan_steps.join("\n"));
            return targetMs ? targetMs.milestone_id : null;
          });
        }
        return chosen ? chosen.mission_id : null;
      });
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMissions();
  }, [loadMissions, sessionVersion]);

  const selectedMission: MissionRecord | null =
    data?.missions.find((m) => m.mission_id === selectedMissionId) ?? null;
  const selectedMilestone: MissionMilestone | null =
    selectedMission?.milestones.find((ms) => ms.milestone_id === selectedMilestoneId) ??
    selectedMission?.milestones[0] ??
    null;

  useEffect(() => {
    if (!selectedMissionId) return;
    let cancelled = false;
    void pvsApi
      .updateMissionPresence(selectedMissionId, {
        active_milestone_id: selectedMilestoneId,
        cursor_line: commentLine,
      })
      .then((res) => {
        if (!cancelled) {
          setActiveReviewers(res.participants);
          setWorkerLogs(res.recent_logs);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedMissionId, selectedMilestoneId, commentLine]);

  async function handleCaptureVisualProof() {
    if (!selectedMission || !selectedMilestone) return;
    setBusy(true);
    try {
      const res = await pvsApi.captureMilestoneVisualProof(
        selectedMission.mission_id,
        selectedMilestone.milestone_id,
        { route_tested: "/missions", viewport: "1440x900" }
      );
      pushToast(
        "success",
        "Visual Proof Playwright capturado",
        `SHA-256: ${res.visual_proof.sha256 ?? "verified"} · 0 console errors.`
      );
      await loadMissions();
      const pres = await pvsApi.updateMissionPresence(selectedMission.mission_id, {
        active_milestone_id: selectedMilestone.milestone_id,
        cursor_line: commentLine,
      });
      setActiveReviewers(pres.participants);
      setWorkerLogs(pres.recent_logs);
    } catch (err) {
      pushToast("error", "Falha ao capturar Visual Proof", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSendChatOpsCard() {
    setBusy(true);
    try {
      const res = await pvsApi.notifyChatOpsHitl({
        provider: chatOpsProvider,
        target_kind: "retrospective_proposal",
        target_id: "ret_prune_legacy_03",
      });
      setChatOpsReceipt(res.receipt);
      pushToast(
        "success",
        `ChatOps ${chatOpsProvider.toUpperCase()} Card pronto`,
        `Status: ${res.receipt.status}`
      );
    } catch (err) {
      pushToast("error", "Falha no ChatOps Notify", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunChatOpsDecision(e: React.FormEvent) {
    e.preventDefault();
    if (!chatOpsCmd.trim()) return;
    setBusy(true);
    try {
      const res = await pvsApi.applyChatOpsHitlDecision({
        provider: chatOpsProvider,
        command_text: chatOpsCmd.trim(),
      });
      setChatOpsDecisionOut(
        `${res.provider.toUpperCase()} → ${res.target_kind}:${res.target_id} = ${res.decision.toUpperCase()} (by ${res.reviewed_by})`
      );
      pushToast("success", "ChatOps HITL aplicado", `${res.target_id} → ${res.decision}`);
    } catch (err) {
      pushToast("error", "Falha no comando ChatOps", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  function handlePickMission(m: MissionRecord) {
    setSelectedMissionId(m.mission_id);
    const ms = m.milestones.find((x) => Boolean(x.diff_patch)) ?? m.milestones[0] ?? null;
    setSelectedMilestoneId(ms ? ms.milestone_id : null);
    setPlanDraft(ms ? ms.plan_steps.join("\n") : "");
  }

  function handlePickMilestone(ms: MissionMilestone) {
    setSelectedMilestoneId(ms.milestone_id);
    setPlanDraft(ms.plan_steps.join("\n"));
  }

  async function handleCreateMission(e: React.FormEvent) {
    e.preventDefault();
    if (!newTitle.trim() || !newObjective.trim()) return;
    setBusy(true);
    try {
      const created = await pvsApi.createMission({
        title: newTitle.trim(),
        objective: newObjective.trim(),
        isolation_mode: newIsolation,
      });
      setShowNewForm(false);
      setNewTitle("");
      setNewObjective("");
      await loadMissions();
      setSelectedMissionId(created.mission_id);
      pushToast(
        "success",
        "Missão Multi-Milestone lançada",
        `${created.milestones.length} milestones com Git Worktrees isolados.`
      );
    } catch (err) {
      pushToast("error", "Falha ao criar missão", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleControl(action: "pause" | "resume" | "steer" | "cancel" | "advance") {
    if (!selectedMission) return;
    setBusy(true);
    try {
      const res = await pvsApi.controlMission(selectedMission.mission_id, {
        action,
        steering_note: action === "steer" ? steerNote.trim() : undefined,
        milestone_id: selectedMilestone?.milestone_id,
        updated_plan_steps:
          action === "steer"
            ? planDraft
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean)
            : undefined,
      });
      if (action === "steer") setSteerNote("");
      pushToast("success", `Mission ${action.toUpperCase()}`, res.detail);
      await loadMissions();
    } catch (err) {
      pushToast("error", "Falha no controle da missão", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleInlineDiffReprompt(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedMission || !selectedMilestone || !commentBody.trim()) return;
    setBusy(true);
    try {
      const res = await pvsApi.commentAndRepromptMilestone(
        selectedMission.mission_id,
        selectedMilestone.milestone_id,
        {
          file_path: selectedMilestone.diff_file || selectedMilestone.target_paths[0] || "src/service.py",
          line: commentLine,
          body: commentBody.trim(),
          trigger_reprompt: true,
        }
      );
      pushToast(
        "success",
        "1-Click Agent Re-Prompt concluído",
        `Patch atualizado na L${commentLine} · Verification Guards: ${
          res.milestone.verification_summary?.passed ? "PASS (0 shortcuts)" : "HOLD"
        }.`
      );
      await loadMissions();
    } catch (err) {
      pushToast("error", "Falha no Re-Prompt", err instanceof Error ? err.message : "Erro.");
    } finally {
      setBusy(false);
    }
  }

  async function handleMovingTargetCheck() {
    if (!selectedMission) return;
    setBusy(true);
    try {
      const targetFile =
        selectedMilestone?.target_paths[0] ?? "src/product_value_system/api/routes/fabric.py";
      const res = await pvsApi.checkMissionMovingTarget(selectedMission.mission_id, {
        base_commit_sha: "main-head-9f2a1c",
        changed_files: [targetFile],
        create_board_item: false,
      });
      pushToast(
        res.alert.drift_detected ? "info" : "success",
        res.alert.drift_detected
          ? "Moving-Target Parity Drift detectado"
          : "Sem conflito com branch base",
        res.alert.recommended_action
      );
      await loadMissions();
    } catch (err) {
      pushToast(
        "error",
        "Falha no Moving-Target Check",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setBusy(false);
    }
  }

  const diffRows = selectedMilestone?.diff_patch
    ? parseSplitDiffRows(selectedMilestone.diff_patch)
    : [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <Rocket className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.missions.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Milestones paralelos em <strong>Git Worktrees / MicroVMs</strong> com contexto limpo,
            controle mid-flight (<code>pause / steer / resume</code>), Moving-Target Drift Watcher
            e comentários inline com <strong>1-Click Agent Re-Prompt</strong>.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="new-mission-btn"
            onClick={() => setShowNewForm((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nova Missão
          </button>
          <button
            type="button"
            onClick={() => void loadMissions()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {/* Fleet Task Matrix */}
      <div
        data-testid="fleet-task-matrix"
        className="grid gap-3 grid-cols-2 sm:grid-cols-5 text-xs"
      >
        {(
          [
            ["queued", "Queued", "text-slate-300"],
            ["working", "Working", "text-sky-300"],
            ["waiting_human", "Waiting Human", "text-amber-300"],
            ["paused", "Paused", "text-rose-300"],
            ["shipped", "Shipped", "text-emerald-300"],
          ] as const
        ).map(([key, label, color]) => (
          <div key={key} className="pvs-card p-3.5 space-y-1">
            <div className="text-slate-400">{label}</div>
            <div className={`text-2xl font-bold font-mono ${color}`}>
              {data?.task_matrix[key] ?? 0}
            </div>
          </div>
        ))}
      </div>

      {/* New Mission Form */}
      {showNewForm && (
        <form
          data-testid="new-mission-form"
          onSubmit={handleCreateMission}
          className="pvs-card p-5 space-y-3 border-indigo-500/40 text-xs"
        >
          <div className="font-semibold text-white">Lançar Nova Missão Multi-Milestone</div>
          <div className="grid gap-3 md:grid-cols-3">
            <input
              required
              className="pvs-input md:col-span-2 px-3 py-2"
              placeholder="Título (ex: Migrar Billing API para v2 com Shadow Parity)"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
            />
            <select
              aria-label="Modo de isolamento"
              className="pvs-input px-3 py-2 font-mono"
              value={newIsolation}
              onChange={(e) =>
                setNewIsolation(e.target.value as "git_worktree" | "microvm")
              }
            >
              <option value="git_worktree">git_worktree</option>
              <option value="microvm">microvm (gVisor)</option>
            </select>
          </div>
          <textarea
            required
            rows={2}
            className="pvs-input w-full px-3 py-2"
            placeholder="Objetivo mensurável e critérios de paridade/verificação..."
            value={newObjective}
            onChange={(e) => setNewObjective(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowNewForm(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 font-semibold text-white hover:bg-indigo-500"
            >
              Criar Missão
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <p className="text-xs text-slate-400">Carregando Mission Control...</p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Left Rail: Active Missions */}
          <aside className="lg:col-span-4 space-y-3">
            {(data?.missions ?? []).map((m) => (
              <button
                key={m.mission_id}
                type="button"
                onClick={() => handlePickMission(m)}
                className={`w-full text-left pvs-card p-4 space-y-2 transition-colors ${
                  selectedMission?.mission_id === m.mission_id
                    ? "border-indigo-500/60 bg-indigo-950/20"
                    : "hover:border-slate-700"
                }`}
              >
                <div className="flex items-center justify-between gap-2 text-[11px] font-mono">
                  <span className="text-indigo-300">{m.budget_tier}</span>
                  <span className="rounded-full border border-slate-700 px-2 py-0.5 uppercase text-slate-200">
                    {m.status}
                  </span>
                </div>
                <div className="font-semibold text-sm text-white leading-snug">{m.title}</div>
                <p className="text-xs text-slate-400 line-clamp-2">{m.objective}</p>
                <div className="flex items-center justify-between text-[11px] text-slate-400 pt-1">
                  <span className="inline-flex items-center gap-1">
                    <Users className="h-3 w-3" aria-hidden="true" />
                    {m.participants.length} participantes
                  </span>
                  <span className="font-mono">{m.milestones.length} milestones</span>
                </div>
              </button>
            ))}
          </aside>

          {/* Right Workspace: Selected Mission + Split-Diff Review Studio */}
          <section className="lg:col-span-8 space-y-5">
            {selectedMission && (
              <>
                {/* Mid-Flight Controls & Participants */}
                <div className="pvs-card p-5 space-y-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h2 className="text-base font-bold text-white">{selectedMission.title}</h2>
                      <p className="text-xs text-slate-400 mt-1">{selectedMission.objective}</p>
                    </div>
                    <span
                      data-testid="selected-mission-status"
                      className="rounded-full border border-indigo-500/40 bg-indigo-500/15 px-3 py-1 text-xs font-mono uppercase text-indigo-200"
                    >
                      {selectedMission.status}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <button
                      type="button"
                      data-testid="mission-pause-btn"
                      disabled={busy}
                      onClick={() => void handleControl("pause")}
                      className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1.5 font-semibold text-amber-200 hover:bg-amber-500/25"
                    >
                      <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                      Pause
                    </button>
                    <button
                      type="button"
                      data-testid="mission-resume-btn"
                      disabled={busy}
                      onClick={() => void handleControl("resume")}
                      className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 font-semibold text-emerald-200 hover:bg-emerald-500/25"
                    >
                      <Play className="h-3.5 w-3.5" aria-hidden="true" />
                      Resume
                    </button>
                    <button
                      type="button"
                      data-testid="mission-moving-target-btn"
                      disabled={busy}
                      onClick={() => void handleMovingTargetCheck()}
                      className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1.5 font-semibold text-sky-200 hover:bg-sky-500/25"
                    >
                      <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                      Check Moving-Target Drift
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleControl("advance")}
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-500"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Promote Milestone
                    </button>
                  </div>

                  {/* Wave 21: Multiplayer Presence Bar */}
                  <div
                    data-testid="mission-presence-bar"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-[11px]"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-emerald-300">
                        <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                        Live Presence ({activeReviewers.length || 1})
                      </span>
                      {activeReviewers.map((p) => (
                        <span
                          key={p.user_id}
                          className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 font-mono text-[10px] text-indigo-200"
                        >
                          {p.user_id} ({p.role}
                          {p.cursor_line ? ` · L${p.cursor_line}` : ""})
                        </span>
                      ))}
                    </div>
                    <span className="font-mono text-[10px] text-slate-400">
                      SSE Stream · Worker Logs: {workerLogs.length}
                    </span>
                  </div>

                  {/* Moving Target Alerts */}
                  {(() => {
                    const latestAlert = selectedMission.moving_target_alerts[0];
                    if (!latestAlert) return null;
                    return (
                      <div
                        data-testid="moving-target-alert-box"
                        className="rounded-lg border border-amber-500/40 bg-amber-950/25 p-3 text-xs space-y-1"
                      >
                        <div className="font-semibold text-amber-200">
                          Moving-Target Parity Alert ({latestAlert.base_commit_sha})
                        </div>
                        <div className="text-slate-300">{latestAlert.recommended_action}</div>
                        <div className="font-mono text-[11px] text-amber-300">
                          Arquivos sobrepostos: {latestAlert.overlapping_files.join(", ")}
                        </div>
                      </div>
                    );
                  })()}

                  {/* Isolated Worktree Milestones Strip */}
                  <div className="grid gap-3 md:grid-cols-3 text-xs">
                    {selectedMission.milestones.map((ms) => (
                      <button
                        key={ms.milestone_id}
                        type="button"
                        onClick={() => handlePickMilestone(ms)}
                        className={`text-left rounded-lg border p-3 space-y-1.5 transition-colors ${
                          selectedMilestone?.milestone_id === ms.milestone_id
                            ? "border-indigo-400 bg-slate-900"
                            : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1 font-mono text-[10px]">
                          <span className="text-sky-300">{ms.isolation_mode}</span>
                          <span className="uppercase text-emerald-300">{ms.status}</span>
                        </div>
                        <div className="font-semibold text-white line-clamp-2">{ms.title}</div>
                        <div className="font-mono text-[10px] text-slate-400 truncate flex items-center gap-1">
                          <GitBranch className="h-3 w-3 shrink-0" aria-hidden="true" />
                          {ms.worktree_branch}
                        </div>
                        <div className="font-mono text-[10px] text-slate-500">
                          session: {ms.clean_context_session_id}
                        </div>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Interactive Plan Editor + Steering */}
                {selectedMilestone && (
                  <div className="pvs-card p-5 space-y-3 text-xs">
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                        <Sparkles className="h-4 w-4 text-purple-400" aria-hidden="true" />
                        Interactive Plan Editor &amp; Mid-Flight Steering
                      </h3>
                      <span className="font-mono text-[11px] text-slate-400">
                        worker: {selectedMilestone.worker}
                      </span>
                    </div>
                    <textarea
                      rows={3}
                      aria-label="Milestone plan steps"
                      className="pvs-input w-full px-3 py-2 font-mono text-[11px]"
                      value={planDraft}
                      onChange={(e) => setPlanDraft(e.target.value)}
                    />
                    <div className="flex gap-2">
                      <input
                        className="pvs-input flex-1 px-3 py-1.5"
                        placeholder="Diretriz de steering para o worker (ex.: preservar idempotência no retry)..."
                        value={steerNote}
                        onChange={(e) => setSteerNote(e.target.value)}
                      />
                      <button
                        type="button"
                        data-testid="mission-steer-btn"
                        disabled={busy}
                        onClick={() => void handleControl("steer")}
                        className="inline-flex items-center gap-1 rounded-lg bg-purple-600 px-3 py-1.5 font-semibold text-white hover:bg-purple-500"
                      >
                        <Send className="h-3.5 w-3.5" aria-hidden="true" />
                        Salvar Plano &amp; Steer
                      </button>
                    </div>
                  </div>
                )}

                {/* Inline Split-Diff Review Studio + Visual Proof */}
                {selectedMilestone && (
                  <div
                    data-testid="inline-split-diff-studio"
                    className="pvs-card p-5 space-y-4 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                        <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                        Inline Split-Diff Review — <code>{selectedMilestone.diff_file}</code>
                      </h3>
                      {selectedMilestone.verification_summary && (
                        <span
                          className={`rounded-full border px-2.5 py-0.5 font-mono text-[10px] ${
                            selectedMilestone.verification_summary.passed
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                              : "border-rose-500/40 bg-rose-500/15 text-rose-200"
                          }`}
                        >
                          AST Assertion &amp; Anti-Shortcut:{" "}
                          {selectedMilestone.verification_summary.passed ? "PASS" : "BLOCKED"}
                        </span>
                      )}
                    </div>

                    {/* Wave 21: Visual Proof (Computer Use / Playwright Evidence Bundle) */}
                    <div
                      data-testid="visual-proof-panel"
                      className="rounded-lg border border-indigo-500/30 bg-indigo-950/20 p-3 space-y-2.5 text-[11px] text-indigo-200"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="flex items-center gap-2">
                          <Eye className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          <span>
                            <strong>Visual &amp; Evidence Proof:</strong>{" "}
                            {selectedMilestone.visual_proof?.summary ??
                              "Nenhuma prova visual capturada para este milestone."}
                          </span>
                        </span>
                        <button
                          type="button"
                          data-testid="capture-visual-proof-btn"
                          disabled={busy}
                          onClick={() => void handleCaptureVisualProof()}
                          className="rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                        >
                          Capturar Visual Proof (Playwright)
                        </button>
                      </div>
                      {selectedMilestone.visual_proof?.preview_data_uri && (
                        <div
                          data-testid="visual-proof-artifact"
                          className="space-y-2 border-t border-indigo-500/20 pt-2"
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={selectedMilestone.visual_proof.preview_data_uri}
                            alt={`Visual proof ${selectedMilestone.visual_proof.proof_id ?? ""}`}
                            className="max-w-md rounded border border-slate-700"
                          />
                          <div className="font-mono text-[10px] text-emerald-300">
                            proof_id: {selectedMilestone.visual_proof.proof_id} · sha256:{" "}
                            {selectedMilestone.visual_proof.sha256} · console_errors:{" "}
                            {selectedMilestone.visual_proof.console_error_count ?? 0}
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Split Diff Table */}
                    <div className="rounded-lg border border-slate-800 bg-slate-950 overflow-x-auto font-mono text-[11px]">
                      <div className="grid grid-cols-12 border-b border-slate-800 bg-slate-900/90 px-2 py-1 text-slate-400">
                        <div className="col-span-1">L#</div>
                        <div className="col-span-5">Original (Before)</div>
                        <div className="col-span-6">Proposto (After — clique na linha)</div>
                      </div>
                      {diffRows.length === 0 ? (
                        <div className="p-3 text-slate-500">
                          Nenhum hunk neste milestone (selecione M2 para revisar o split-diff).
                        </div>
                      ) : (
                        diffRows.map((row, idx) => (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => setCommentLine(row.lineNo)}
                            className={`w-full text-left grid grid-cols-12 px-2 py-0.5 border-b border-slate-900/80 hover:bg-indigo-500/10 ${
                              commentLine === row.lineNo ? "ring-1 ring-indigo-500/60" : ""
                            }`}
                          >
                            <span className="col-span-1 text-slate-500">{row.lineNo}</span>
                            <span
                              className={`col-span-5 pr-2 truncate ${
                                row.kind === "removed"
                                  ? "bg-rose-950/50 text-rose-200"
                                  : "text-slate-400"
                              }`}
                            >
                              {row.oldText}
                            </span>
                            <span
                              className={`col-span-6 pl-2 truncate ${
                                row.kind === "added"
                                  ? "bg-emerald-950/40 text-emerald-200"
                                  : "text-slate-300"
                              }`}
                            >
                              {row.newText}
                            </span>
                          </button>
                        ))
                      )}
                    </div>

                    {/* Inline Comment -> 1-Click Agent Re-Prompt Composer */}
                    <form onSubmit={handleInlineDiffReprompt} className="space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-indigo-300">Linha L{commentLine}:</span>
                        <input
                          aria-label="Inline diff comment"
                          className="pvs-input flex-1 px-3 py-1.5"
                          value={commentBody}
                          onChange={(e) => setCommentBody(e.target.value)}
                          placeholder="Comentário inline para o agente corrigir..."
                        />
                        <button
                          type="submit"
                          data-testid="inline-diff-reprompt-btn"
                          disabled={busy}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
                          Comentar &amp; 1-Click Re-Prompt
                        </button>
                      </div>
                    </form>

                    {selectedMilestone.diff_comments.length > 0 && (
                      <div data-testid="inline-diff-comments-list" className="space-y-1.5">
                        {selectedMilestone.diff_comments.map((c) => (
                          <div
                            key={c.comment_id}
                            className="rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 flex items-center justify-between gap-2"
                          >
                            <div>
                              <span className="font-mono text-indigo-300">
                                L{c.line} · {c.author}:
                              </span>{" "}
                              <span className="text-slate-200">{c.body}</span>
                            </div>
                            <span className="rounded bg-emerald-500/20 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                              {c.resolved ? "re-prompt verified" : "open"}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Wave 21: Live Worker Log Console & Bidirectional ChatOps HITL Bridge */}
                <div className="grid gap-4 md:grid-cols-2 text-xs">
                  <div
                    data-testid="mission-worker-logs"
                    className="pvs-card p-4 space-y-2.5"
                  >
                    <h3 className="text-sm font-semibold text-white">
                      Live Worker &amp; Collaboration Stream
                    </h3>
                    {workerLogs.length === 0 ? (
                      <p className="text-[11px] text-slate-400">
                        Capture Visual Proof ou controle a missão para streamar eventos ao vivo.
                      </p>
                    ) : (
                      <div className="space-y-1.5 max-h-44 overflow-auto font-mono text-[11px]">
                        {workerLogs.map((log) => (
                          <div
                            key={log.log_id}
                            className="rounded border border-slate-800 bg-slate-950/80 px-2.5 py-1.5 text-slate-300"
                          >
                            <span className="text-sky-300">[{log.actor}]</span> {log.message}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div
                    data-testid="chatops-hitl-panel"
                    className="pvs-card p-4 space-y-3 border-emerald-500/30"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold text-white">
                        ChatOps HITL Bridge (Slack / Teams / GitHub)
                      </h3>
                      <select
                        aria-label="ChatOps provider"
                        className="pvs-input px-2 py-1 font-mono text-[11px]"
                        value={chatOpsProvider}
                        onChange={(e) =>
                          setChatOpsProvider(e.target.value as "slack" | "teams" | "github")
                        }
                      >
                        <option value="slack">Slack Block Kit</option>
                        <option value="teams">MS Teams Adaptive</option>
                        <option value="github">GitHub PR Comment</option>
                      </select>
                    </div>
                    <button
                      type="button"
                      data-testid="chatops-notify-btn"
                      disabled={busy}
                      onClick={() => void handleSendChatOpsCard()}
                      className="rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-[11px] font-semibold text-sky-200 hover:bg-sky-500/25"
                    >
                      Gerar / Enviar HITL Card ({chatOpsProvider})
                    </button>
                    {chatOpsReceipt && (
                      <div
                        data-testid="chatops-receipt-box"
                        className="rounded border border-sky-500/35 bg-sky-950/20 px-2.5 py-1.5 font-mono text-[10px] text-sky-200"
                      >
                        provider: {chatOpsReceipt.provider} · status: {chatOpsReceipt.status} ·
                        target: {chatOpsReceipt.target_id}
                      </div>
                    )}
                    <form onSubmit={handleRunChatOpsDecision} className="flex gap-2">
                      <input
                        aria-label="ChatOps slash command"
                        className="pvs-input flex-1 px-2.5 py-1.5 font-mono text-[11px]"
                        value={chatOpsCmd}
                        onChange={(e) => setChatOpsCmd(e.target.value)}
                      />
                      <button
                        type="submit"
                        data-testid="chatops-exec-btn"
                        disabled={busy}
                        className="rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-emerald-500"
                      >
                        Executar
                      </button>
                    </form>
                    {chatOpsDecisionOut && (
                      <div
                        data-testid="chatops-decision-result"
                        className="rounded border border-emerald-500/35 bg-emerald-950/20 px-2.5 py-1.5 font-mono text-[10px] text-emerald-300"
                      >
                        {chatOpsDecisionOut}
                      </div>
                    )}
                  </div>
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
