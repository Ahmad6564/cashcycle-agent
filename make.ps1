<#
.SYNOPSIS
    Windows stand-in for the Makefile (GNU make is not installed by default).

.EXAMPLE
    .\make.ps1 up
    .\make.ps1 test
    .\make.ps1 test-local
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Target = 'help',

    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Invoke-Compose { param([string[]]$ComposeArgs) & docker compose @ComposeArgs; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }

function Initialize-EnvFile {
    if (-not (Test-Path '.env')) {
        Copy-Item '.env.example' '.env'
        Write-Host 'created .env - add ANTHROPIC_API_KEY' -ForegroundColor Yellow
    }
}

switch ($Target) {
    'help' {
        @'
Targets:
  env         Create .env from .env.example
  up          Build and start every service
  down        Stop services (volumes kept)
  ps          Service status
  logs        Tail logs
  migrate     Apply Alembic migrations
  test        Run backend tests in the api image
  test-local  Run backend tests on the host (backend\.venv)
  lint        ruff check
  typecheck   mypy
  psql        psql session
  seed        Load the synthetic tenant (Phase 1+)
  demo        Run demo scenarios (Phase 6)
  reset       Drop volumes and start again
'@ | Write-Host
    }
    'env'   { Initialize-EnvFile }
    'up'    {
        Initialize-EnvFile
        Invoke-Compose @('up', '-d', '--build')
        Write-Host 'API      http://localhost:8000/health'
        Write-Host 'Docs     http://localhost:8000/docs'
        Write-Host 'Web      http://localhost:3000'
        Write-Host 'Mailpit  http://localhost:8025'
    }
    'down'  { Invoke-Compose @('down') }
    'ps'    { Invoke-Compose @('ps') }
    'logs'  { Invoke-Compose @('logs', '-f', '--tail=100') }
    'migrate' { Initialize-EnvFile; Invoke-Compose @('run', '--rm', 'migrate') }
    'test'  { Initialize-EnvFile; Invoke-Compose @('run', '--rm', '--no-deps', 'api', 'pytest') }
    'test-local' {
        $py = Join-Path $Root 'backend\.venv\Scripts\python.exe'
        if (-not (Test-Path $py)) { $py = 'python' }
        Push-Location (Join-Path $Root 'backend')
        try { & $py -m pytest @Rest } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    'lint'  { Invoke-Compose @('run', '--rm', '--no-deps', 'api', 'ruff', 'check', 'app', 'tests') }
    'typecheck' { Invoke-Compose @('run', '--rm', '--no-deps', 'api', 'mypy', 'app') }
    'psql'  { Invoke-Compose @('exec', 'postgres', 'psql', '-U', 'cashcycle', '-d', 'cashcycle') }
    'seed'  { Invoke-Compose @('run', '--rm', 'api', 'python', '-m', 'app.seed.generate', '--seed', '42') }
    'demo'  { Invoke-Compose @('run', '--rm', 'api', 'python', '-m', 'app.seed.scenarios', '--all') }
    'reset' { Invoke-Compose @('down', '-v'); & $PSCommandPath 'up' }
    default { Write-Error "Unknown target '$Target'. Run .\make.ps1 help" }
}
