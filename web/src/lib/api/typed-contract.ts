/**
 * Typed OpenAPI 3.1 contract layer generated from `web/openapi.json` (OPP-09).
 *
 * Bridges the auto-generated `openapi.generated.ts` definitions with the
 * Zero-Token BFF proxy (`/api/proxy/*`) so frontend callers gain compile-time
 * path, query, request-body, and response-shape verification against the live
 * FastAPI control plane schema.
 */

import type { components, operations, paths } from "./openapi.generated";

export type ApiPaths = paths;
export type ApiComponents = components;
export type ApiOperations = operations;
export type ApiPath = keyof paths;

type HttpMethod = "get" | "post" | "put" | "patch" | "delete";

/** Extract all OpenAPI paths that support a given HTTP method. */
export type PathsForMethod<M extends HttpMethod> = {
  [P in keyof paths]: paths[P][M] extends Record<string, unknown> ? P : never;
}[keyof paths];

/** Extract the JSON 200/201 response payload type for a path and HTTP method. */
export type ApiJsonResponse<
  P extends keyof paths,
  M extends HttpMethod = "get",
> = paths[P][M] extends {
  responses: infer R;
}
  ? R extends { 200: { content: { "application/json": infer T } } }
    ? T
    : R extends { 201: { content: { "application/json": infer T } } }
      ? T
      : unknown
  : never;

/** Extract the JSON request body type for a mutating OpenAPI endpoint. */
export type ApiJsonRequestBody<
  P extends keyof paths,
  M extends "post" | "put" | "patch" = "post",
> = paths[P][M] extends {
  requestBody?: { content: { "application/json": infer B } };
}
  ? B
  : paths[P][M] extends {
        requestBody: { content: { "application/json": infer B } };
      }
    ? B
    : never;

/** Build the Zero-Token BFF proxy URL for a verified OpenAPI path. */
export function buildProxyUrl<P extends ApiPath>(
  path: P,
  query?: Record<string, string | number | boolean | undefined>
): string {
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  if (!query) return `/api/proxy${cleanPath}`;
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined) qs.set(key, String(value));
  }
  const suffix = qs.toString();
  return suffix ? `/api/proxy${cleanPath}?${suffix}` : `/api/proxy${cleanPath}`;
}

/** Perform a schema-verified GET request through `/api/proxy/*`. */
export async function typedProxyGet<P extends PathsForMethod<"get">>(
  path: P,
  query?: Record<string, string | number | boolean | undefined>,
  init?: RequestInit
): Promise<ApiJsonResponse<P, "get">> {
  const url = buildProxyUrl(path, query);
  const res = await fetch(url, {
    ...init,
    method: "GET",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`PVS API HTTP ${res.status} on GET ${String(path)}`);
  }
  return (await res.json()) as ApiJsonResponse<P, "get">;
}

/** Perform a schema-verified POST request through `/api/proxy/*`. */
export async function typedProxyPost<P extends PathsForMethod<"post">>(
  path: P,
  body: ApiJsonRequestBody<P, "post">,
  init?: RequestInit
): Promise<ApiJsonResponse<P, "post">> {
  const url = buildProxyUrl(path);
  const res = await fetch(url, {
    ...init,
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`PVS API HTTP ${res.status} on POST ${String(path)}`);
  }
  return (await res.json()) as ApiJsonResponse<P, "post">;
}

/** Core control-plane paths verified at compile time against `openapi.generated.ts`. */
export const CORE_CONTRACT_PATHS = {
  healthReady: "/health/ready",
  runs: "/api/v1/runs",
  specs: "/api/v1/specs",
  initiatives: "/api/v1/initiatives",
  boardItems: "/api/v1/board/items",
  outcomes: "/api/v1/outcomes",
  finopsSummary: "/api/v1/finops/summary",
  auditSearch: "/api/v1/audit/search",
  flags: "/api/v1/flags",
  idpEntities: "/api/v1/idp/entities",
  idpScorecards: "/api/v1/idp/scorecards",
  fabricConfig: "/api/v1/fabric/config",
  fabricSkills: "/api/v1/fabric/skills",
  fabricRetrospectives: "/api/v1/fabric/retrospectives",
  calibrationSessions: "/api/v1/calibration/sessions",
  calibrationMetrics: "/api/v1/calibration/metrics",
  openOutcomeTasks: "/api/v1/evals/open-outcome/tasks",
  prGovernanceOverview: "/api/v1/pr-governance/overview",
} as const satisfies Record<string, ApiPath>;
