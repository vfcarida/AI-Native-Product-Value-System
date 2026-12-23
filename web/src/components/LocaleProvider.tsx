"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { PORTAL_MESSAGES, type PortalLocale, type TranslationKey } from "@/lib/i18n/messages";

export type { PortalLocale, TranslationKey };

interface LocaleContextValue {
  locale: PortalLocale;
  setLocale: (loc: PortalLocale) => void;
  toggleLocale: () => void;
  t: (key: TranslationKey | (string & {}), fallback?: string) => string;
}

const LocaleContext = createContext<LocaleContextValue>({
  locale: "pt-BR",
  setLocale: () => {},
  toggleLocale: () => {},
  t: (key, fallback) =>
    fallback ?? (PORTAL_MESSAGES["pt-BR"] as Record<string, string>)[key] ?? key,
});

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<PortalLocale>("pt-BR");

  useEffect(() => {
    const saved = window.localStorage.getItem("pvs-locale");
    if (saved === "pt-BR" || saved === "en") {
      setLocaleState(saved);
      document.documentElement.lang = saved;
    } else {
      document.documentElement.lang = "pt-BR";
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
    (key: TranslationKey | (string & {}), fallback?: string) => {
      const activeTable = PORTAL_MESSAGES[locale] as Record<string, string>;
      const defaultTable = PORTAL_MESSAGES["pt-BR"] as Record<string, string>;
      return activeTable[key] ?? defaultTable[key] ?? fallback ?? key;
    },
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
