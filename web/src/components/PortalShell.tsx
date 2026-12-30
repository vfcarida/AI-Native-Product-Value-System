"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  Award,
  Bell,
  Boxes,
  Brain,
  CheckSquare,
  ChevronRight,
  Compass,
  Cpu,
  DollarSign,
  Eye,
  FileText,
  Flag,
  FlaskConical,
  FolderGit2,
  GitFork,
  GitPullRequest,
  Globe,
  Kanban,
  KeyRound,
  LayoutDashboard,
  LayoutGrid,
  LogOut,
  Menu,
  Moon,
  Package,
  PlayCircle,
  Plug,
  Rocket,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Sun,
  TrendingUp,
  Users,
  X,
  Zap,
} from "lucide-react";
import { CopilotDrawer } from "@/components/CopilotDrawer";
import { useLocale, type TranslationKey } from "@/components/LocaleProvider";
import { SpotlightModal } from "@/components/SpotlightModal";
import { useToast } from "@/components/ToastProvider";
import { pvsApi, subscribeIdpEvents } from "@/lib/api/client";
import type {
  InitiativeRecord,
  SessionInfoResponse,
  StreamConnectionState,
} from "@/lib/api/types";

type PersonaFocus = "all" | "product" | "engineering" | "governance";

interface NavItem {
  href: string;
  labelKey: TranslationKey;
  icon: React.ComponentType<{ className?: string }>;
  group: "studio" | "discover" | "build" | "govern";
  focus: PersonaFocus[];
}

const NAV_ITEMS: NavItem[] = [
  { href: "/dashboards", labelKey: "nav.item.dashboards", icon: LayoutGrid, group: "studio", focus: ["all", "product", "engineering", "governance"] },
  { href: "/studio", labelKey: "nav.item.studio", icon: Sparkles, group: "studio", focus: ["all", "product", "engineering", "governance"] },
  { href: "/software-catalog", labelKey: "nav.item.software_catalog", icon: Boxes, group: "discover", focus: ["all", "engineering", "governance"] },
  { href: "/blueprints", labelKey: "nav.item.blueprints", icon: GitFork, group: "discover", focus: ["all", "engineering", "governance"] },
  { href: "/scorecards", labelKey: "nav.item.scorecards", icon: Award, group: "govern", focus: ["all", "engineering", "governance"] },
  { href: "/self-service", labelKey: "nav.item.self_service", icon: Zap, group: "build", focus: ["all", "product", "engineering"] },
  { href: "/automations", labelKey: "nav.item.automations", icon: Cpu, group: "build", focus: ["all", "engineering"] },
  { href: "/integrations", labelKey: "nav.item.integrations", icon: Plug, group: "discover", focus: ["all", "engineering", "governance"] },
  { href: "/discovery", labelKey: "nav.item.discovery", icon: Compass, group: "discover", focus: ["all", "product"] },
  { href: "/simulations", labelKey: "nav.item.simulations", icon: Users, group: "discover", focus: ["all", "product"] },
  { href: "/experiments", labelKey: "nav.item.experiments", icon: FlaskConical, group: "discover", focus: ["all", "product", "engineering"] },
  { href: "/memory", labelKey: "nav.item.memory", icon: Brain, group: "discover", focus: ["all", "product", "engineering"] },
  { href: "/specs", labelKey: "nav.item.specs", icon: FileText, group: "build", focus: ["all", "product", "engineering"] },
  { href: "/board", labelKey: "nav.item.board", icon: Kanban, group: "build", focus: ["all", "product", "engineering"] },
  { href: "/missions", labelKey: "nav.item.missions", icon: Rocket, group: "build", focus: ["all", "engineering"] },
  { href: "/runs/new", labelKey: "nav.item.runs_new", icon: PlayCircle, group: "build", focus: ["all", "engineering"] },
  { href: "/approvals", labelKey: "nav.item.approvals", icon: CheckSquare, group: "build", focus: ["all", "engineering", "governance"] },
  { href: "/fabric", labelKey: "nav.item.fabric", icon: Cpu, group: "build", focus: ["all", "engineering"] },
  { href: "/registry", labelKey: "nav.item.registry", icon: Package, group: "build", focus: ["all", "engineering", "governance"] },
  { href: "/flags", labelKey: "nav.item.flags", icon: Flag, group: "build", focus: ["all", "product", "engineering"] },
  { href: "/outcomes", labelKey: "nav.item.outcomes", icon: TrendingUp, group: "govern", focus: ["all", "product", "governance"] },
  { href: "/", labelKey: "nav.item.home", icon: LayoutDashboard, group: "govern", focus: ["all", "engineering", "governance"] },
  { href: "/catalog", labelKey: "nav.item.catalog", icon: FolderGit2, group: "govern", focus: ["all", "engineering", "governance"] },
  { href: "/finops", labelKey: "nav.item.finops", icon: DollarSign, group: "govern", focus: ["all", "governance"] },
  { href: "/calibration", labelKey: "nav.item.calibration", icon: Scale, group: "govern", focus: ["all", "engineering", "governance"] },
  { href: "/pr-governance", labelKey: "nav.item.pr_governance", icon: GitPullRequest, group: "govern", focus: ["all", "engineering", "governance"] },
  { href: "/governance", labelKey: "nav.item.governance", icon: ShieldCheck, group: "govern", focus: ["all", "governance"] },
];

