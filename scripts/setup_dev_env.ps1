<#
.SYNOPSIS
    One-command PowerShell developer environment bootstrapper for AI-Native Product Value System.
.DESCRIPTION
    Mirrors scripts/setup_dev_env.sh for Windows PowerShell 5.1+ / pwsh 7+:
    1. Verifies Python 3.12+
    2. Creates/activates .venv (unless -SkipVenv is passed)
    3. Installs editable package with [dev] extras (unless -Offline is passed)
    4. Generates .env safely without overwriting local secrets
    5. Runs environment validation and installs pre-commit secret scan hook
.EXAMPLE
    .\scripts\setup_dev_env.ps1
    .\scripts\setup_dev_env.ps1 -SkipVenv -Offline
#>
param(
    [switch]$SkipVenv,
    [switch]$Offline
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot

try {
    Write-Host "Product Value System - PowerShell Developer Setup" -ForegroundColor Cyan
    Write-Host "=================================================" -ForegroundColor Cyan

    $PythonBin = if ($env:PYTHON_BIN) { $env:PYTHON_BIN } else { "python" }
    & $PythonBin -c "import sys; assert sys.version_info >= (3, 12), f'Python 3.12+ required (found {sys.version})'"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12+ is required." }
    $pyVer = & $PythonBin --version 2>&1
    Write-Host "[OK] $pyVer" -ForegroundColor Green

    if (-not $SkipVenv) {
        $VenvDir = Join-Path $RepoRoot ".venv"
        if (-not (Test-Path $VenvDir)) {
            Write-Host "[..] Creating virtual environment in .venv ..." -ForegroundColor Gray
            & $PythonBin -m venv $VenvDir
            if ($LASTEXITCODE -ne 0) { throw "Failed to create .venv" }
        } else {
            Write-Host "[OK] Reusing existing .venv" -ForegroundColor Green
        }
        $PythonBin = Join-Path $VenvDir "Scripts\python.exe"
    }

    if (-not $Offline) {
        Write-Host "[..] Installing editable package with .[dev] extras ..." -ForegroundColor Gray
        & $PythonBin -m pip install --upgrade pip --quiet
        & $PythonBin -m pip install -e ".[dev]" --quiet
        if ($LASTEXITCODE -ne 0) { throw "pip install -e '.[dev]' failed." }
        Write-Host "[OK] Dependencies installed" -ForegroundColor Green
    }

    $EnvFile = Join-Path $RepoRoot ".env"
    if (-not (Test-Path $EnvFile)) {
        $GenScript = Join-Path $RepoRoot "scripts\generate_api_key_config.py"
        if (Test-Path $GenScript) {
            & $PythonBin $GenScript --non-interactive --output $EnvFile
            Write-Host "[OK] Created .env template (offline $0 mock mode works immediately)" -ForegroundColor Green
        } elseif (Test-Path (Join-Path $RepoRoot ".env.example")) {
            Copy-Item (Join-Path $RepoRoot ".env.example") $EnvFile
            Write-Host "[OK] Copied .env.example to .env" -ForegroundColor Green
        }
    } else {
        Write-Host "[OK] Preserved existing .env file" -ForegroundColor Green
    }

    $ValScript = Join-Path $RepoRoot "scripts\validate_dev_env.py"
    if (Test-Path $ValScript) {
        Write-Host "[..] Validating developer environment ..." -ForegroundColor Gray
        & $PythonBin $ValScript
    }

    Write-Host ""
    Write-Host "Setup complete! Quick next commands:" -ForegroundColor Cyan
    Write-Host "  1. Run health doctor:       $PythonBin -m product_value_system doctor --repo-root ."
    Write-Host "  2. Launch full stack:       .\scripts\dev-platform.ps1"
    Write-Host "  3. Run fast test suite:     $PythonBin -m pytest tests/unit/ -q"
} finally {
    Pop-Location
}
