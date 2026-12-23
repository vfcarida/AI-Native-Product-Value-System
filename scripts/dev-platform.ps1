<#
.SYNOPSIS
    1-Click zero-Docker local launcher for the AI-Native Product Value Platform.
.DESCRIPTION
    Starts the persistent SQLite FastAPI Control Plane (uvicorn) and Next.js 15 Web Portal
    with BFF local dev login enabled, automatically forwarding any configured LLM API keys
    (ANTHROPIC_API_KEY, OPENAI_API_KEY, GOOGLE_API_KEY) through ModelGateway.
.EXAMPLE
    .\scripts\dev-platform.ps1
    $env:ANTHROPIC_API_KEY = "sk-ant-..."; .\scripts\dev-platform.ps1 -Provider anthropic
#>
param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 3000,
    [string]$DbPath = (Join-Path $env:TEMP "pvs-local-platform.db"),
    [string]$ApiKey = "pvs-local-dev-key",
    [string]$Provider = "auto"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

$env:DATABASE_URL = "sqlite:///$($DbPath -replace '\\', '/')"
$env:PVS_MODEL_PROVIDER = $Provider
$env:PVS_LIVE_LLM_ENABLED = "true"
$env:PVS_ALLOW_ANONYMOUS_DEV = "true"
$env:PVS_ENABLE_TRACING = "false"
$env:OTEL_SDK_DISABLED = "true"
$env:PVS_AUDIT_SIGNING_KEY = if ($env:PVS_AUDIT_SIGNING_KEY) { $env:PVS_AUDIT_SIGNING_KEY } else { "pvs-local-dev-signing-key" }
$env:PVS_API_KEYS_JSON = "{`"$ApiKey`": {`"tenant_id`": `"payments-core`", `"user_id`": `"tech-lead-1`", `"role`": `"platform_admin`"}}"

$llmStatus = if ($env:ANTHROPIC_API_KEY -or $env:OPENAI_API_KEY -or $env:GOOGLE_API_KEY) {
    "LIVE via ModelGateway (provider=$Provider)"
} else {
    "Deterministic Offline Mode (set ANTHROPIC_API_KEY / OPENAI_API_KEY / GOOGLE_API_KEY for live LLM)"
}

$VersionFile = Join-Path $RepoRoot "src\product_value_system\__version__.py"
$AppVersion = "dev"
if (Test-Path $VersionFile) {
    $verMatch = [regex]::Match((Get-Content -Raw -Path $VersionFile), '__version__\s*=\s*"([^"]+)"')
    if ($verMatch.Success) { $AppVersion = $verMatch.Groups[1].Value }
}

Write-Host "=== AI-Native Product Value Platform (v$AppVersion) ===" -ForegroundColor Cyan
Write-Host "  SQLite Persistence : $DbPath" -ForegroundColor Gray
Write-Host "  LLM Mode           : $llmStatus" -ForegroundColor Gray
Write-Host "  Control Plane API  : http://127.0.0.1:$ApiPort/docs" -ForegroundColor Green
Write-Host "  Web Portal (Next)  : http://localhost:$WebPort/dashboards" -ForegroundColor Green

$apiProc = Start-Process -FilePath "python" `
    -ArgumentList @("-m", "uvicorn", "product_value_system.api.app_factory:app", "--host", "127.0.0.1", "--port", "$ApiPort") `
    -WorkingDirectory $RepoRoot `
    -PassThru `
    -NoNewWindow

try {
    $ready = $false
    for ($i = 0; $i -lt 45; $i++) {
        Start-Sleep -Milliseconds 500
        if ($apiProc.HasExited) {
            throw "Control Plane API exited unexpectedly with code $($apiProc.ExitCode)."
        }
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$ApiPort/health/ready" -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200) {
                $ready = $true
                break
            }
        } catch {
            # still booting
        }
    }
    if (-not $ready) {
        throw "Control Plane API did not become ready on port $ApiPort within 22s."
    }
    Write-Host "[OK] Control Plane API ready on http://127.0.0.1:$ApiPort" -ForegroundColor Green

    $env:PVS_API_BASE_URL = "http://127.0.0.1:$ApiPort"
    $env:PVS_WEB_PUBLIC_ORIGIN = "http://localhost:$WebPort"
    $env:PVS_WEB_SESSION_SECRET = if ($env:PVS_WEB_SESSION_SECRET) { $env:PVS_WEB_SESSION_SECRET } else { "dev-local" }
    $env:PVS_ALLOW_DEV_LOGIN = "true"
    $env:PVS_API_KEY = $ApiKey

    Write-Host "[INFO] Starting Next.js Web Portal on http://localhost:$WebPort (Ctrl+C to stop both)..." -ForegroundColor Cyan
    & npm --prefix (Join-Path $RepoRoot "web") run dev -- --port $WebPort
} finally {
    if ($apiProc -and -not $apiProc.HasExited) {
        Write-Host "[INFO] Stopping Control Plane API (PID $($apiProc.Id))..." -ForegroundColor Yellow
        Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue
    }
}
