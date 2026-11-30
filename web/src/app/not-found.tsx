import React from "react";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";

export default function NotFoundPage() {
  return (
    <div className="pvs-card max-w-lg mx-auto my-16 p-8 text-center space-y-4">
      <div className="text-4xl font-bold text-indigo-400">404</div>
      <h1 className="text-lg font-semibold text-white">View Not Found</h1>
      <p className="text-xs text-slate-400">
        The requested engineering platform route does not exist.
      </p>
      <Link
        href="/"
        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
        Return to Squad Dashboard
      </Link>
    </div>
  );
}
