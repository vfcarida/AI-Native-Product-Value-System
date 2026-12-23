"use client";

import { useLocale } from "@/components/LocaleProvider";
import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Play,
  Plug,
  RefreshCw,
  Save,
} from "lucide-react";
import { usePortalSession } from "@/components/PortalShell";
import { useToast } from "@/components/ToastProvider";
import { pvsApi } from "@/lib/api/client";
import type {
  IntegrationMappingPreviewResponse,
  IntegrationRecord,
} from "@/lib/api/types";

export default function IntegrationsHubPage() {
  const { t } = useLocale();
  const { sessionVersion } = usePortalSession();
  const { pushToast } = useToast();

  const [integrations, setIntegrations] = useState<IntegrationRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [mappingDraft, setMappingDraft] = useState("");
  const [payloadDraft, setPayloadDraft] = useState("");
  const [preview, setPreview] =
    useState<IntegrationMappingPreviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [syncMode, setSyncMode] = useState<"auto" | "live" | "sample">("auto");
  const [liveSourceTarget, setLiveSourceTarget] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const res = await pvsApi.listIntegrations();
      setIntegrations(res.integrations);
      if (res.integrations.length > 0) {
        const first =
          res.integrations.find((i) => i.integration_id === selectedId) ??
          res.integrations[0]!;
        setSelectedId(first.integration_id);
        setMappingDraft(first.mapping_yaml);
        setPayloadDraft(JSON.stringify(first.sample_payload, null, 2));
      }
    } catch {
      // unauthenticated or offline
    } finally {
      setLoading(false);
    }
  }, [selectedId]);

  useEffect(() => {
    void loadData();
  }, [loadData, sessionVersion]);

  const active =
    integrations.find((i) => i.integration_id === selectedId) ?? null;

  function selectIntegration(integ: IntegrationRecord) {
    setSelectedId(integ.integration_id);
    setMappingDraft(integ.mapping_yaml);
    setPayloadDraft(JSON.stringify(integ.sample_payload, null, 2));
    setPreview(null);
  }

  async function handleTestMapping() {
    if (!active) return;
    try {
      const parsedPayload = JSON.parse(payloadDraft) as Record<string, unknown>;
      const res = await pvsApi.testIntegrationMapping(active.integration_id, {
        mapping_yaml: mappingDraft,
        sample_payload: parsedPayload,
      });
      setPreview(res);
    } catch (err) {
      pushToast(
        "error",
        "Payload ou YAML inválido",
        err instanceof Error ? err.message : "Verifique a sintaxe JSON/YAML."
      );
    }
  }

  async function handleSaveAndSync() {
    if (!active) return;
    setSyncing(true);
    try {
      const parsedPayload = JSON.parse(payloadDraft) as Record<string, unknown>;
      await pvsApi.updateIntegration(active.integration_id, {
        mapping_yaml: mappingDraft,
        sample_payload: parsedPayload,
      });
      const pullConfig: Record<string, unknown> = {};
      if (liveSourceTarget.trim()) {
        if (active.kind.toLowerCase().includes("github")) {
          if (liveSourceTarget.includes("/")) pullConfig.repo = liveSourceTarget.trim();
          else pullConfig.org = liveSourceTarget.trim();
        } else if (active.kind.toLowerCase().includes("prometheus") || active.kind.toLowerCase().includes("datadog")) {
          pullConfig.prometheus_url = liveSourceTarget.trim();
        } else {
          pullConfig.endpoint_url = liveSourceTarget.trim();
        }
      }
      const res = await pvsApi.syncIntegration(active.integration_id, {
        mode: syncMode,
        pull_config: pullConfig,
      });
      setIntegrations((prev) =>
        prev.map((i) =>
          i.integration_id === res.integration.integration_id
            ? res.integration
            : i
        )
      );
      pushToast(
        "success",
        `Sincronização Ocean concluída (${res.source ?? syncMode})`,
        `Entidades ingeridas no Catalog: ${res.synced_identifiers.join(", ")}`
      );
    } catch (err) {
      pushToast(
        "error",
        "Falha ao sincronizar exporter",
        err instanceof Error ? err.message : "Erro no sync."
      );
    } finally {
      setSyncing(false);
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white flex items-center gap-2.5" data-testid="page-heading">
          <Plug className="h-6 w-6 text-sky-400" aria-hidden="true" />
          {t("page.integrations.title")}</h1>
          <p className="text-sm text-slate-400">
            Conectores de ingestão contínua (GitHub, Kubernetes, Datadog, SonarQube,
            PagerDuty) com editor declarativo de mapeamento JQ/path, teste ao vivo e sync
            direto para o Software Catalog.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadData()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
            aria-hidden="true"
          />
          Atualizar
        </button>
      </header>

      <div className="grid gap-6 lg:grid-cols-12 text-xs">
        <aside className="lg:col-span-4 space-y-2.5">
          {integrations.map((integ) => (
            <button
              key={integ.integration_id}
              type="button"
              onClick={() => selectIntegration(integ)}
              className={`w-full text-left pvs-card p-4 space-y-1.5 transition-colors ${
                integ.integration_id === selectedId
                  ? "border-sky-400 bg-sky-500/10"
                  : "hover:border-slate-700"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-white">{integ.title}</span>
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 font-mono text-[10px] text-emerald-300 uppercase">
                  {integ.status}
                </span>
              </div>
              <div className="font-mono text-[11px] text-slate-400">
                kind: {integ.kind} → blueprint: {integ.target_blueprint_id}
              </div>
              <div className="text-[10px] text-slate-500">
                Synced: {integ.entities_synced} entity(ies)
                {integ.last_sync_at
                  ? ` · ${new Date(integ.last_sync_at).toLocaleTimeString()}`
                  : ""}
              </div>
            </button>
          ))}
        </aside>

        <section className="lg:col-span-8 space-y-4">
          {active && (
            <div className="pvs-card p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-white">{active.title}</h2>
                  <p className="text-slate-400">
                    Target Blueprint: <code>{active.target_blueprint_id}</code>
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleTestMapping()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-sky-400/40 bg-sky-500/15 px-3 py-1.5 font-semibold text-sky-200 hover:bg-sky-500/25"
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" />
                    Test Mapping
                  </button>
                  <button
                    type="button"
                    disabled={syncing}
                    onClick={() => void handleSaveAndSync()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" aria-hidden="true" />
                    {syncing ? "Sincronizando..." : "Save & Sync Catalog"}
                  </button>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-white">
                    Live Pull &amp; Signed Webhook Ingestion (Ocean Protocol)
                  </span>
                  <span className="font-mono text-[10px] text-sky-300">
                    POST /api/v1/webhooks/ocean/{active.integration_id}
                  </span>
                </div>
                <div className="grid gap-2.5 md:grid-cols-3">
                  <label className="block space-y-1">
                    <span className="text-slate-400">Modo de Sync</span>
                    <select
                      data-testid="ocean-sync-mode-select"
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      value={syncMode}
                      onChange={(e) =>
                        setSyncMode(e.target.value as "auto" | "live" | "sample")
                      }
                    >
                      <option value="auto">auto (Live Pull → Sample Fallback)</option>
                      <option value="live">live (Exigir Pull Real)</option>
                      <option value="sample">sample (Payload Local)</option>
                    </select>
                  </label>
                  <label className="block space-y-1 md:col-span-2">
                    <span className="text-slate-400">
                      Live Target (GitHub org/repo, Prometheus URL ou HTTP JSON Endpoint)
                    </span>
                    <input
                      className="pvs-input w-full px-2.5 py-1.5 font-mono"
                      placeholder="Ex.: acme/payments-api ou https://prometheus.internal:9090"
                      value={liveSourceTarget}
                      onChange={(e) => setLiveSourceTarget(e.target.value)}
                    />
                  </label>
                </div>
                <p className="text-[11px] text-slate-500">
                  Webhooks externos devem enviar assinatura HMAC-SHA256 no header{" "}
                  <code>X-PVS-Signature-256</code> (ou <code>X-Hub-Signature-256</code>) com{" "}
                  <code>X-Tenant-Id</code>.
                </p>
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                <label className="block space-y-1">
                  <span className="text-slate-300 font-medium">
                    Declarative Mapping YAML (JQ / Dot-Path)
                  </span>
                  <textarea
                    rows={10}
                    className="pvs-input w-full p-3 font-mono text-[11px]"
                    value={mappingDraft}
                    onChange={(e) => setMappingDraft(e.target.value)}
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-slate-300 font-medium">
                    Sample Source Payload (JSON)
                  </span>
                  <textarea
                    rows={10}
                    className="pvs-input w-full p-3 font-mono text-[11px]"
                    value={payloadDraft}
                    onChange={(e) => setPayloadDraft(e.target.value)}
                  />
                </label>
              </div>

              {preview && (
                <div
                  className={`rounded-lg border p-3.5 space-y-2 ${
                    preview.valid
                      ? "border-emerald-500/40 bg-emerald-950/20"
                      : "border-rose-500/40 bg-rose-950/20"
                  }`}
                >
                  <div className="font-semibold flex items-center gap-1.5 text-white">
                    {preview.valid ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-rose-400" aria-hidden="true" />
                    )}
                    {preview.valid
                      ? `Mapping válido — ${preview.entities.length} entidade(s) prontas para ingestão`
                      : `Erros de validação (${preview.errors.length})`}
                  </div>
                  {preview.errors.map((e, idx) => (
                    <div key={idx} className="text-rose-200 font-mono text-[11px]">
                      Line {e.line}: {e.message}
                    </div>
                  ))}
                  {preview.entities.length > 0 && (
                    <pre className="rounded bg-slate-950 p-2.5 font-mono text-[11px] text-emerald-200 overflow-x-auto">
                      {JSON.stringify(preview.entities, null, 2)}
                    </pre>
                  )}
                </div>
              )}

              <div className="pt-2 border-t border-slate-800 space-y-1.5">
                <div className="font-semibold text-slate-300">Event Log</div>
                {active.event_log.slice(-5).map((ev, idx) => (
                  <div
                    key={idx}
                    className="font-mono text-[11px] text-slate-400 flex items-center gap-2"
                  >
                    <span className="uppercase text-sky-400">[{ev.level}]</span>
                    <span>{ev.message}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
