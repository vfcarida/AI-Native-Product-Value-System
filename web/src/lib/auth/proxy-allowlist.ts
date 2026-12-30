const ALLOWED_ROUTE_PREFIXES: readonly string[] = [
  "api/v1/runs",
  "api/v1/squads",
  "api/v1/repositories",
  "api/v1/finops",
  "api/v1/flags",
  "api/v1/fabric",
  "api/v1/missions",
  "api/v1/registry",
  "api/v1/copilot",
  "api/v1/initiatives",
  "api/v1/memory",
  "api/v1/discovery",
  "api/v1/simulations",
  "api/v1/experiments",
  "api/v1/specs",
  "api/v1/adrs",
  "api/v1/board",
  "api/v1/outcomes",
  "api/v1/governance",
  "api/v1/idp",
  "api/v1/audit",
  "api/v1/compliance",
  "api/v1/agents",
  "api/v1/a2a",
  "api/v1/calibration",
  "api/v1/evals",
  "api/v1/pr-governance",
  "devx",
  "health",
  "slos",
];

export function getBackendBaseUrl(): string {
  return (
    process.env.PVS_API_BASE_URL?.trim().replace(/\/+$/, "") ||
    "http://127.0.0.1:8000"
  );
}

export function buildTargetUrl(segments: string[], search: string): string | null {
  if (segments.length === 0) return null;
  for (const seg of segments) {
    if (
      !seg ||
      seg === "." ||
      seg === ".." ||
      seg.includes("\\") ||
      seg.includes("/")
    ) {
      return null;
    }
  }
  const normalized = segments.join("/");
  const isPermitted = ALLOWED_ROUTE_PREFIXES.some(
    (prefix) => normalized === prefix || normalized.startsWith(`${prefix}/`)
  );
  if (!isPermitted) return null;

  const encodedPath = segments.map((s) => encodeURIComponent(s)).join("/");
  return `${getBackendBaseUrl()}/${encodedPath}${search}`;
}
