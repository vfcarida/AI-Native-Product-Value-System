"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  LayoutGrid,
  RefreshCw,
  Sparkles,
  Trash2,
  UserCheck,
  Zap,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  CatalogEntityRecord,
  DashboardRecord,
  DashboardWidgetConfig,
  MyWorkInboxResponse,
  ScorecardEvalResponse,
  SelfServiceActionRecord,
} from "@/lib/api/types";

const TONE_CLASS: Record<string, string> = {
  indigo: "border-indigo-500/40 bg-indigo-950/25 text-indigo-200",
  amber: "border-amber-500/40 bg-amber-950/25 text-amber-200",
  rose: "border-rose-500/40 bg-rose-950/25 text-rose-200",
  emerald: "border-emerald-500/40 bg-emerald-950/25 text-emerald-200",
};

export default function MyWorkAndDashboardsPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [dashboards, setDashboards] = useState<DashboardRecord[]>([]);
  const [selectedDashId, setSelectedDashId] = useState<string>("");
  const [myWork, setMyWork] = useState<MyWorkInboxResponse | null>(null);
  const [scorecards, setScorecards] = useState<ScorecardEvalResponse[]>([]);
  const [entities, setEntities] = useState<CatalogEntityRecord[]>([]);
  const [actions, setActions] = useState<SelfServiceActionRecord[]>([]);
  const [loading, setLoading] = useState(true);

  // Port-style Natural Language AI Widget Generator
  const [aiPrompt, setAiPrompt] = useState("");
  const [buildingWidget, setBuildingWidget] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [dRes, mwRes, scRes, entRes, actRes] = await Promise.all([
        pvsApi.listDashboards(),
        pvsApi.getMyWorkInbox(),
        pvsApi.listScorecards(),
        pvsApi.listCatalogEntities(),
        pvsApi.listSelfServiceActions(),
      ]);
      setDashboards(dRes.dashboards);
      setMyWork(mwRes);
      setScorecards(scRes.scorecards);
      setEntities(entRes.entities);
      setActions(actRes.actions);
      if (dRes.dashboards.length > 0) {
        setSelectedDashId((prev) =>
          dRes.dashboards.some((d) => d.dashboard_id === prev)
            ? prev
            : dRes.dashboards[0]!.dashboard_id
        );
      }
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll, sessionVersion]);

  const activeDash =
    dashboards.find((d) => d.dashboard_id === selectedDashId) ?? null;

  async function handleGenerateAiWidget(e: React.FormEvent) {
    e.preventDefault();
    if (!aiPrompt.trim() || !activeDash) return;
    setBuildingWidget(true);
    try {
      const res = await pvsApi.generateAiDashboardWidget(
        aiPrompt.trim(),
        activeDash.dashboard_id
      );
      if (res.dashboard) {
        setDashboards((prev) =>
          prev.map((d) =>
            d.dashboard_id === res.dashboard!.dashboard_id ? res.dashboard! : d
          )
        );
      }
      setAiPrompt("");
      pushToast(
        "success",
        "AI Widget adicionado ao Dashboard",
        `${res.widget.title} (${res.widget.type}).`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao gerar widget",
        err instanceof Error ? err.message : "Erro."
      );
    } finally {
      setBuildingWidget(false);
    }
  }

  async function handleRemoveWidget(widgetId: string) {
    if (!activeDash) return;
    const nextWidgets = activeDash.widgets.filter((w) => w.id !== widgetId);
    try {
      const saved = await pvsApi.upsertDashboard({
        dashboard_id: activeDash.dashboard_id,
        slug: activeDash.slug,
        title: activeDash.title,
        persona: activeDash.persona,
        description: activeDash.description,
        widgets: nextWidgets,
        is_private: activeDash.is_private,
      });
      setDashboards((prev) =>
        prev.map((d) => (d.dashboard_id === saved.dashboard_id ? saved : d))
      );
    } catch {
      // ignore
    }
  }

  function renderWidget(w: DashboardWidgetConfig) {
    if (w.type === "number_alert") {
      const metricKey = (w.metric ?? "catalog_services") as keyof MyWorkInboxResponse["counts"];
      const val = myWork?.counts?.[metricKey] ?? 0;
      return (
        <div
          className={`rounded-xl border p-5 flex flex-col justify-between min-h-[140px] ${
            TONE_CLASS[w.tone ?? "indigo"] ?? TONE_CLASS.indigo
          }`}
        >
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold">{w.title}</span>
            <button
              type="button"
              aria-label="Remover widget"
              onClick={() => void handleRemoveWidget(w.id)}
              className="opacity-60 hover:opacity-100"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          <div className="text-4xl font-bold font-mono text-white">{val}</div>
          <div className="text-[11px] opacity-80 font-mono">{metricKey}</div>
        </div>
      );
    }

    if (w.type === "scorecard_donut") {
      const sc =
        scorecards.find((s) => s.scorecard.scorecard_id === w.scorecard_id) ??
        scorecards[0];
      const pie = sc
        ? [
            { name: "Passed", value: sc.rules_passed, color: "#10b981" },
            {
              name: "Failed",
              value: Math.max(0, sc.rules_tested - sc.rules_passed),
              color: "#f43f5e",
            },
          ]
        : [];
      return (
        <div className="pvs-card p-5 space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-white">{w.title}</span>
            <button
              type="button"
              aria-label="Remover widget"
              onClick={() => void handleRemoveWidget(w.id)}
              className="text-slate-500 hover:text-rose-400"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          <div className="h-36 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={pie} dataKey="value" nameKey="name" innerRadius={35} outerRadius={56}>
                  {pie.map((p) => (
                    <Cell key={p.name} fill={p.color} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </div>
          {sc && (
            <div className="text-center text-xs font-mono text-emerald-300">
              {sc.pass_rate_pct}% passed ({sc.entity_count} entities)
            </div>
          )}
        </div>
      );
    }

    if (w.type === "scorecard_bar") {
      const sc =
        scorecards.find((s) => s.scorecard.scorecard_id === w.scorecard_id) ??
        scorecards[0];
      return (
        <div className="pvs-card p-5 space-y-2 md:col-span-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-white">{w.title}</span>
            <button
              type="button"
              aria-label="Remover widget"
              onClick={() => void handleRemoveWidget(w.id)}
              className="text-slate-500 hover:text-rose-400"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={sc?.rule_results_by_team ?? []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="team" stroke="#94a3b8" tick={{ fontSize: 11 }} />
                <YAxis stroke="#94a3b8" unit="%" tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="pass_rate_pct" fill="#6366f1" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      );
    }

    if (w.type === "entity_table") {
      const scoped = entities
        .filter((e) => !w.blueprint_id || e.blueprint_id === w.blueprint_id)
        .slice(0, 5);
      return (
        <div className="pvs-card p-5 space-y-2 md:col-span-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-white">{w.title}</span>
            <Link href="/software-catalog" className="text-indigo-300 hover:underline">
              Ver todos →
            </Link>
          </div>
          <div className="divide-y divide-slate-800/80">
            {scoped.map((ent) => (
              <Link
                key={ent.entity_id}
                href={`/software-catalog/${ent.blueprint_id}/${ent.identifier}`}
                className="py-2 flex items-center justify-between hover:text-indigo-200"
              >
                <span className="font-medium text-white">{ent.title}</span>
                <span className="font-mono text-[11px] text-slate-400">
                  {ent.team || "unassigned"}
                </span>
              </Link>
            ))}
          </div>
        </div>
      );
    }

    if (w.type === "action_shortcuts") {
      return (
        <div className="pvs-card p-5 space-y-3 text-xs">
          <div className="font-semibold text-white flex items-center gap-1.5">
            <Zap className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            {w.title}
          </div>
          <div className="space-y-1.5">
            {actions.slice(0, 4).map((a) => (
              <Link
                key={a.action_id}
                href="/self-service"
                className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 hover:border-indigo-500/40"
              >
                <span className="text-slate-200 truncate">{a.title}</span>
                <ArrowRight className="h-3 w-3 text-indigo-400 shrink-0" aria-hidden="true" />
              </Link>
            ))}
          </div>
        </div>
      );
    }

    return (
      <div className="pvs-card p-5 space-y-2 text-xs">
        <div className="flex items-center justify-between">
          <span className="font-semibold text-white">{w.title}</span>
          <button
            type="button"
            aria-label="Remover widget"
            onClick={() => void handleRemoveWidget(w.id)}
            className="text-slate-500 hover:text-rose-400"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
        <p className="text-slate-300 leading-relaxed">{w.content}</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <LayoutGrid className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.dashboards.title")}</h1>
          <p className="text-sm text-slate-400">
            Inbox Human-in-the-Loop (&ldquo;Waiting for Me&rdquo; vs. &ldquo;Shipped Without Me&rdquo;),
            alertas de SLA/TTL e painéis customizáveis com gerador de widgets via IA.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          Atualizar
        </button>
      </header>

      {/* Port-Style "My Work" Human-Agent Collaboration Strip */}
      {myWork && (
        <div className="grid gap-4 lg:grid-cols-3 text-xs">
          <section
            data-testid="my-work-waiting"
            className="rounded-xl border border-amber-500/35 bg-amber-950/15 p-4 space-y-2.5"
          >
            <div className="font-semibold text-amber-200 flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                <UserCheck className="h-4 w-4" aria-hidden="true" />
                Tasks Waiting for Me
              </span>
              <span className="font-mono">{myWork.waiting_for_me.length}</span>
            </div>
            {myWork.waiting_for_me.length === 0 ? (
              <p className="text-slate-400">Nenhuma aprovação pendente no momento.</p>
            ) : (
              myWork.waiting_for_me.slice(0, 3).map((item) => (
                <Link
                  key={item.id}
                  href={item.route}
                  className="block rounded-lg border border-amber-500/30 bg-slate-950/60 p-2.5 hover:border-amber-400"
                >
                  <div className="font-semibold text-white">{item.title}</div>
                  <div className="text-[11px] text-amber-200/80 mt-0.5">
                    Why it needs a person: {item.why_needs_human}
                  </div>
                </Link>
              ))
            )}
          </section>

          <section className="rounded-xl border border-rose-500/35 bg-rose-950/15 p-4 space-y-2.5">
            <div className="font-semibold text-rose-200 flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                SLA &amp; Expired TTL Alerts
              </span>
              <span className="font-mono">{myWork.sla_alerts.length}</span>
            </div>
            {myWork.sla_alerts.length === 0 ? (
              <p className="text-slate-400">Zero alertas de TTL expirado ou SLA travado.</p>
            ) : (
              myWork.sla_alerts.slice(0, 3).map((al) => (
                <Link
                  key={al.id}
                  href={al.route}
                  className="block rounded-lg border border-rose-500/30 bg-slate-950/60 p-2.5 hover:border-rose-400"
                >
                  <div className="font-semibold text-white flex items-center gap-1">
                    <Clock className="h-3 w-3 text-rose-400" aria-hidden="true" />
                    {al.title}
                  </div>
                  <div className="text-[11px] text-rose-200/80 mt-0.5">{al.detail}</div>
                </Link>
              ))
            )}
          </section>

          <section className="rounded-xl border border-emerald-500/35 bg-emerald-950/15 p-4 space-y-2.5">
            <div className="font-semibold text-emerald-200 flex items-center justify-between">
              <span className="flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                Shipped Without Me (Autonomous)
              </span>
              <span className="font-mono">{myWork.shipped_without_me.length}</span>
            </div>
            {myWork.shipped_without_me.length === 0 ? (
              <p className="text-slate-400">
                Execuções autônomas concluídas aparecerão aqui automaticamente.
              </p>
            ) : (
              myWork.shipped_without_me.slice(0, 3).map((it) => (
                <Link
                  key={it.id}
                  href={it.route}
                  className="block rounded-lg border border-emerald-500/25 bg-slate-950/60 p-2.5 hover:border-emerald-400"
                >
                  <div className="font-semibold text-white">{it.title}</div>
                  <div className="text-[11px] text-emerald-200/80">{it.summary}</div>
                </Link>
              ))
            )}
          </section>
        </div>
      )}

      {/* Persona Dashboard Switcher + Port-Style Natural Language AI Widget Builder */}
      <div className="pvs-card p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2 text-xs">
            {dashboards.map((d) => (
              <button
                key={d.dashboard_id}
                type="button"
                onClick={() => setSelectedDashId(d.dashboard_id)}
                className={`rounded-lg px-3 py-1.5 font-semibold transition-colors ${
                  d.dashboard_id === selectedDashId
                    ? "bg-indigo-600 text-white"
                    : "border border-slate-800 bg-slate-900/60 text-slate-400 hover:text-white"
                }`}
              >
                {d.title}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={handleGenerateAiWidget} className="flex flex-wrap gap-2 text-xs">
          <input
            aria-label="Ask AI to build a dashboard widget"
            className="pvs-input flex-1 min-w-[240px] px-3 py-2"
            placeholder="Ask AI to build a widget: ex. 'Add a donut chart of AI Agent Governance scorecard' ou 'Show expired TTL alert'"
            value={aiPrompt}
            onChange={(e) => setAiPrompt(e.target.value)}
          />
          <button
            type="submit"
            disabled={buildingWidget || !activeDash || !aiPrompt.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            {buildingWidget ? "Construindo Widget..." : "+ AI Widget"}
          </button>
        </form>
      </div>

      {/* Modular Widget Grid */}
      {activeDash && (
        <div className="grid gap-4 md:grid-cols-3">
          {activeDash.widgets.map((w) => (
            <React.Fragment key={w.id}>{renderWidget(w)}</React.Fragment>
          ))}
        </div>
      )}
    </div>
  );
}
