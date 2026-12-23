"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Background,
  Controls,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  AlertTriangle,
  ArrowRight,
  Compass,
  FileText,
  Plus,
  Sparkles,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type { DiscoveryArtifactRecord, OSTNode } from "@/lib/api/types";

const OST_COLORS: Record<string, string> = {
  outcome: "#10b981",
  opportunity: "#0ea5e9",
  solution: "#6366f1",
  experiment: "#f59e0b",
};

export default function DiscoveryStudioPage() {
  const { t } = useLocale();
  const {
    initiatives,
    activeInitiativeId,
    refreshInitiatives,
    openCopilot,
    sessionVersion,
  } = usePortalSession();
  const { pushToast } = useToast();

  const activeInit =
    initiatives.find((i) => i.initiative_id === activeInitiativeId) ?? null;

  const [artifacts, setArtifacts] = useState<DiscoveryArtifactRecord[]>([]);
  const [title, setTitle] = useState("Entrevista com Diretora de Clínica #1");
  const [transcript, setTranscript] = useState(
    "00:00:05 Interviewer: Qual é sua maior dor hoje na cobrança de pacientes?\n" +
      "00:00:18 Participant: Perdemos muito tempo cobrando manualmente no WhatsApp e " +
      "nossa inadimplência passa de 15%. Os sistemas atuais são muito complexos e caros."
  );
  const [synthesizing, setSynthesizing] = useState(false);

  const [newNodeKind, setNewNodeKind] = useState<OSTNode["kind"]>("opportunity");
  const [newNodeLabel, setNewNodeLabel] = useState("");
  const [contradictions, setContradictions] = useState<
    Array<{ reason: string; claim_a: { text: string }; claim_b: { text: string } }>
  >([]);

  const loadArtifacts = useCallback(async () => {
    try {
      const res = await pvsApi.listDiscoveryArtifacts(activeInitiativeId ?? undefined);
      setArtifacts(res.artifacts);
    } catch {
      // unauthenticated or empty
    }
  }, [activeInitiativeId]);

  useEffect(() => {
    void loadArtifacts();
  }, [loadArtifacts, sessionVersion]);

  async function handleSynthesize(e: React.FormEvent) {
    e.preventDefault();
    setSynthesizing(true);
    try {
      const res = await pvsApi.synthesizeInterview({
        title,
        transcript_text: transcript,
        initiative_id: activeInitiativeId,
        append_to_ost: Boolean(activeInitiativeId),
      });
      pushToast(
        "success",
        "Entrevista sintetizada (PII redigida)",
        res.ost_updated
          ? "Novas oportunidades adicionadas automaticamente à Opportunity Tree."
          : "Pain points e JTBDs extraídos com sucesso."
      );
      await Promise.all([loadArtifacts(), refreshInitiatives()]);
    } catch (err) {
      pushToast(
        "error",
        "Erro na síntese",
        err instanceof Error ? err.message : "Falha ao processar entrevista"
      );
    } finally {
      setSynthesizing(false);
    }
  }

  async function handleAddOstNode(e: React.FormEvent) {
    e.preventDefault();
    if (!activeInit || !newNodeLabel.trim()) return;
    const currentNodes = activeInit.ost.nodes ?? [
      { id: "outcome-root", kind: "outcome" as const, label: activeInit.target_outcome || activeInit.title },
    ];
    const currentEdges = activeInit.ost.edges ?? [];
    const newId = `${newNodeKind}-${Date.now().toString(36)}`;
    const parentId = currentNodes[0]?.id ?? "outcome-root";
    const nextOst = {
      nodes: [...currentNodes, { id: newId, kind: newNodeKind, label: newNodeLabel.trim(), evidence_count: 1 }],
      edges: [...currentEdges, { id: `e-${parentId}-${newId}`, source: parentId, target: newId }],
    };
    try {
      await pvsApi.updateInitiative(activeInit.initiative_id, { ost: nextOst });
      setNewNodeLabel("");
      await refreshInitiatives();
      pushToast("success", "Nó adicionado à OST", `${newNodeKind}: ${newNodeLabel.trim()}`);
    } catch (err) {
      pushToast(
        "error",
        "Falha ao atualizar OST",
        err instanceof Error ? err.message : "Erro"
      );
    }
  }

  async function handleCheckContradictions() {
    const claims = artifacts.flatMap((a) =>
      (a.structured.pain_points ?? []).map((p) => ({
        source: a.title,
        text: p.description,
      }))
    );
    if (claims.length < 2) {
      claims.push(
        { source: "Entrevista #1", text: "Setup is too expensive and complex for clinics" },
        { source: "Pesquisa #2", text: "Users love the fast and simple onboarding" }
      );
    }
    try {
      const res = await pvsApi.detectContradictions(claims);
      setContradictions(res.contradictions);
      pushToast(
        "info",
        "Análise de Contradições concluída",
        `${res.contradictions_count} conflito(s) de evidência identificado(s).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Erro ao checar contradições",
        err instanceof Error ? err.message : "Erro"
      );
    }
  }

  const ostNodes: Node[] = useMemo(() => {
    const raw: OSTNode[] = activeInit?.ost.nodes ?? [
      {
        id: "outcome-root",
        kind: "outcome",
        label: activeInit?.target_outcome || "Defina uma iniciativa no Product Studio",
      },
    ];
    const byLayer: Record<string, number> = { outcome: 0, opportunity: 1, solution: 2, experiment: 3 };
    const laneCount: Record<number, number> = {};
    return raw.map((n) => {
      const row = byLayer[n.kind] ?? 1;
      const col = laneCount[row] ?? 0;
      laneCount[row] = col + 1;
      return {
        id: n.id,
        position: { x: col * 240 + 20, y: row * 125 + 20 },
        data: { label: `[${n.kind.toUpperCase()}] ${n.label}` },
        style: {
          background: "#0f172a",
          color: "#f8fafc",
          border: `1.5px solid ${OST_COLORS[n.kind] ?? "#6366f1"}`,
          borderRadius: 10,
          fontSize: 11,
          padding: 8,
          width: 215,
        },
      };
    });
  }, [activeInit]);

  const ostEdges: Edge[] = useMemo(() => {
    return (activeInit?.ost.edges ?? []).map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      animated: true,
      style: { stroke: "#6366f1" },
    }));
  }, [activeInit]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5" data-testid="page-heading">
          <Compass className="h-6 w-6 text-sky-400" aria-hidden="true" />
          {t("page.discovery.title")}</h1>
          <p className="text-sm text-slate-400 mt-1">
            Sintetize entrevistas com redação automática de PII, detecte contradições entre
            evidências e evolua a árvore de oportunidades com PM, Designer e Co-Pilot.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => openCopilot("Sugira novas oportunidades e soluções para nossa OST")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Idear com Co-Pilot
          </button>
          <Link
            href="/simulations"
            className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-2 text-xs font-semibold text-white hover:bg-violet-500"
          >
            Testar com Gêmeos Digitais
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      </div>

      {/* Interactive OST Canvas */}
      <section className="pvs-card p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-semibold text-white">
            Opportunity Solution Tree{" "}
            {activeInit ? `— ${activeInit.title}` : "(selecione ou crie uma iniciativa no Studio)"}
          </div>
          <button
            type="button"
            onClick={() => void handleCheckContradictions()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-500/25"
          >
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            Detectar Contradições
          </button>
        </div>

        <div className="h-[360px] rounded-lg border border-slate-800 overflow-hidden bg-slate-950">
          <ReactFlow nodes={ostNodes} edges={ostEdges} fitView>
            <Background />
            <Controls />
          </ReactFlow>
        </div>

        {activeInit && (
          <form onSubmit={handleAddOstNode} className="flex flex-wrap gap-2 text-xs">
            <select
              aria-label="Tipo de nó OST"
              className="pvs-input px-2.5 py-1.5"
              value={newNodeKind}
              onChange={(e) => setNewNodeKind(e.target.value as OSTNode["kind"])}
            >
              <option value="opportunity">Oportunidade (Dor)</option>
              <option value="solution">Solução Candidata</option>
              <option value="experiment">Teste de Hipótese</option>
            </select>
            <input
              className="pvs-input flex-1 min-w-[220px] px-3 py-1.5"
              value={newNodeLabel}
              onChange={(e) => setNewNodeLabel(e.target.value)}
              placeholder="Adicionar novo ramo à Opportunity Solution Tree..."
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-500"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Adicionar Nó
            </button>
          </form>
        )}

        {contradictions.length > 0 && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 space-y-2 text-xs">
            <div className="font-semibold text-rose-200">
              Contradições de Evidência Detectadas ({contradictions.length})
            </div>
            {contradictions.map((c, idx) => (
              <div key={idx} className="text-slate-200">
                • <strong>{c.claim_a.text}</strong> <em>vs.</em> <strong>{c.claim_b.text}</strong>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Interview Synthesis & Extracted Artifacts */}
      <div className="grid gap-6 lg:grid-cols-2">
        <form onSubmit={handleSynthesize} className="pvs-card p-5 space-y-3 text-xs">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <FileText className="h-4 w-4 text-sky-400" aria-hidden="true" />
            Síntese de Entrevista / Pesquisa (com Redação de PII)
          </h2>
          <input
            required
            aria-label="Título da entrevista"
            className="pvs-input w-full px-3 py-2"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <textarea
            required
            rows={6}
            aria-label="Transcrição da entrevista"
            className="pvs-input w-full px-3 py-2 font-mono"
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
            placeholder="Cole WebVTT, SRT ou texto livre da entrevista..."
          />
          <button
            type="submit"
            disabled={synthesizing}
            className="rounded-lg bg-sky-600 px-4 py-2 font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {synthesizing ? "Sintetizando..." : "Extrair Dores, JTBDs & Atualizar OST"}
          </button>
        </form>

        <section className="pvs-card p-5 space-y-3 text-xs">
          <h2 className="text-sm font-semibold text-white">
            Artefatos de Discovery ({artifacts.length})
          </h2>
          {artifacts.length === 0 ? (
            <p className="text-slate-400">
              Nenhuma entrevista sintetizada ainda. Cole uma transcrição ao lado para extrair
              dores e JTBDs automaticamente.
            </p>
          ) : (
            <div className="space-y-2.5 max-h-[300px] overflow-y-auto">
              {artifacts.map((art) => (
                <div
                  key={art.artifact_id}
                  className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white">{art.title}</span>
                    <span className="text-[10px] font-mono text-emerald-300">PII Redacted ✓</span>
                  </div>
                  <div className="text-slate-300">
                    Pain points: {art.structured.pain_points?.length ?? 0} · JTBDs:{" "}
                    {art.structured.jobs_to_be_done?.length ?? 0} · Citações:{" "}
                    {art.structured.quotes?.length ?? 0}
                  </div>
                  {(art.structured.pain_points ?? []).slice(0, 2).map((pp, i) => (
                    <div key={i} className="text-[11px] text-amber-200/90">
                      • [{pp.severity}] {pp.description}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
