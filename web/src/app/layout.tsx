import type { Metadata } from "next";
import React, { Suspense } from "react";
import { LocaleProvider } from "@/components/LocaleProvider";
import { PortalShell } from "@/components/PortalShell";
import { ToastProvider } from "@/components/ToastProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "PVS Internal Engineering Platform",
  description:
    "AI-Native Product Value System — Internal Developer Platform Cockpit",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="pt-BR" data-theme="dark">
      <body>
        <LocaleProvider>
          <ToastProvider>
            <Suspense
              fallback={
                <div className="p-8 text-sm text-slate-400">
                  Loading platform...
                </div>
              }
            >
              <PortalShell>{children}</PortalShell>
            </Suspense>
          </ToastProvider>
        </LocaleProvider>
      </body>
    </html>
  );
}
