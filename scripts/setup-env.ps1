<#
.SYNOPSIS
    Create .env if it is missing, then sync its secrets into User environment
    variables.

.DESCRIPTION
    Two jobs, in order:

    1. BOOTSTRAP. If .env does not exist, generate one from .env.example with
       fresh random passwords. docker-compose.yml uses ${POSTGRES_PASSWORD:?...}
       syntax, so without this file `docker compose up` fails outright -- this
       is what makes a fresh clone work.

    2. SYNC. Claude Code expands ${VAR} in .mcp.json from its own process
       environment; it does not read .env. This copies the values across.

    IMPORTANT: environment variables are inherited at process start. After
    running this you MUST fully restart Claude Code (and any terminal you
    launch it from). A running process will not pick up the new values, and
    the symptom is confusing -- Postgres reports "no password supplied" even
    though the variable is clearly set.

    The Unix equivalent is scripts/setup-env.sh.

.EXAMPLE
    .\scripts\setup-env.ps1
    .\scripts\setup-env.ps1 -GithubToken github_pat_11ABC...
#>
[CmdletBinding()]
param(
    # Optional: set the GitHub PAT at the same time.
    [string]$GithubToken
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$envFile = Join-Path $root ".env"
$example = Join-Path $root ".env.example"

function New-Secret {
    # 32 URL-safe chars, cryptographically random -- NOT Get-Random, which is a
    # seeded PRNG and unfit for a credential.
    #
    # RNGCryptoServiceProvider rather than the tidier
    # [RandomNumberGenerator]::Fill(): that static method is .NET 5+, and
    # Windows PowerShell 5.1 -- still the default `powershell.exe` on a stock
    # Windows install -- runs on .NET Framework, where it does not exist.
    # This form works on both 5.1 and PowerShell 7+.
    $rng = [System.Security.Cryptography.RNGCryptoServiceProvider]::new()
    try {
        $bytes = [byte[]]::new(24)
        $rng.GetBytes($bytes)
        [Convert]::ToBase64String($bytes) -replace '[+/=]', 'x'
    }
    finally {
        $rng.Dispose()
    }
}

# --- 1. bootstrap .env ---------------------------------------------------
if (-not (Test-Path $envFile)) {
    if (-not (Test-Path $example)) {
        throw ".env.example is missing -- cannot generate .env. Re-clone the repository."
    }
    Write-Host "[..] No .env found. Generating one with fresh random passwords." -ForegroundColor Cyan

    (Get-Content $example -Raw) `
        -replace 'POSTGRES_PASSWORD=.*', "POSTGRES_PASSWORD=$(New-Secret)" `
        -replace 'MCP_RO_PASSWORD=.*', "MCP_RO_PASSWORD=$(New-Secret)" |
        Set-Content $envFile -Encoding utf8 -NoNewline

    Write-Host "[ok] Created .env (gitignored)." -ForegroundColor Green
}
else {
    Write-Host "[ok] .env already exists -- leaving it alone." -ForegroundColor Green
}

# --- 2. copy MCP_RO_PASSWORD out of .env ---------------------------------
$match = Select-String -Path $envFile -Pattern '^MCP_RO_PASSWORD=(.+)$'
if (-not $match) {
    throw "MCP_RO_PASSWORD not found in $envFile. Delete the file and re-run to regenerate it."
}
$roPassword = $match.Matches.Groups[1].Value
[Environment]::SetEnvironmentVariable("MCP_RO_PASSWORD", $roPassword, "User")
Write-Host "[ok] MCP_RO_PASSWORD set ($($roPassword.Length) chars)" -ForegroundColor Green

# --- 3. GitHub PAT --------------------------------------------------------
if ($GithubToken) {
    [Environment]::SetEnvironmentVariable("GITHUB_PERSONAL_ACCESS_TOKEN", $GithubToken, "User")
    Write-Host "[ok] GITHUB_PERSONAL_ACCESS_TOKEN set ($($GithubToken.Length) chars)" -ForegroundColor Green
}
else {
    $existing = [Environment]::GetEnvironmentVariable("GITHUB_PERSONAL_ACCESS_TOKEN", "User")
    if ($existing) {
        Write-Host "[ok] GITHUB_PERSONAL_ACCESS_TOKEN already set ($($existing.Length) chars)" -ForegroundColor Green
        Write-Host "     If the github server reports 'Bad credentials', the token has expired." -ForegroundColor DarkGray
    }
    else {
        Write-Host "[--] GITHUB_PERSONAL_ACCESS_TOKEN not set -- the github server will be skipped." -ForegroundColor Yellow
        Write-Host "     That is fine; everything else works. To enable it, create a" -ForegroundColor Yellow
        Write-Host "     fine-grained READ-ONLY PAT at:" -ForegroundColor Yellow
        Write-Host "       https://github.com/settings/personal-access-tokens" -ForegroundColor Yellow
        Write-Host "     then re-run:  .\scripts\setup-env.ps1 -GithubToken <token>" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "RESTART Claude Code now -- running processes keep their old environment." -ForegroundColor Cyan
