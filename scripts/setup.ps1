# Installs everything and prepares the local database. Safe to run again.
# Caches and temporary files stay inside the repository, not on the system drive.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$cache = Join-Path $root '.cache'
New-Item -ItemType Directory -Force (Join-Path $cache 'tmp') | Out-Null
$env:TEMP = $env:TMP = Join-Path $cache 'tmp'
$env:PIP_CACHE_DIR = Join-Path $cache 'pip'
$env:npm_config_cache = Join-Path $cache 'npm'

function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed: $Program $Arguments" }
}

$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
Push-Location $backend
try {
    if (-not (Test-Path $python)) { Invoke-Checked 'py' @('-3.14', '-m', 'venv', '.venv') }
    Invoke-Checked $python @('-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', 'requirements-dev.txt')
    Write-Host 'Installing PyTorch and YOLO. The first time, this downloads about 2.7 GB.'
    Invoke-Checked $python @('-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', 'requirements-vision.txt')
    if (-not (Test-Path '.env')) {
        $secret = & $python -c 'import secrets; print(secrets.token_urlsafe(48))'
        $text = (Get-Content '.env.example' -Raw) -replace '(?m)^IG_SECRET_KEY=', "IG_SECRET_KEY=$secret"
        # Written without a byte order mark, which would corrupt the first variable name.
        [IO.File]::WriteAllText((Join-Path $backend '.env'), $text)
        Write-Host 'Created backend\.env with a new secret.'
    }
    Invoke-Checked $python @('-m', 'alembic', 'upgrade', 'head')
    Invoke-Checked $python @('-m', 'app.cli', 'download-model', 'all')
} finally { Pop-Location }

Push-Location (Join-Path $root 'frontend')
try { Invoke-Checked 'npm.cmd' @('ci', '--no-audit', '--no-fund') } finally { Pop-Location }

Write-Host 'Ready. Next: scripts\create-admin.ps1, then scripts\dev.ps1'
