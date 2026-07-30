<#
.SYNOPSIS
    Start everything and open the MCP dashboard in your browser.

.DESCRIPTION
    One command: brings up Postgres, waits for it to be healthy, then starts the
    dashboard and opens http://127.0.0.1:8765.

    The dashboard is an ordinary local web app. It does not require a Claude
    subscription, a login, or the Chrome extension -- any browser can open it.

.EXAMPLE
    .\scripts\start-ui.ps1
    .\scripts\start-ui.ps1 -Port 9000
#>
[CmdletBinding()]
param(
    [int]$Port = 8765,
    [switch]$NoOpen
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

# --- already running? ----------------------------------------------------
try {
    $null = Invoke-WebRequest "http://127.0.0.1:$Port/api/servers" -UseBasicParsing -TimeoutSec 3
    Write-Host "[ok] Dashboard is already running." -ForegroundColor Green
    if (-not $NoOpen) { Start-Process "http://127.0.0.1:$Port" }
    Write-Host "     http://127.0.0.1:$Port"
    return
} catch {
    # not running; carry on
}

# --- Docker --------------------------------------------------------------
Write-Host "[..] Checking Docker..." -ForegroundColor Cyan
docker info --format "{{.ServerVersion}}" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[!!] Docker daemon isn't reachable." -ForegroundColor Yellow
    Write-Host "     Start Docker Desktop, wait for it to finish starting, then re-run." -ForegroundColor Yellow
    Write-Host "     (The 'notes' server still works without it; postgres and docker won't.)" -ForegroundColor Yellow
} else {
    Write-Host "[..] Starting Postgres..." -ForegroundColor Cyan
    docker compose up -d | Out-Null

    $deadline = (Get-Date).AddMinutes(2)
    while ((Get-Date) -lt $deadline) {
        if ((docker inspect --format "{{.State.Health.Status}}" mcp-postgres 2>$null) -eq "healthy") { break }
        Start-Sleep -Seconds 3
    }
    Write-Host "[ok] Postgres healthy." -ForegroundColor Green
}

# --- dashboard -----------------------------------------------------------
Write-Host "[..] Starting dashboard on port $Port ..." -ForegroundColor Cyan
Write-Host ""

$uiArgs = @("run", "mcp-lab-ui", "--port", $Port)
if ($NoOpen) { $uiArgs += "--no-open" }

# Runs in the foreground so Ctrl-C stops it cleanly.
& uv @uiArgs
