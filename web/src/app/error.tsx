"use client";

import React from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";

export default function PortalErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="pvs-card max-w-xl mx-auto my-12 p-6 space-y-4">
      <div className="flex items-center gap-2.5 text-rose-400">
        <AlertTriangle className="h-5 w-5" aria-hidden="true" />
        <h2 className="text-base font-semibold">Unexpected Portal Error</h2>
      </div>
      <p className="text-xs text-slate-400 leading-relaxed">
        {error.message || "An unexpected error occurred while rendering this view."}
      </p>
      <button
        type="button"
        onClick={reset}
        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
      >
        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        Retry View
      </button>
    </div>
  );
}
