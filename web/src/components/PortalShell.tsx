"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import {
  Activity,
  CheckSquare,
  DollarSign,
  KeyRound,
  LayoutDashboard,
  LogOut,
  PlayCircle,
  ShieldCheck,
} from "lucide-react";
import { pvsApi } from "@/lib/api/client";
import type { SessionInfoResponse } from "@/lib/api/types";

const NAV_ITEMS = [
  { href: "/", label: "Squad Dashboard", icon: LayoutDashboard },
  { href: "/runs/new", label: "Run Launcher", icon: PlayCircle },
  { href: "/approvals", label: "HITL Approvals", icon: CheckSquare },
  { href: "/finops", label: "FinOps & Budgets", icon: DollarSign },
  { href: "/governance", label: "Governance & Audit", icon: ShieldCheck },
];

export function PortalShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const isEmbedded = searchParams.get("embed") === "true";

  const [session, setSession] = useState<SessionInfoResponse | null>(null);
  const [showDevModal, setShowDevModal] = useState(false);
  const [devForm, setDevForm] = useState({
    userId: "tech-lead-1",
    email: "tech-lead@internal.corp",
    squadId: "payments-core",
    role: "platform_admin",
    apiKey: "",
  });

  useEffect(() => {
    let active = true;
    pvsApi
      .getSession()
      .then((res) => {
        if (active) setSession(res);
      })
      .catch(() => {
        // Keep shell usable even if session probe fails
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleDevLogin(e: React.FormEvent) {
    e.preventDefault();
    const res = await pvsApi.devLogin(devForm);
    setSession(res);
    setShowDevModal(false);
    window.location.reload();
  }

  async function handleLogout() {
    await pvsApi.logout();
    setSession((prev) =>
      prev ? { ...prev, authenticated: false, user: null } : null
    );
    window.location.reload();
  }

  if (isEmbedded) {
    return (
      <div className="min-h-screen p-4" data-embed-mode="backstage">
        {children}
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      {/* Sidebar */}
      <aside className="w-full md:w-64 shrink-0 border-b md:border-b-0 md:border-r border-[var(--pvs-border)] bg-[var(--pvs-surface)] flex flex-col justify-between">
        <div>
          <div className="flex items-center gap-2.5 px-5 py-4 border-b border-[var(--pvs-border)]">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500/20 border border-indigo-400/40">
              <Activity className="h-5 w-5 text-indigo-300" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-white">
                PVS Platform
              </div>
              <div className="text-[11px] text-slate-400">
                AI-Native IDP v4.0
              </div>
            </div>
          </div>

          <nav className="p-3 space-y-1" aria-label="Primary Navigation">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    isActive
                      ? "bg-indigo-500/20 text-indigo-200 border border-indigo-500/30"
                      : "text-slate-300 hover:bg-slate-800/60 hover:text-white"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        {/* Auth Session Footer */}
        <div className="p-4 border-t border-[var(--pvs-border)] space-y-2.5">
          {session?.authenticated && session.user ? (
            <div className="space-y-2">
              <div className="rounded-lg bg-slate-900/80 border border-slate-800 p-2.5 text-xs">
                <div className="font-semibold text-slate-100 truncate">
                  {session.user.name}
                </div>
                <div className="text-slate-400 truncate">
                  squad: {session.user.squadId}
                </div>
                <div className="mt-1 inline-block rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-mono text-indigo-300">
                  {session.user.role} ({session.user.authMode})
                </div>
              </div>
              <button
                type="button"
                onClick={handleLogout}
                className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </button>
            </div>
          ) : (
            <div className="space-y-2">
              {session?.oidc_configured && (
                <a
                  href="/api/auth/login"
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  Sign in with Enterprise SSO
                </a>
              )}
              {(session?.dev_login_allowed ?? true) && (
                <button
                  type="button"
                  onClick={() => setShowDevModal(true)}
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  Local Dev Session
                </button>
              )}
            </div>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 min-w-0 p-6 md:p-8 max-w-7xl mx-auto w-full">
        {children}
      </main>

      {/* Local Dev Login Modal */}
      {showDevModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <form
            onSubmit={handleDevLogin}
            className="pvs-card w-full max-w-md p-6 space-y-4"
          >
            <h2 className="text-base font-semibold text-white">
              Local Developer Session (BFF Cookie)
            </h2>
            <p className="text-xs text-slate-400">
              Signs an HttpOnly session cookie for local Control Plane testing.
              In EKS production, disable via PVS_ALLOW_DEV_LOGIN=false.
            </p>
            <div className="space-y-3 text-xs">
              <label className="block space-y-1">
                <span className="text-slate-300">User ID</span>
                <input
                  className="pvs-input w-full px-3 py-2"
                  value={devForm.userId}
                  onChange={(e) =>
                    setDevForm((f) => ({ ...f, userId: e.target.value }))
                  }
                  required
                />
              </label>
              <label className="block space-y-1">
                <span className="text-slate-300">Squad (Tenant ID)</span>
                <input
                  className="pvs-input w-full px-3 py-2"
                  value={devForm.squadId}
                  onChange={(e) =>
                    setDevForm((f) => ({ ...f, squadId: e.target.value }))
                  }
                  required
                />
              </label>
              <label className="block space-y-1">
                <span className="text-slate-300">Role</span>
                <select
                  className="pvs-input w-full px-3 py-2"
                  value={devForm.role}
                  onChange={(e) =>
                    setDevForm((f) => ({ ...f, role: e.target.value }))
                  }
                >
                  <option value="developer">developer</option>
                  <option value="approver">approver (Tech Lead)</option>
                  <option value="appsec">appsec (AppSec Reviewer)</option>
                  <option value="platform_admin">platform_admin</option>
                </select>
              </label>
              <label className="block space-y-1">
                <span className="text-slate-300">
                  Control Plane API Key (optional, stored server-side in HttpOnly cookie)
                </span>
                <input
                  type="password"
                  className="pvs-input w-full px-3 py-2"
                  value={devForm.apiKey}
                  onChange={(e) =>
                    setDevForm((f) => ({ ...f, apiKey: e.target.value }))
                  }
                  placeholder="Leave blank if PVS_API_KEY env is configured"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowDevModal(false)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
              >
                Start Session
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
