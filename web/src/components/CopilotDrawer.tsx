"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Bot,
  Brain,
  Check,
  Loader2,
  Send,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  CopilotGenUICard,
  CopilotToolCall,
  ProductMemoryRecord,
} from "@/lib/api/types";

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolCalls: CopilotToolCall[];
  cards: CopilotGenUICard[];
  memoryProposals: ProductMemoryRecord[];
  memoriesUsed?: number;
}

const DEFAULT_PILLS = ["@memory", "@context-graph", "@personas", "@ost"];

const ROUTE_QUICK_PROMPTS: Record<string, string[]> = {
  "/studio": [
    "Quero explorar um novo produto do zero para reduzir inadimplência em PMEs",
    "Lembre que nossos clientes PME preferem assinatura mensal sem fidelidade",
  ],
  "/discovery": [
    "Estruture uma Opportunity Solution Tree para fricção no onboarding",
    "Quais dores devo testar primeiro com Gêmeos Digitais?",
  ],
  "/simulations": [
    "Monte um Focus Group com gêmeos digitais de perfis céticos e inovadores",
    "Sugira um cenário de usabilidade e acessibilidade para validar o fluxo",
  ],
  "/experiments": [
    "Ajude a dimensionar um experimento A/B com 80% de power e MDE de 15%",
  ],
  "/memory": [
    "Consulte a memória do produto e o Context Graph sobre pagamentos",
  ],
  "/specs": [
    "Ajude a estruturar critérios de aceitação e estados de UX para a Spec",
    "O que a Revisão dos 4 Agentes avalia antes de decompor no Board?",
  ],
  "/board": [
    "Quais cards devo atribuir ao agente autônomo com cálculo de Blast Radius?",
    "Como sincronizar o Delivery Board com Linear ou Jira?",
  ],
  "/outcomes": [
    "Explique como calcular Causal Lift (DiD) e calibrar Gêmeos Digitais vs. Realidade",
  ],
  "/software-catalog": [
    "Explique como funcionam Blueprints, Mirror, Calculation e Aggregation properties",
  ],
  "/blueprints": [
    "Como testar permissões por campo sensível no Simulador de Blueprint?",
  ],
  "/scorecards": [
    "Como evoluir serviços do nível Bronze para Gold nas Campanhas de Engenharia?",
  ],
  "/self-service": [
    "Quero criar um ambiente efêmero com TTL automático e aprovação HITL",
  ],
  "/automations": [
    "Como configurar automações de limpeza TTL e alertas de queda de Scorecard?",
  ],
  "/dashboards": [
    "Crie um widget de pizza com a distribuição do Scorecard Production Readiness",
  ],
};

