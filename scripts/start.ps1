# Runs the production build on this computer: http://localhost:3000. Ctrl+C stops everything.
# Starts the API again if it stops or is no longer ready. For access from other computers use HTTPS:
# see docs/DEPLOYMENT.md.
param([int]$ApiPort = 8000, [int]$WebPort = 3000, [switch]$SkipBuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$env:NEXT_TELEMETRY_DISABLED = '1'
$env:IG_ENVIRONMENT = 'production'
# Browsers accept secure cookies on http://localhost, but on no other address without HTTPS.
$env:IG_COOKIE_SECURE = 'true'
$env:IG_API_URL = "http://127.0.0.1:$ApiPort"
$env:IG_DIST_DIR = '.next-production'

function Start-Api {
    # Next.js passes on any X-Forwarded-For a client sends, so trusting it would allow forged addresses.
    Start-Process $python -NoNewWindow -PassThru -WorkingDirectory $backend -ArgumentList `
        '-m', 'uvicorn', 'app.main:create_app', '--factory', '--host', '127.0.0.1', '--port', $ApiPort, `
        '--no-proxy-headers', '--timeout-graceful-shutdown', '10'
}
function Stop-Tree($process) {
    if ($process -and -not $process.HasExited) { & taskkill.exe /PID $process.Id /T /F | Out-Null }
}
function Test-Ready {
    try { (Invoke-WebRequest "http://127.0.0.1:$ApiPort/health/ready" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 }
    catch { $false }
}

Push-Location $backend
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'The database could not be migrated.' }
} finally { Pop-Location }
if (-not $SkipBuild) {
    Push-Location $frontend
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'The web pages could not be built.' }
    } finally { Pop-Location }
}

$api = $web = $null
try {
    $api = Start-Api
    $web = Start-Process 'npm.cmd' -NoNewWindow -PassThru -WorkingDirectory $frontend -ArgumentList `
        'run', 'start', '--', '-p', $WebPort, '-H', '127.0.0.1'
    Write-Host "Open http://localhost:$WebPort"
    $misses = 0
    $started = Get-Date
    while (-not $web.HasExited) {
        Start-Sleep -Seconds 5
        if ($api.HasExited) { $misses = 3 }
        elseif (Test-Ready) { $misses = 0 }
        elseif (((Get-Date) - $started).TotalSeconds -gt 60) { $misses++ }
        if ($misses -ge 3) {
            Write-Host 'The API is not ready. Starting it again.'
            Stop-Tree $api
            $api = Start-Api
            $misses = 0
            $started = Get-Date
        }
    }
} finally {
    # Ctrl+C reached the API too. It gets time to finish what it is writing.
    if ($api) { $api.WaitForExit(12000) | Out-Null }
    Stop-Tree $api
    Stop-Tree $web
}
