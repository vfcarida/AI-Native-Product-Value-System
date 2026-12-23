"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, Lock, PlayCircle } from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { TierBadge } from "@/components/StatusBadges";
import { useToast } from "@/components/ToastProvider";
import { PvsApiError, pvsApi } from "@/lib/api/client";
import type { RepositoryRecord } from "@/lib/api/types";

export default function RunLauncherPage() {
  const { t } = useLocale();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const preselectedRepo = searchParams.get("repo_id") || "";

  const [repos, setRepos] = useState<RepositoryRecord[]>([]);
  const [repoId, setRepoId] = useState(preselectedRepo);
  const [problemId, setProblemId] = useState("");
  const [jiraKey, setJiraKey] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [requireApproval, setRequireApproval] = useState(true);
  const [executeAsync, setExecuteAsync] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ status?: number; message: string } | null>(
    null
  );

  useEffect(() => {
    pvsApi
      .listRepositories()
      .then((res) => {
        setRepos(res.repositories);
        if (
          preselectedRepo &&
          res.repositories.some((r) => r.repo_id === preselectedRepo)
        ) {
          setRepoId(preselectedRepo);
        } else if (!preselectedRepo && res.repositories[0]) {
          setRepoId(res.repositories[0].repo_id);
        }
      })
      .catch(() => {
        // Optional when squad has no registered repositories yet
      });
  }, [preselectedRepo, sessionVersion]);

  const selectedRepo = repos.find((r) => r.repo_id === repoId);
  const isTier1 = selectedRepo?.tier === "tier-1";
  const effectiveRequireApproval = isTier1 ? true : requireApproval;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const created = await pvsApi.createRun({
        problem_id: problemId.trim(),
        title: title.trim(),
        description: description.trim(),
        require_human_approval: effectiveRequireApproval,
        execute_async: executeAsync,
        repo_id: repoId || undefined,
        jira_issue_key: jiraKey.trim() || undefined,
      });
      pushToast(
        "success",
        "Value Stream Run started",
        `Tracking ${created.run_id} over live SSE.`
      );
      router.push(`/runs/${created.run_id}`);
    } catch (err) {
      if (err instanceof PvsApiError) {
        setError({ status: err.status, message: err.detail });
      } else {
        setError({
          message: err instanceof Error ? err.message : "Failed to start run",
        });
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="max-w-3xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-white" data-testid="page-heading">{t("page.run_new.title")}</h1>
        <p className="text-sm text-slate-400">
          Start a durable AI-assisted delivery run (Discovery → Specification →
          4-Perspective Review → HITL Gate → Sandboxed Build & Draft PR).
        </p>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/15 p-4 text-xs text-rose-200 space-y-2"
        >
          <div className="flex items-center gap-2 font-semibold">
            <AlertTriangle className="h-4 w-4" aria-hidden="true" />
            {error.status === 402
              ? "Squad FinOps Hard Cap Reached (HTTP 402)"
              : "Could not launch run"}
          </div>
          <p>{error.message}</p>
          {error.status === 402 && (
            <Link
              href="/finops"
              className="inline-block font-semibold text-indigo-300 underline"
            >
              Request or grant a Platform Admin FinOps override →
            </Link>
          )}
        </div>
      )}

      <form onSubmit={handleSubmit} className="pvs-card p-6 space-y-5">
        {/* Repository Selection */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label
              htmlFor="target-repo-select"
              className="block text-xs font-medium text-slate-300"
            >
              Target Repository (Governance Tier & HITL Policy)
            </label>
            <Link
              href="/catalog"
              className="text-[11px] text-indigo-300 hover:underline"
            >
              Manage Squad & Repos →
            </Link>
          </div>
          <select
            id="target-repo-select"
            className="pvs-input w-full px-3 py-2.5 text-sm"
            value={repoId}
            onChange={(e) => setRepoId(e.target.value)}
          >
            <option value="">-- No repository attached (default policy) --</option>
            {repos.map((repo) => (
              <option key={repo.repo_id} value={repo.repo_id}>
                {repo.github_full_name} ({repo.tier})
              </option>
            ))}
          </select>
          {selectedRepo && (
            <div className="mt-2 flex flex-wrap items-center gap-3 rounded-lg border border-slate-800 bg-slate-900/70 p-3 text-xs">
              <TierBadge tier={selectedRepo.tier} />
              <span className="text-slate-300">
                Required approvals:{" "}
                <strong>{selectedRepo.required_approvals}</strong> (
                {selectedRepo.required_roles.join(" + ")})
              </span>
              <span className="font-mono text-slate-400">
                sandbox: {selectedRepo.sandbox_image}
              </span>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <label className="block space-y-1.5 text-xs">
            <span className="font-medium text-slate-300">Problem ID *</span>
            <input
              className="pvs-input w-full px-3 py-2 text-sm"
              value={problemId}
              onChange={(e) => setProblemId(e.target.value)}
              placeholder="e.g. PROB-204 or PAY-1420"
              required
            />
          </label>
          <label className="block space-y-1.5 text-xs">
            <span className="font-medium text-slate-300">
              Jira Issue Key (optional)
            </span>
            <input
              className="pvs-input w-full px-3 py-2 text-sm"
              value={jiraKey}
              onChange={(e) => setJiraKey(e.target.value)}
              placeholder="PAY-1420"
            />
          </label>
        </div>

        <label className="block space-y-1.5 text-xs">
          <span className="font-medium text-slate-300">Problem Title *</span>
          <input
            className="pvs-input w-full px-3 py-2 text-sm"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Add idempotency key validation to settlement webhook"
            required
          />
        </label>

        <label className="block space-y-1.5 text-xs">
          <span className="font-medium text-slate-300">
            Problem Context & Acceptance Criteria
          </span>
          <textarea
            rows={5}
            className="pvs-input w-full px-3 py-2 text-sm"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Describe business value, constraints, latency SLOs, and security invariants..."
          />
        </label>

        <div className="flex flex-col gap-3 pt-1 text-xs text-slate-300">
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={effectiveRequireApproval}
              disabled={isTier1}
              onChange={(e) => setRequireApproval(e.target.checked)}
              className="rounded border-slate-600"
            />
            <span className="flex items-center gap-1.5">
              Enforce HITL Decision Gate
              {isTier1 && (
                <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] text-rose-200">
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  Locked by Tier-1 policy
                </span>
              )}
            </span>
          </label>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={executeAsync}
              onChange={(e) => setExecuteAsync(e.target.checked)}
              className="rounded border-slate-600"
            />
            Execute via Durable Worker / Temporal Workflow Engine
          </label>
        </div>

        <div className="flex justify-end gap-3 pt-2">
          <Link
            href="/"
            className="rounded-lg border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
          >
            Cancel
          </Link>
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <PlayCircle className="h-4 w-4" aria-hidden="true" />
            {submitting ? "Starting Run..." : "Launch Value Stream Run"}
          </button>
        </div>
      </form>
    </div>
  );
}