export function CopilotDrawer({
  open,
  onClose,
  activeRoute,
  initiativeId,
  initiativeTitle,
  initialPrompt,
  onConsumeInitialPrompt,
}: {
  open: boolean;
  onClose: () => void;
  activeRoute: string;
  initiativeId: string | null;
  initiativeTitle: string | null;
  initialPrompt: string | null;
  onConsumeInitialPrompt: () => void;
}) {
  const { pushToast } = useToast();
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [selectedPills, setSelectedPills] = useState<string[]>(DEFAULT_PILLS);
  const [reviewedIds, setReviewedIds] = useState<Record<string, string>>({});
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [turns, streaming]);

  async function ensureSession(): Promise<string> {
    if (sessionId) return sessionId;
    const created = await pvsApi.createCopilotSession({
      title: initiativeTitle ? `Copilot: ${initiativeTitle}` : "AI Product Copilot",
      initiative_id: initiativeId,
      active_route: activeRoute,
      context_pills: selectedPills,
    });
    setSessionId(created.session_id);
    return created.session_id;
  }

  async function sendMessage(text: string) {
    const clean = text.trim();
    if (!clean || streaming) return;
    setInput("");
    setStreaming(true);

    const userTurnId = `u-${Date.now()}`;
    const assistantTurnId = `a-${Date.now()}`;
    setTurns((prev) => [
      ...prev,
      {
        id: userTurnId,
        role: "user",
        content: clean,
        toolCalls: [],
        cards: [],
        memoryProposals: [],
      },
      {
        id: assistantTurnId,
        role: "assistant",
        content: "",
        toolCalls: [],
        cards: [],
        memoryProposals: [],
      },
    ]);

    try {
      const sid = await ensureSession();
      await pvsApi.streamCopilotMessage(
        sid,
        {
          message: clean,
          active_route: activeRoute,
          initiative_id: initiativeId,
          context_pills: selectedPills,
        },
        (ev) => {
          setTurns((prev) =>
            prev.map((t) => {
              if (t.id !== assistantTurnId) return t;
              if (ev.type === "context.snapshot") {
                return {
                  ...t,
                  memoriesUsed: Number(ev.payload.approved_memories_used ?? 0),
                };
              }
              if (ev.type === "tool.call.result") {
                return {
                  ...t,
                  toolCalls: [...t.toolCalls, ev.payload as unknown as CopilotToolCall],
                };
              }
              if (ev.type === "text.delta") {
                return {
                  ...t,
                  content: t.content + String(ev.payload.delta ?? ""),
                };
              }
              if (ev.type === "genui.card") {
                return {
                  ...t,
                  cards: [...t.cards, ev.payload as unknown as CopilotGenUICard],
                };
              }
              if (ev.type === "memory.proposal") {
                return {
                  ...t,
                  memoryProposals: [
                    ...t.memoryProposals,
                    ev.payload as unknown as ProductMemoryRecord,
                  ],
                };
              }
              return t;
            })
          );
        }
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to reach Co-Pilot";
      setTurns((prev) =>
        prev.map((t) =>
          t.id === assistantTurnId
            ? {
                ...t,
                content:
                  t.content ||
                  `Não foi possível conectar ao Co-Pilot (${msg}). Inicie uma sessão no menu lateral.`,
              }
            : t
        )
      );
    } finally {
      setStreaming(false);
    }
  }

  useEffect(() => {
    if (open && initialPrompt) {
      const p = initialPrompt;
      onConsumeInitialPrompt();
      void sendMessage(p);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialPrompt]);

  function togglePill(pill: string) {
    setSelectedPills((prev) =>
      prev.includes(pill) ? prev.filter((p) => p !== pill) : [...prev, pill]
    );
  }

  async function handleMemoryDecision(memoryId: string, decision: "approve" | "reject") {
    try {
      await pvsApi.reviewMemory(memoryId, decision);
      setReviewedIds((prev) => ({ ...prev, [memoryId]: decision }));
      pushToast(
        "success",
        decision === "approve" ? "Memória aprovada" : "Memória descartada",
        "Atualizada no Memory & Context Hub."
      );
    } catch (err) {
      pushToast(
        "error",
        "Erro ao revisar memória",
        err instanceof Error ? err.message : "Falha na revisão"
      );
    }
  }

  if (!open) return null;

  const quickPrompts =
    ROUTE_QUICK_PROMPTS[activeRoute] ?? ROUTE_QUICK_PROMPTS["/studio"] ?? [];

  return (
    <aside
      aria-label="AI Product Co-Pilot"
      data-testid="copilot-drawer"
      className="fixed inset-y-0 right-0 z-50 flex w-full max-w-md flex-col border-l border-[var(--pvs-border)] bg-[var(--pvs-surface)] shadow-2xl"
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[var(--pvs-border)] px-4 py-3">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/20 border border-indigo-400/40">
            <Sparkles className="h-4 w-4 text-indigo-300" aria-hidden="true" />
          </div>
          <div>
            <div className="text-sm font-semibold text-white">PVS AI Co-Pilot</div>
            <div className="text-[11px] text-slate-400 truncate max-w-[230px]">
              {activeRoute}
              {initiativeTitle ? ` · ${initiativeTitle}` : " · Global Context"}
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close AI Co-Pilot"
          className="rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      {/* Context Pills Bar */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[var(--pvs-border)] px-4 py-2 bg-slate-950/30">
        <span className="text-[10px] uppercase tracking-wider text-slate-500 mr-1">
          Context:
        </span>
        {DEFAULT_PILLS.map((pill) => {
          const active = selectedPills.includes(pill);
          return (
            <button
              key={pill}
              type="button"
              onClick={() => togglePill(pill)}
              className={`rounded-full px-2 py-0.5 text-[11px] font-mono transition-colors ${
                active
                  ? "bg-indigo-500/25 text-indigo-200 border border-indigo-400/40"
                  : "bg-slate-900/60 text-slate-500 border border-slate-800"
              }`}
            >
              {pill}
            </button>
          );
        })}
      </div>

      {/* Messages Stream */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-4 text-xs">
        {turns.length === 0 && (
          <div className="space-y-3">
            <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 p-3.5 text-slate-200 space-y-1.5">
              <div className="font-semibold flex items-center gap-1.5 text-indigo-200">
                <Bot className="h-4 w-4" aria-hidden="true" />
                Workspace Híbrido Conversacional + Visual
              </div>
              <p className="text-slate-300 leading-relaxed">
                Converse naturalmente para iniciar descobertas, montar painéis de Gêmeos
                Digitais, salvar aprendizados na Memória ou dimensionar experimentos A/B.
              </p>
            </div>
            <div className="space-y-1.5">
              <div className="text-[11px] font-medium text-slate-400">
                Sugestões para {activeRoute}:
              </div>
              {quickPrompts.map((qp) => (
                <button
                  key={qp}
                  type="button"
                  onClick={() => void sendMessage(qp)}
                  className="w-full text-left rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-slate-200 hover:border-indigo-500/40 hover:bg-slate-800/70 transition-colors"
                >
                  {qp}
                </button>
              ))}
            </div>
          </div>
        )}

        {turns.map((turn) => (
          <div
            key={turn.id}
            className={`space-y-2 ${turn.role === "user" ? "pl-8" : "pr-2"}`}
          >
            <div
              className={`rounded-xl px-3.5 py-2.5 whitespace-pre-wrap leading-relaxed ${
                turn.role === "user"
                  ? "bg-indigo-600 text-white ml-auto"
                  : "border border-slate-800 bg-slate-900/70 text-slate-200"
              }`}
            >
              {typeof turn.memoriesUsed === "number" && turn.role === "assistant" && (
                <div className="mb-2 inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300 border border-emerald-500/30">
                  <Brain className="h-3 w-3" aria-hidden="true" />
                  Usando {turn.memoriesUsed} memória(s) aprovada(s)
                </div>
              )}

              {turn.toolCalls.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1.5">
                  {turn.toolCalls.map((tc, i) => (
                    <span
                      key={`${tc.tool}-${i}`}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950/60 px-2 py-0.5 text-[10px] font-mono text-slate-300"
                    >
                      <Wrench className="h-2.5 w-2.5 text-indigo-400" aria-hidden="true" />
                      {tc.tool}: {tc.summary}
                    </span>
                  ))}
                </div>
              )}

              <div>{turn.content || (streaming ? "Pensando..." : "")}</div>
            </div>

            {/* Generative UI Cards */}
            {turn.cards.map((card, idx) => (
              <div
                key={`${card.card_type}-${idx}`}
                className="rounded-xl border border-indigo-500/35 bg-indigo-950/30 p-3 space-y-2"
              >
                <div className="text-xs font-semibold text-indigo-200">{card.title}</div>
                {Array.isArray(card.personas) && (
                  <div className="grid grid-cols-2 gap-1.5">
                    {(card.personas as Array<{ id: string; name: string; occupation?: string }>).map(
                      (p) => (
                        <div
                          key={p.id}
                          className="rounded border border-slate-800 bg-slate-900/70 px-2 py-1 text-[11px]"
                        >
                          <div className="font-medium text-slate-100 truncate">{p.name}</div>
                          <div className="text-[10px] text-slate-400 truncate">
                            {p.occupation || p.id}
                          </div>
                        </div>
                      )
                    )}
                  </div>
                )}
                {Array.isArray(card.next_steps) && (
                  <div className="flex flex-wrap gap-1.5">
                    {(card.next_steps as Array<{ label: string; route: string }>).map((st) => (
                      <Link
                        key={st.route}
                        href={st.route}
                        onClick={onClose}
                        className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/25"
                      >
                        {st.label}
                        <ArrowRight className="h-3 w-3" aria-hidden="true" />
                      </Link>
                    ))}
                  </div>
                )}
                {card.action_route && (
                  <Link
                    href={card.action_route}
                    onClick={onClose}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-indigo-500"
                  >
                    {card.action_label || "Abrir tela"}
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                )}
              </div>
            ))}

            {/* Inline Memory Inbox Proposals */}
            {turn.memoryProposals.map((mem) => {
              const verdict = reviewedIds[mem.memory_id];
              return (
                <div
                  key={mem.memory_id}
                  className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 space-y-2"
                >
                  <div className="flex items-center justify-between text-[11px] font-semibold text-amber-200">
                    <span className="flex items-center gap-1">
                      <Brain className="h-3.5 w-3.5" aria-hidden="true" />
                      Memory Inbox Proposal
                    </span>
                    <span className="font-mono text-[10px]">{mem.scope}</span>
                  </div>
                  <p className="text-slate-100">{mem.content}</p>
                  {verdict ? (
                    <div className="text-[11px] font-medium text-emerald-300">
                      Status: {verdict === "approve" ? "Aprovada na memória" : "Descartada"}
                    </div>
                  ) : (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => void handleMemoryDecision(mem.memory_id, "approve")}
                        className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                      >
                        <Check className="h-3 w-3" aria-hidden="true" />
                        Aprovar na Memória
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleMemoryDecision(mem.memory_id, "reject")}
                        className="rounded-md border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                      >
                        Descartar
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ))}
      </div>

      {/* Input Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void sendMessage(input);
        }}
        className="border-t border-[var(--pvs-border)] p-3 flex items-center gap-2"
      >
        <input
          aria-label="Mensagem para o AI Co-Pilot"
          className="pvs-input flex-1 px-3 py-2 text-xs"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Pergunte, simule gêmeos digitais, ou diga 'Lembre que...'"
          disabled={streaming}
        />
        <button
          type="submit"
          disabled={streaming || !input.trim()}
          className="inline-flex items-center justify-center rounded-lg bg-indigo-600 p-2 text-white hover:bg-indigo-500 disabled:opacity-50"
          aria-label="Enviar mensagem"
        >
          {streaming ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <Send className="h-4 w-4" aria-hidden="true" />
          )}
        </button>
      </form>
    </aside>
  );
}
