"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Search, Sparkles, X } from "lucide-react";
import { pvsApi } from "@/lib/api/client";
import type { SpotlightItem } from "@/lib/api/types";

const STATIC_PAGES: SpotlightItem[] = [
  { id: "p-dash", title: "My Work & Dashboards", subtitle: "Customizable Widgets & Human-in-the-Loop Inbox", route: "/dashboards", category: "Pages" },
  { id: "p-cat", title: "Software Catalog (Context Lake)", subtitle: "Services, Environments, AI Agents, Resources", route: "/software-catalog", category: "Pages" },
  { id: "p-bp", title: "Blueprints & Data Model", subtitle: "Entity-Relationship Graph & Permissions Simulator", route: "/blueprints", category: "Pages" },
  { id: "p-sc", title: "Maturity Scorecards & Campaigns", subtitle: "Basic → Bronze → Silver → Gold & Team Leaderboards", route: "/scorecards", category: "Pages" },
  { id: "p-ss", title: "Self-Service Actions Hub", subtitle: "Create, Day-2 Ops, Ephemeral TTL & Approvals", route: "/self-service", category: "Pages" },
  { id: "p-auto", title: "Workflows & Automations", subtitle: "Event Triggers & Visual DAG with HITL Timeout", route: "/automations", category: "Pages" },
  { id: "p-int", title: "Integrations & Ocean Exporters", subtitle: "JQ Mapping Studio & Live Sync", route: "/integrations", category: "Pages" },
  { id: "p-studio", title: "Product Studio", subtitle: "AI Product Lifecycle & Initiatives", route: "/studio", category: "Pages" },
  { id: "p-specs", title: "Spec Studio & ADRs", subtitle: "0–100 Spec Scoring & 4-Agent Review", route: "/specs", category: "Pages" },
  { id: "p-board", title: "Product Delivery Board", subtitle: "8-Column Kanban (Humans + Agents)", route: "/board", category: "Pages" },
  { id: "p-outcomes", title: "Outcomes & Causal ROI", subtitle: "Digital Twin vs. Reality Calibration", route: "/outcomes", category: "Pages" },
];

export function SpotlightModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [groups, setGroups] = useState<Record<string, SpotlightItem[]>>({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    const timer = setTimeout(() => {
      void pvsApi
        .spotlightSearch(query)
        .then((res) => {
          if (!cancelled) setGroups(res.groups);
        })
        .catch(() => {
          if (!cancelled) setGroups({});
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 120);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [open, query]);

  if (!open) return null;

  const qLower = query.trim().toLowerCase();
  const matchingPages = STATIC_PAGES.filter(
    (p) =>
      !qLower ||
      p.title.toLowerCase().includes(qLower) ||
      p.subtitle.toLowerCase().includes(qLower)
  );

  const mergedGroups: Record<string, SpotlightItem[]> = {
    ...groups,
    Pages: matchingPages,
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 pt-16 p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Spotlight Command Palette"
        data-testid="spotlight-modal"
        className="w-full max-w-2xl rounded-2xl border border-[var(--pvs-border)] bg-[var(--pvs-surface)] shadow-2xl overflow-hidden"
      >
        <div className="flex items-center gap-2.5 border-b border-[var(--pvs-border)] px-4 py-3">
          <Search className="h-4 w-4 text-indigo-400 shrink-0" aria-hidden="true" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Spotlight Search: Entities, Blueprints, Self-Service Actions, Scorecards, Pages..."
            className="flex-1 bg-transparent text-sm text-white placeholder:text-slate-500 focus:outline-none"
          />
          {loading && (
            <span className="text-[11px] text-slate-400 font-mono">searching...</span>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Spotlight"
            className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-[65vh] overflow-y-auto p-3 space-y-4">
          {Object.entries(mergedGroups).map(([cat, items]) => {
            if (!items || items.length === 0) return null;
            return (
              <div key={cat} className="space-y-1">
                <div className="px-2 text-[10px] font-semibold uppercase tracking-wider text-slate-400 flex items-center justify-between">
                  <span>{cat}</span>
                  <span className="font-mono">{items.length}</span>
                </div>
                <div className="space-y-1">
                  {items.map((it) => (
                    <Link
                      key={`${cat}-${it.id}`}
                      href={it.route}
                      onClick={onClose}
                      className="flex items-center justify-between gap-3 rounded-lg px-3 py-2 text-xs hover:bg-indigo-500/15 hover:text-white text-slate-200 transition-colors"
                    >
                      <div className="min-w-0">
                        <div className="font-medium truncate">{it.title}</div>
                        <div className="text-[11px] text-slate-400 truncate">
                          {it.subtitle}
                        </div>
                      </div>
                      <ArrowRight className="h-3.5 w-3.5 text-slate-500 shrink-0" aria-hidden="true" />
                    </Link>
                  ))}
                </div>
              </div>
            );
          })}
        </div>

        <div className="border-t border-[var(--pvs-border)] bg-slate-950/40 px-4 py-2 flex items-center justify-between text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <Sparkles className="h-3 w-3 text-indigo-400" aria-hidden="true" />
            Context Lake Spotlight
          </span>
          <span>
            <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px]">⌘P</kbd>{" "}
            Search ·{" "}
            <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px]">⌘K</kbd>{" "}
            AI Co-Pilot ·{" "}
            <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px]">ESC</kbd>{" "}
            Close
          </span>
        </div>
      </div>
    </div>
  );
}