interface PortalSessionContextValue {
  session: SessionInfoResponse | null;
  sessionVersion: number;
  refreshSession: () => Promise<void>;
  openLoginModal: () => void;
  initiatives: InitiativeRecord[];
  activeInitiativeId: string | null;
  setActiveInitiativeId: (id: string | null) => void;
  refreshInitiatives: () => Promise<void>;
  openCopilot: (initialPrompt?: string) => void;
}

const PortalSessionContext = createContext<PortalSessionContextValue>({
  session: null,
  sessionVersion: 0,
  refreshSession: async () => {},
  openLoginModal: () => {},
  initiatives: [],
  activeInitiativeId: null,
  setActiveInitiativeId: () => {},
  refreshInitiatives: async () => {},
  openCopilot: () => {},
});

export function usePortalSession() {
  return useContext(PortalSessionContext);
}

type HealthState = "checking" | "ready" | "degraded" | "offline";

export function PortalShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { pushToast } = useToast();
  const { locale, toggleLocale, t } = useLocale();

  const isEmbedded = searchParams.get("embed") === "true";
  const urlTheme = searchParams.get("theme");

  const [session, setSession] = useState<SessionInfoResponse | null>(null);
  const [sessionVersion, setSessionVersion] = useState(0);
  const [health, setHealth] = useState<HealthState>("checking");
  const [pendingApprovals, setPendingApprovals] = useState<number>(0);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [personaFocus, setPersonaFocus] = useState<PersonaFocus>("all");
  const [initiatives, setInitiatives] = useState<InitiativeRecord[]>([]);
  const [activeInitiativeId, setActiveInitiativeId] = useState<string | null>(null);
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [copilotInitialPrompt, setCopilotInitialPrompt] = useState<string | null>(null);
  const [spotlightOpen, setSpotlightOpen] = useState(false);
  const [viewAsPersona, setViewAsPersona] = useState<string>("");
  const [idpStreamState, setIdpStreamState] = useState<StreamConnectionState>("closed");
  const [refreshingOidc, setRefreshingOidc] = useState(false);

  const [showDevModal, setShowDevModal] = useState(false);
  const [submittingAuth, setSubmittingAuth] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [devForm, setDevForm] = useState({
    userId: "tech-lead-1",
    email: "tech-lead-1@internal.corp",
    squadId: "payments-core",
    role: "platform_admin",
    apiKey: "",
  });

  // Sync theme with query param or localStorage
  useEffect(() => {
    const saved =
      urlTheme === "light" || urlTheme === "dark"
        ? urlTheme
        : ((window.localStorage.getItem("pvs-theme") as "dark" | "light" | null) ??
          "dark");
    setTheme(saved);
    document.documentElement.setAttribute("data-theme", saved);
  }, [urlTheme]);

  // Live tenant-scoped IDP SSE stream when authenticated
  useEffect(() => {
    if (!session?.authenticated || typeof EventSource === "undefined") {
      setIdpStreamState("closed");
      return;
    }
    const stop = subscribeIdpEvents(
      (ev) => {
        if (ev.event_type === "campaign.sla_alert") {
          pushToast(
            "warning",
            "Campaign SLA Alert",
            String(ev.payload.title ?? "Campanha fora do SLA")
          );
        } else if (ev.event_type === "automation.triggered") {
          pushToast(
            "info",
            "Automação executada em tempo real",
            String(ev.payload.title ?? "Automação IDP")
          );
        }
      },
      (status) => setIdpStreamState(status)
    );
    return stop;
  }, [session?.authenticated, pushToast]);

  async function handleRefreshOidc() {
    setRefreshingOidc(true);
    try {
      await pvsApi.refreshOidcSession();
      const updated = await pvsApi.getSession();
      setSession(updated);
      setSessionVersion((v) => v + 1);
      pushToast("success", "Sessão OIDC renovada", "Token HttpOnly rotacionado com sucesso.");
    } catch (err) {
      pushToast(
        "error",
        "Falha ao renovar sessão OIDC",
        err instanceof Error ? err.message : "Erro ao renovar token."
      );
    } finally {
      setRefreshingOidc(false);
    }
  }

  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    window.localStorage.setItem("pvs-theme", next);
  }

  const refreshSession = useCallback(async () => {
    try {
      const res = await pvsApi.getSession();
      setSession(res);
    } catch {
      // keep UI usable if session probe fails
    }
  }, []);

  const probeHealthAndQueue = useCallback(async () => {
    try {
      const h = await pvsApi.getHealthReady();
      setHealth(h.status === "ready" ? "ready" : "degraded");
    } catch {
      setHealth("offline");
    }
    try {
      const q = await pvsApi.listRuns({ status: "waiting_approval", limit: 50 });
      setPendingApprovals(q.count);
    } catch {
      // unauthenticated or offline
    }
  }, []);

  const refreshInitiatives = useCallback(async () => {
    try {
      const res = await pvsApi.listInitiatives();
      setInitiatives(res.initiatives);
      setActiveInitiativeId((prev) => prev ?? res.initiatives[0]?.initiative_id ?? null);
    } catch {
      // unauthenticated or offline
    }
  }, []);

  useEffect(() => {
    void refreshSession();
    void probeHealthAndQueue();
    void refreshInitiatives();
  }, [refreshSession, probeHealthAndQueue, refreshInitiatives, sessionVersion]);

  // Close mobile drawer on route change
  useEffect(() => {
    setMobileMenuOpen(false);
  }, [pathname]);

  // Keyboard shortcuts: Escape closes overlays, Cmd/Ctrl+K toggles Co-Pilot, Cmd/Ctrl+P Spotlight
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setShowDevModal(false);
        setMobileMenuOpen(false);
        setCopilotOpen(false);
        setSpotlightOpen(false);
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCopilotOpen((v) => !v);
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "p") {
        e.preventDefault();
        setSpotlightOpen((v) => !v);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  async function handleDevLogin(e: React.FormEvent) {
    e.preventDefault();
    setSubmittingAuth(true);
    setAuthError(null);
    try {
      const res = await pvsApi.devLogin(devForm);
      setSession(res);
      setShowDevModal(false);
      setSessionVersion((v) => v + 1);
      router.refresh();
      pushToast(
        "success",
        "Local Dev Session started",
        `Signed in as ${devForm.userId} (${devForm.role}) in squad ${devForm.squadId}.`
      );
    } catch (err) {
      setAuthError(
        err instanceof Error ? err.message : "Failed to start local session"
      );
    } finally {
      setSubmittingAuth(false);
    }
  }

  async function handleLogout() {
    try {
      await pvsApi.logout();
      setSession((prev) =>
        prev ? { ...prev, authenticated: false, user: null } : null
      );
      setSessionVersion((v) => v + 1);
      router.refresh();
      pushToast("info", "Signed out", "Session cookie cleared.");
    } catch (err) {
      pushToast(
        "error",
        "Sign out failed",
        err instanceof Error ? err.message : "Could not clear session."
      );
    }
  }

  const healthMeta: Record<HealthState, { dot: string; label: string }> = {
    checking: { dot: "bg-slate-400", label: "Checking API" },
    ready: { dot: "bg-emerald-400", label: "Control Plane Ready" },
    degraded: { dot: "bg-amber-400", label: "Control Plane Degraded" },
    offline: { dot: "bg-rose-400", label: "Control Plane Offline" },
  };

  function navHref(base: string): string {
    if (!isEmbedded) return base;
    const qs = new URLSearchParams({ embed: "true" });
    if (urlTheme) qs.set("theme", urlTheme);
    return `${base}?${qs.toString()}`;
  }

  const openCopilot = useCallback((initialPrompt?: string) => {
    if (initialPrompt) {
      setCopilotInitialPrompt(initialPrompt);
    }
    setCopilotOpen(true);
  }, []);

  const activeInitiative =
    initiatives.find((i) => i.initiative_id === activeInitiativeId) ?? null;

  const visibleNavItems = NAV_ITEMS.filter((item) => item.focus.includes(personaFocus));

  const contextValue: PortalSessionContextValue = {
    session,
    sessionVersion,
    refreshSession,
    openLoginModal: () => setShowDevModal(true),
    initiatives,
    activeInitiativeId,
    setActiveInitiativeId,
    refreshInitiatives,
    openCopilot,
  };

  if (isEmbedded) {
    return (
      <PortalSessionContext.Provider value={contextValue}>
        <div className="min-h-screen flex flex-col" data-embed-mode="backstage">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--pvs-border)] bg-[var(--pvs-surface)] px-4 py-2">
            <nav
              className="flex flex-wrap items-center gap-1"
              aria-label="Embedded Navigation"
            >
              {NAV_ITEMS.map((item) => {
                const isActive =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={navHref(item.href)}
                    aria-current={isActive ? "page" : undefined}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                      isActive
                        ? "bg-indigo-500/20 text-indigo-300 border border-indigo-500/30"
                        : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {t(item.labelKey)}
                  </Link>
                );
              })}
            </nav>
            <div className="flex items-center gap-2 text-[11px] text-slate-400">
              <span className={`h-2 w-2 rounded-full ${healthMeta[health].dot}`} />
              <span>{session?.user?.squadId ?? "unauthenticated"}</span>
            </div>
          </div>
          <main id="main-content" className="flex-1 p-4 md:p-6">
            {children}
          </main>
        </div>
      </PortalSessionContext.Provider>
    );
  }

  return (
    <PortalSessionContext.Provider value={contextValue}>
      <a
        href="#main-content"
        data-testid="skip-to-main-link"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-indigo-600 focus:px-3 focus:py-1.5 focus:text-xs focus:font-semibold focus:text-white"
      >
        {t("header.skip_to_main")}
      </a>

      <div className="min-h-screen flex flex-col md:flex-row">
        {/* Compact Mobile Top Header */}
        <header className="md:hidden sticky top-0 z-30 flex items-center justify-between border-b border-[var(--pvs-border)] bg-[var(--pvs-surface)] px-4 py-3">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-indigo-400" aria-hidden="true" />
            <span className="text-sm font-bold text-white">PVS Platform</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="rounded-md border border-[var(--pvs-border)] p-1.5 text-slate-300"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
            <button
              type="button"
              data-testid="mobile-menu-toggle-btn"
              onClick={() => setMobileMenuOpen((v) => !v)}
              aria-expanded={mobileMenuOpen}
              aria-controls="portal-sidebar"
              aria-label={t("header.mobile_menu")}
              className="rounded-md border border-[var(--pvs-border)] p-1.5 text-slate-200"
            >
              {mobileMenuOpen ? (
                <X className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Menu className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </header>

        {/* Mobile Backdrop */}
        {mobileMenuOpen && (
          <div
            aria-hidden="true"
            onClick={() => setMobileMenuOpen(false)}
            className="fixed inset-0 z-30 bg-black/60 md:hidden"
          />
        )}

        {/* Sidebar (Sticky on desktop, slide-over drawer on mobile) */}
        <aside
          id="portal-sidebar"
          className={`${
            mobileMenuOpen ? "translate-x-0" : "-translate-x-full"
          } md:translate-x-0 fixed md:sticky top-0 left-0 z-40 h-screen w-64 shrink-0 border-r border-[var(--pvs-border)] bg-[var(--pvs-surface)] flex flex-col justify-between transition-transform duration-150`}
        >
          <div className="overflow-y-auto">
            <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--pvs-border)]">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500/20 border border-indigo-400/40">
                  <Activity className="h-5 w-5 text-indigo-300" aria-hidden="true" />
                </div>
                <div>
                  <div className="text-sm font-bold tracking-tight text-white">
                    PVS Platform
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Agentic Product &amp; IDP v6.4
                  </div>
                </div>
              </div>
              <div className="hidden md:flex items-center gap-1">
                <button
                  type="button"
                  data-testid="locale-toggle-btn"
                  onClick={toggleLocale}
                  aria-label="Toggle language PT-BR / EN"
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--pvs-border)] px-1.5 py-1 text-[10px] font-mono font-semibold text-slate-300 hover:bg-slate-800/60"
                >
                  <Globe className="h-3 w-3" aria-hidden="true" />
                  {locale === "pt-BR" ? "PT-BR" : "EN"}
                </button>
                <button
                  type="button"
                  data-testid="theme-toggle-btn"
                  onClick={toggleTheme}
                  aria-label={theme === "dark" ? t("header.theme_light") : t("header.theme_dark")}
                  className="inline-flex rounded-md border border-[var(--pvs-border)] p-1.5 text-slate-300 hover:bg-slate-800/60"
                >
                  {theme === "dark" ? (
                    <Sun className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <Moon className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                </button>
              </div>
            </div>

            {/* Perspective Filter, Spotlight & Quick Co-Pilot Buttons */}
            <div className="px-3 pt-3 space-y-2">
              <button
                type="button"
                onClick={() => setSpotlightOpen(true)}
                data-testid="open-spotlight-button"
                className="w-full inline-flex items-center justify-between rounded-lg border border-slate-700/80 bg-slate-900/70 px-3 py-1.5 text-xs text-slate-300 hover:border-indigo-400/50 hover:text-white transition-colors"
              >
                <span className="flex items-center gap-2">
                  <Search className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                  Spotlight Search
                </span>
                <kbd className="rounded bg-slate-950 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                  ⌘P
                </kbd>
              </button>
              <button
                type="button"
                onClick={() => openCopilot()}
                data-testid="open-copilot-button"
                className="w-full inline-flex items-center justify-between rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25 transition-colors"
              >
                <span className="flex items-center gap-2">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-300" aria-hidden="true" />
                  {t("header.copilot", "AI Co-Pilot")}
                </span>
                <kbd className="rounded bg-slate-900/80 px-1.5 py-0.5 text-[10px] font-mono text-slate-400">
                  ⌘K
                </kbd>
              </button>

              <div className="grid grid-cols-4 gap-1 rounded-lg bg-slate-900/70 p-1 text-[10px]">
                {(
                  [
                    ["all", "All"],
                    ["product", "PM/UX"],
                    ["engineering", "Eng"],
                    ["governance", "Gov"],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setPersonaFocus(key)}
                    className={`rounded py-1 font-medium transition-colors ${
                      personaFocus === key
                        ? "bg-indigo-600 text-white"
                        : "text-slate-400 hover:text-white"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {initiatives.length > 0 && (
                <select
                  aria-label="Active Product Initiative"
                  value={activeInitiativeId ?? ""}
                  onChange={(e) => setActiveInitiativeId(e.target.value || null)}
                  className="pvs-input w-full px-2.5 py-1.5 text-[11px] truncate"
                >
                  {initiatives.map((init) => (
                    <option key={init.initiative_id} value={init.initiative_id}>
                      {init.product_name}: {init.title}
                    </option>
                  ))}
                </select>
              )}
            </div>

            <nav className="p-3 space-y-1" aria-label="Primary Navigation">
              {visibleNavItems.map((item) => {
                const Icon = item.icon;
                const isActive =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    aria-current={isActive ? "page" : undefined}
                    className={`flex items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-indigo-500/20 text-indigo-200 border border-indigo-500/30"
                        : "text-slate-300 hover:bg-slate-800/60 hover:text-white"
                    }`}
                  >
                    <span className="flex items-center gap-2.5">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                      {t(item.labelKey)}
                    </span>
                    {item.href === "/approvals" && pendingApprovals > 0 && (
                      <span
                        data-testid="pending-approvals-badge"
                        className="rounded-full bg-amber-500/20 border border-amber-500/40 px-2 py-0.5 text-[10px] font-semibold text-amber-200"
                      >
                        {pendingApprovals}
                      </span>
                    )}
                  </Link>
                );
              })}
            </nav>
          </div>

          {/* Health Pill + Auth Session Footer */}
          <div className="p-4 border-t border-[var(--pvs-border)] space-y-3">
            <div
              data-testid="control-plane-health"
              className="flex items-center gap-2 rounded-md border border-slate-800 bg-slate-900/60 px-2.5 py-1.5 text-[11px] text-slate-300"
            >
              <span
                className={`h-2 w-2 rounded-full ${healthMeta[health].dot}`}
                aria-hidden="true"
              />
              <span className="truncate">{healthMeta[health].label}</span>
            </div>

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
                {session.user.authMode === "oidc" && (
                  <button
                    type="button"
                    data-testid="oidc-refresh-btn"
                    disabled={refreshingOidc}
                    onClick={() => void handleRefreshOidc()}
                    className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-50"
                  >
                    <Activity className="h-3.5 w-3.5" aria-hidden="true" />
                    {refreshingOidc ? "Refreshing SSO..." : "Refresh SSO Token"}
                  </button>
                )}
                <button
                  type="button"
                  data-testid="sign-out-btn"
                  onClick={handleLogout}
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                  Sign Out
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                {session?.oidc_configured && (
                  <a
                    href="/api/auth/login"
                    data-testid="oidc-sso-login-btn"
                    className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
                  >
                    <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                    Sign in with Enterprise SSO
                  </a>
                )}
                {(session?.dev_login_allowed ?? true) && (
                  <button
                    type="button"
                    onClick={() => setShowDevModal(true)}
                    className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25"
                  >
                    <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                    Local Dev Session
                  </button>
                )}
              </div>
            )}
          </div>
        </aside>

        {/* Main Column: Top Context Bar (Breadcrumbs, View-As Persona, Inbox) + Main Content */}
        <div className="flex-1 min-w-0 flex flex-col">
          {viewAsPersona && (
            <div className="bg-indigo-600 px-5 py-1.5 text-xs text-white flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-medium">
                <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                Viewing Platform as <strong>{viewAsPersona}</strong>
              </span>
              <button
                type="button"
                onClick={() => {
                  setViewAsPersona("");
                  setPersonaFocus("all");
                }}
                className="rounded bg-white/15 px-2 py-0.5 text-[11px] font-semibold hover:bg-white/25"
              >
                Stop viewing as persona
              </button>
            </div>
          )}

          <div className="hidden md:flex items-center justify-between gap-4 border-b border-[var(--pvs-border)] bg-[var(--pvs-surface)]/80 px-6 py-2.5 text-xs">
            <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-slate-400 min-w-0">
              <Link href="/dashboards" className="hover:text-white">
                Platform
              </Link>
              {pathname
                .split("/")
                .filter(Boolean)
                .map((seg, idx, arr) => {
                  const href = "/" + arr.slice(0, idx + 1).join("/");
                  const isLast = idx === arr.length - 1;
                  return (
                    <React.Fragment key={href}>
                      <ChevronRight className="h-3.5 w-3.5 text-slate-600 shrink-0" aria-hidden="true" />
                      {isLast ? (
                        <span className="font-medium text-slate-100 truncate">
                          {decodeURIComponent(seg)}
                        </span>
                      ) : (
                        <Link href={href} className="hover:text-white truncate">
                          {decodeURIComponent(seg)}
                        </Link>
                      )}
                    </React.Fragment>
                  );
                })}
            </nav>

            <div className="flex items-center gap-2 shrink-0">
              {session?.authenticated && (
                <span
                  data-testid="idp-live-stream-pill"
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-mono ${
                    idpStreamState === "live"
                      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                      : "border-slate-700 bg-slate-900/70 text-slate-400"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      idpStreamState === "live" ? "bg-emerald-400 animate-pulse" : "bg-slate-500"
                    }`}
                    aria-hidden="true"
                  />
                  SSE: {idpStreamState}
                </span>
              )}
              <select
                aria-label="View Platform as persona"
                value={viewAsPersona}
                onChange={(e) => {
                  const val = e.target.value;
                  setViewAsPersona(val);
                  if (val === "Product Manager") setPersonaFocus("product");
                  else if (val === "Staff Engineer") setPersonaFocus("engineering");
                  else if (val === "Platform / Leadership") setPersonaFocus("governance");
                  else setPersonaFocus("all");
                }}
                className="pvs-input px-2 py-1 text-[11px]"
              >
                <option value="">View as: Current User</option>
                <option value="Product Manager">View as: Product Manager</option>
                <option value="Staff Engineer">View as: Staff Engineer</option>
                <option value="Platform / Leadership">View as: Platform / Leadership</option>
              </select>
              <Link
                href="/dashboards"
                aria-label="My Work Inbox"
                className="relative inline-flex items-center gap-1.5 rounded-lg border border-slate-700/80 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
              >
                <Bell className="h-3.5 w-3.5 text-amber-300" aria-hidden="true" />
                My Inbox
                {pendingApprovals > 0 && (
                  <span className="rounded-full bg-amber-500/25 px-1.5 text-[10px] font-bold text-amber-200">
                    {pendingApprovals}
                  </span>
                )}
              </Link>
            </div>
          </div>

          <main
            id="main-content"
            tabIndex={-1}
            className="flex-1 min-w-0 p-5 md:p-8 max-w-7xl mx-auto w-full focus:outline-none"
          >
            {children}
          </main>
        </div>

        <SpotlightModal
          open={spotlightOpen}
          onClose={() => setSpotlightOpen(false)}
        />

        <CopilotDrawer
          open={copilotOpen}
          onClose={() => setCopilotOpen(false)}
          activeRoute={pathname}
          initiativeId={activeInitiativeId}
          initiativeTitle={activeInitiative?.title ?? null}
          initialPrompt={copilotInitialPrompt}
          onConsumeInitialPrompt={() => setCopilotInitialPrompt(null)}
        />

        {/* Accessible Local Dev Login Modal */}
        {showDevModal && (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
            onClick={(e) => {
              if (e.target === e.currentTarget) setShowDevModal(false);
            }}
          >
            <form
              role="dialog"
              aria-modal="true"
              aria-labelledby="dev-login-modal-title"
              onSubmit={handleDevLogin}
              className="pvs-card w-full max-w-md p-6 space-y-4"
            >
              <div className="flex items-center justify-between">
                <h2
                  id="dev-login-modal-title"
                  className="text-base font-semibold text-white"
                >
                  Local Developer Session (BFF Cookie)
                </h2>
                <button
                  type="button"
                  onClick={() => setShowDevModal(false)}
                  aria-label="Close modal"
                  className="rounded p-1 text-slate-400 hover:text-white"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
              <p className="text-xs text-slate-400">
                Signs an HttpOnly session cookie for local Control Plane testing.
                In EKS production, disable via <code>PVS_ALLOW_DEV_LOGIN=false</code>.
              </p>

              {authError && (
                <div
                  role="alert"
                  className="rounded-md border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-200"
                >
                  {authError}
                </div>
              )}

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
                  <span className="text-slate-300">Email</span>
                  <input
                    type="email"
                    className="pvs-input w-full px-3 py-2"
                    value={devForm.email}
                    onChange={(e) =>
                      setDevForm((f) => ({ ...f, email: e.target.value }))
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
                    Control Plane API Key (optional, stored server-side only)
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
                  disabled={submittingAuth}
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {submittingAuth ? "Starting..." : "Start Session"}
                </button>
              </div>
            </form>
          </div>
        )}
      </div>
    </PortalSessionContext.Provider>
  );
}
