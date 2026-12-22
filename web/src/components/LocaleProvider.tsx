"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";

export type PortalLocale = "pt-BR" | "en";

const TRANSLATIONS: Record<PortalLocale, Record<string, string>> = {
  "pt-BR": {
    "nav.group.studio": "Estúdio",
    "nav.group.discover": "Descoberta & Catálogo",
    "nav.group.build": "Fábrica & Entrega",
    "nav.group.govern": "Governança & Valor",
    "header.search": "Buscar...",
    "header.copilot": "Copiloto IA",
    "header.signin": "Entrar",
    "header.signout": "Sair",
    "header.locale_label": "PT-BR",
    "fabric.retro.title": "Outermost Memory Loop — Retrospective & AGENTS.md Rule Compiler",
    "fabric.retro.run": "Compilar Regras Empíricas",
    "fabric.sre.title": "Agente Autônomo CVE & Incidentes SRE (HITL + Flagger Rollback)",
    "fabric.sre.cve_btn": "Simular Patch CVE Crítico",
    "fabric.sre.slo_btn": "Simular Incidente SLO Burn-Rate",
    "fabric.harness.title": "Federação Multi-Harness BYO Agent (pvs exec & Local↔Cloud Handoff)",
    "fabric.harness.run": "Executar pvs exec Governado",
  },
  en: {
    "nav.group.studio": "Studio",
    "nav.group.discover": "Discovery & Catalog",
    "nav.group.build": "Factory & Delivery",
    "nav.group.govern": "Governance & Value",
    "header.search": "Search...",
    "header.copilot": "AI Co-Pilot",
    "header.signin": "Sign In",
    "header.signout": "Sign Out",
    "header.locale_label": "EN",
    "fabric.retro.title": "Outermost Memory Loop — Retrospective & AGENTS.md Rule Compiler",
    "fabric.retro.run": "Compile Empirical Rules",
    "fabric.sre.title": "Autonomous CVE Remediation & Reliability SRE Agent (HITL + Rollback)",
    "fabric.sre.cve_btn": "Trigger Critical CVE Patch",
    "fabric.sre.slo_btn": "Trigger SLO Burn-Rate Incident",
    "fabric.harness.title": "Multi-Harness BYO Agent Federation (pvs exec & Local↔Cloud Handoff)",
    "fabric.harness.run": "Run Governed pvs exec",
  },
};

interface LocaleContextValue {
  locale: PortalLocale;
  setLocale: (loc: PortalLocale) => void;
  toggleLocale: () => void;
  t: (key: string, fallback?: string) => string;
}

const LocaleContext = createContext<LocaleContextValue>({
  locale: "pt-BR",
  setLocale: () => {},
  toggleLocale: () => {},
  t: (key, fallback) => fallback ?? TRANSLATIONS["pt-BR"][key] ?? key,
});

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<PortalLocale>("pt-BR");

  useEffect(() => {
    const saved = window.localStorage.getItem("pvs-locale");
    if (saved === "pt-BR" || saved === "en") {
      setLocaleState(saved);
      document.documentElement.lang = saved;
    }
  }, []);

  const setLocale = useCallback((next: PortalLocale) => {
    setLocaleState(next);
    window.localStorage.setItem("pvs-locale", next);
    document.documentElement.lang = next;
  }, []);

  const toggleLocale = useCallback(() => {
    setLocale(locale === "pt-BR" ? "en" : "pt-BR");
  }, [locale, setLocale]);

  const t = useCallback(
    (key: string, fallback?: string) =>
      TRANSLATIONS[locale][key] ?? TRANSLATIONS["pt-BR"][key] ?? fallback ?? key,
    [locale]
  );

  return (
    <LocaleContext.Provider value={{ locale, setLocale, toggleLocale, t }}>
      {children}
    </LocaleContext.Provider>
  );
}

export function useLocale(): LocaleContextValue {
  return useContext(LocaleContext);
}
