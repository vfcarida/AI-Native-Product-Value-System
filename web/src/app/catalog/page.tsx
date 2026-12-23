"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Building2,
  FolderGit2,
  PlayCircle,
  Plus,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { TableSkeleton } from "@/components/Skeleton";
import { TierBadge } from "@/components/StatusBadges";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  RepoTier,
  RepositoryRecord,
  SquadRecord,
} from "@/lib/api/types";

const TIER_POLICY_PREVIEW: Record<
  RepoTier,
  { approvals: number; roles: string[]; note: string }
> = {
  "tier-1": {
    approvals: 2,
    roles: ["approver", "appsec"],
    note: "Critical service: Mandatory dual-approval (Tech Lead + AppSec), self-approval blocked, Draft PR human-only merge.",
  },
  "tier-2": {
    approvals: 1,
    roles: ["approver"],
    note: "Standard service: Requires 1 Tech Lead / Approver sign-off before sandboxed build & Draft PR.",
  },
  "tier-3": {
    approvals: 1,
    roles: ["developer"],
    note: "Internal tooling / non-critical service: Fast-path review with standard guardrails.",
  },
};

export default function CatalogPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [squads, setSquads] = useState<SquadRecord[]>([]);
  const [repos, setRepos] = useState<RepositoryRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Squad registration form
  const [squadForm, setSquadForm] = useState({
    squad_id: "",
    name: "",
    tribe: "",
    jira_project_key: "",
    slack_channel_id: "",
    monthly_budget_usd: "500",
    daily_budget_usd: "50",
    soft_alert_pct: "0.80",
  });
  const [savingSquad, setSavingSquad] = useState(false);

  // Repository registration form
  const [repoForm, setRepoForm] = useState({
    repo_id: "",
    github_full_name: "",
    default_branch: "main",
    tier: "tier-1" as RepoTier,
    sandbox_image: "python:3.12-slim",
    allowed_egress_domains: "api.github.com",
  });
  const [savingRepo, setSavingRepo] = useState(false);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sqRes, rpRes] = await Promise.all([
        pvsApi.listSquads(),
        pvsApi.listRepositories(),
      ]);
      setSquads(sqRes.squads);
      setRepos(rpRes.repositories);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load platform catalog"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog, sessionVersion]);

  async function handleSaveSquad(e: React.FormEvent) {
    e.preventDefault();
    setSavingSquad(true);
    try {
      const saved = await pvsApi.upsertSquad({
        squad_id: squadForm.squad_id.trim(),
        name: squadForm.name.trim(),
        tribe: squadForm.tribe.trim(),
        jira_project_key: squadForm.jira_project_key.trim(),
        slack_channel_id: squadForm.slack_channel_id.trim(),
        monthly_budget_usd: Number(squadForm.monthly_budget_usd),
        daily_budget_usd: Number(squadForm.daily_budget_usd),
        soft_alert_pct: Number(squadForm.soft_alert_pct),
      });
      pushToast(
        "success",
        "Squad registered",
        `${saved.name} (${saved.squad_id}) budget cap set to $${saved.monthly_budget_usd}/mo.`
      );
      setSquadForm((f) => ({ ...f, squad_id: "", name: "" }));
      await loadCatalog();
    } catch (err) {
      pushToast(
        "error",
        "Squad registration failed",
        err instanceof Error ? err.message : "Could not save squad."
      );
    } finally {
      setSavingSquad(false);
    }
  }

  async function handleSaveRepo(e: React.FormEvent) {
    e.preventDefault();
    setSavingRepo(true);
    try {
      const egress = repoForm.allowed_egress_domains
        .split(",")
        .map((d) => d.trim())
        .filter(Boolean);
      const saved = await pvsApi.upsertRepository({
        repo_id: repoForm.repo_id.trim(),
        github_full_name: repoForm.github_full_name.trim(),
        default_branch: repoForm.default_branch.trim() || "main",
        tier: repoForm.tier,
        sandbox_image: repoForm.sandbox_image.trim() || "python:3.12-slim",
        allowed_egress_domains: egress.length > 0 ? egress : ["api.github.com"],
      });
      pushToast(
        "success",
        "Repository registered",
        `${saved.github_full_name} enrolled under ${saved.tier} governance.`
      );
      setRepoForm((f) => ({ ...f, repo_id: "", github_full_name: "" }));
      await loadCatalog();
    } catch (err) {
      pushToast(
        "error",
        "Repository registration failed",
        err instanceof Error ? err.message : "Could not save repository."
      );
    } finally {
      setSavingRepo(false);
    }
  }

  const tierPreview = TIER_POLICY_PREVIEW[repoForm.tier];

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <FolderGit2 className="h-6 w-6 text-indigo-400" aria-hidden="true" />
          {t("page.catalog.title")}</h1>
          <p className="text-sm text-slate-400">
            Manage tenant-isolated engineering squads, FinOps monthly guardrails,
            and service repository HITL tier policies.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadCatalog()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          Refresh Catalog
        </button>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-amber-500/40 bg-amber-500/15 p-4 text-xs text-amber-200"
        >
          {error}
        </div>
      )}

      {/* Registered Repositories */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-white">
            Registered Repositories ({repos.length})
          </h2>
        </div>

        {loading ? (
          <TableSkeleton rows={3} />
        ) : repos.length === 0 ? (
          <div className="pvs-card p-6 text-center text-xs text-slate-400">
            No repositories registered for this squad yet. Register one below to
            enforce Tier-1/2/3 HITL policies and sandbox egress controls.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {repos.map((repo) => (
              <div
                key={repo.repo_id}
                className="pvs-card p-4 space-y-3 flex flex-col justify-between"
              >
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-semibold text-white">
                      {repo.github_full_name}
                    </span>
                    <TierBadge tier={repo.tier} />
                  </div>
                  <div className="text-xs text-slate-400 font-mono">
                    id: {repo.repo_id} • branch: {repo.default_branch} • sandbox:{" "}
                    {repo.sandbox_image}
                  </div>
                  <div className="text-xs text-slate-300">
                    Quorum: <strong>{repo.required_approvals}</strong> approval(s) —{" "}
                    {repo.required_roles.join(" + ")}
                  </div>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {repo.allowed_egress_domains.map((dom) => (
                      <span
                        key={dom}
                        className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300"
                      >
                        egress: {dom}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="pt-2 border-t border-slate-800/80 flex justify-end">
                  <Link
                    href={`/runs/new?repo_id=${encodeURIComponent(repo.repo_id)}`}
                    className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-300 hover:text-indigo-200"
                  >
                    <PlayCircle className="h-3.5 w-3.5" aria-hidden="true" />
                    Launch Run →
                  </Link>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Register Repository Form */}
        <form
          onSubmit={handleSaveRepo}
          className="pvs-card p-5 space-y-4"
          aria-label="Register Repository Form"
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Plus className="h-4 w-4 text-indigo-400" aria-hidden="true" />
            Register or Update Repository
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3 text-xs">
            <label className="space-y-1">
              <span className="text-slate-300">Repository ID *</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="repo-payments-api"
                value={repoForm.repo_id}
                onChange={(e) =>
                  setRepoForm((f) => ({ ...f, repo_id: e.target.value }))
                }
                required
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">GitHub Full Name (owner/repo) *</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="acme/payments-api"
                pattern="^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$"
                value={repoForm.github_full_name}
                onChange={(e) =>
                  setRepoForm((f) => ({ ...f, github_full_name: e.target.value }))
                }
                required
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Governance Tier *</span>
              <select
                className="pvs-input w-full px-3 py-2"
                value={repoForm.tier}
                onChange={(e) =>
                  setRepoForm((f) => ({ ...f, tier: e.target.value as RepoTier }))
                }
              >
                <option value="tier-1">tier-1 (Critical — Dual Quorum)</option>
                <option value="tier-2">tier-2 (Standard — Tech Lead)</option>
                <option value="tier-3">tier-3 (Internal Tooling)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Default Branch</span>
              <input
                className="pvs-input w-full px-3 py-2"
                value={repoForm.default_branch}
                onChange={(e) =>
                  setRepoForm((f) => ({ ...f, default_branch: e.target.value }))
                }
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Sandbox Container Image</span>
              <input
                className="pvs-input w-full px-3 py-2"
                value={repoForm.sandbox_image}
                onChange={(e) =>
                  setRepoForm((f) => ({ ...f, sandbox_image: e.target.value }))
                }
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Allowed Egress Domains (CSV)</span>
              <input
                className="pvs-input w-full px-3 py-2"
                value={repoForm.allowed_egress_domains}
                onChange={(e) =>
                  setRepoForm((f) => ({
                    ...f,
                    allowed_egress_domains: e.target.value,
                  }))
                }
              />
            </label>
          </div>

          <div
            data-testid="tier-policy-preview"
            className="flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-xs text-slate-300"
          >
            <ShieldAlert
              className="h-4 w-4 text-amber-400 shrink-0 mt-0.5"
              aria-hidden="true"
            />
            <div>
              <strong>Policy Preview ({repoForm.tier}):</strong>{" "}
              {tierPreview.approvals} approval(s) ({tierPreview.roles.join(" + ")}
              ) — {tierPreview.note}
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={savingRepo}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              {savingRepo ? "Saving Repository..." : "Save Repository"}
            </button>
          </div>
        </form>
      </section>

      {/* Squads Section */}
      <section className="space-y-4">
        <h2 className="text-base font-semibold text-white flex items-center gap-2">
          <Building2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          Engineering Squads ({squads.length})
        </h2>

        {squads.length > 0 && (
          <div className="pvs-card overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider text-[11px]">
                <tr>
                  <th className="px-5 py-3">Squad</th>
                  <th className="px-4 py-3">Tribe</th>
                  <th className="px-4 py-3">Jira / Slack</th>
                  <th className="px-4 py-3">Monthly Cap</th>
                  <th className="px-4 py-3">Daily Cap</th>
                  <th className="px-5 py-3">Soft Alert</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {squads.map((sq) => (
                  <tr key={sq.squad_id}>
                    <td className="px-5 py-2.5">
                      <div className="font-semibold text-slate-100">{sq.name}</div>
                      <div className="font-mono text-[11px] text-slate-400">
                        {sq.squad_id}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-300">
                      {sq.tribe || "—"}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-slate-400">
                      {sq.jira_project_key || "—"} / {sq.slack_channel_id || "—"}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-emerald-300">
                      ${sq.monthly_budget_usd.toFixed(2)}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-slate-300">
                      ${sq.daily_budget_usd.toFixed(2)}
                    </td>
                    <td className="px-5 py-2.5 font-mono text-amber-300">
                      {Math.round(sq.soft_alert_pct * 100)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Register Squad Form */}
        <form
          onSubmit={handleSaveSquad}
          className="pvs-card p-5 space-y-4"
          aria-label="Register Squad Form"
        >
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Plus className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            Register or Update Squad
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-4 text-xs">
            <label className="space-y-1">
              <span className="text-slate-300">Squad ID *</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="payments-core"
                value={squadForm.squad_id}
                onChange={(e) =>
                  setSquadForm((f) => ({ ...f, squad_id: e.target.value }))
                }
                required
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Display Name *</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="Payments Core"
                value={squadForm.name}
                onChange={(e) =>
                  setSquadForm((f) => ({ ...f, name: e.target.value }))
                }
                required
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Tribe / Domain</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="Financial Platform"
                value={squadForm.tribe}
                onChange={(e) =>
                  setSquadForm((f) => ({ ...f, tribe: e.target.value }))
                }
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Jira Project Key</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="PAY"
                value={squadForm.jira_project_key}
                onChange={(e) =>
                  setSquadForm((f) => ({ ...f, jira_project_key: e.target.value }))
                }
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Slack Channel ID</span>
              <input
                className="pvs-input w-full px-3 py-2"
                placeholder="C07PAYMENTS"
                value={squadForm.slack_channel_id}
                onChange={(e) =>
                  setSquadForm((f) => ({ ...f, slack_channel_id: e.target.value }))
                }
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Monthly Budget (USD)</span>
              <input
                type="number"
                min="1"
                step="1"
                className="pvs-input w-full px-3 py-2"
                value={squadForm.monthly_budget_usd}
                onChange={(e) =>
                  setSquadForm((f) => ({
                    ...f,
                    monthly_budget_usd: e.target.value,
                  }))
                }
                required
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Daily Budget (USD)</span>
              <input
                type="number"
                min="1"
                step="1"
                className="pvs-input w-full px-3 py-2"
                value={squadForm.daily_budget_usd}
                onChange={(e) =>
                  setSquadForm((f) => ({
                    ...f,
                    daily_budget_usd: e.target.value,
                  }))
                }
                required
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300">Soft Alert Ratio (0.1–0.99)</span>
              <input
                type="number"
                min="0.1"
                max="0.99"
                step="0.05"
                className="pvs-input w-full px-3 py-2"
                value={squadForm.soft_alert_pct}
                onChange={(e) =>
                  setSquadForm((f) => ({ ...f, soft_alert_pct: e.target.value }))
                }
                required
              />
            </label>
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={savingSquad}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              {savingSquad ? "Saving Squad..." : "Save Squad"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
