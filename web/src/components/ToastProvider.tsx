"use client";

import React, { createContext, useCallback, useContext, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";

export type ToastTone = "success" | "error" | "warning" | "info";

interface ToastItem {
  id: number;
  tone: ToastTone;
  title: string;
  description?: string;
}

interface ToastContextValue {
  pushToast: (tone: ToastTone, title: string, description?: string) => void;
}

const ToastContext = createContext<ToastContextValue>({
  pushToast: () => {},
});

let nextToastId = 1;

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback(
    (tone: ToastTone, title: string, description?: string) => {
      const id = nextToastId++;
      setToasts((prev) => [...prev.slice(-4), { id, tone, title, description }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 5000);
    },
    []
  );

  const toneStyles: Record<ToastTone, string> = {
    success: "border-emerald-500/40 bg-emerald-950/90 text-emerald-100",
    error: "border-rose-500/40 bg-rose-950/90 text-rose-100",
    warning: "border-amber-500/40 bg-amber-950/90 text-amber-100",
    info: "border-indigo-500/40 bg-indigo-950/90 text-indigo-100",
  };

  return (
    <ToastContext.Provider value={{ pushToast }}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="true"
        className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full pointer-events-none"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={`pointer-events-auto flex items-start gap-2.5 rounded-lg border px-3.5 py-3 shadow-lg backdrop-blur text-xs ${toneStyles[t.tone]}`}
          >
            {t.tone === "success" && (
              <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-400" aria-hidden="true" />
            )}
            {t.tone === "error" && (
              <XCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" aria-hidden="true" />
            )}
            {t.tone === "warning" && (
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-400" aria-hidden="true" />
            )}
            {t.tone === "info" && (
              <Info className="h-4 w-4 shrink-0 mt-0.5 text-indigo-400" aria-hidden="true" />
            )}
            <div className="flex-1 min-w-0">
              <div className="font-semibold">{t.title}</div>
              {t.description && (
                <div className="mt-0.5 opacity-85 leading-snug">
                  {t.description}
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={() => dismiss(t.id)}
              aria-label="Dismiss notification"
              className="opacity-70 hover:opacity-100 p-0.5 rounded"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
