# Runs the API on :8000 and the web app on :3000. Ctrl+C stops both.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$env:NEXT_TELEMETRY_DISABLED = '1'

Push-Location $backend
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'The database could not be migrated.' }
} finally { Pop-Location }

$processes = @()
try {
    # Next.js passes on any X-Forwarded-For a client sends, so trusting it would allow forged addresses.
    $processes += Start-Process $python -NoNewWindow -PassThru -WorkingDirectory $backend -ArgumentList `
        '-m', 'uvicorn', 'app.main:create_app', '--factory', '--reload', '--reload-dir', 'app', '--port', '8000', '--no-proxy-headers'
    $processes += Start-Process 'npm.cmd' -NoNewWindow -PassThru -WorkingDirectory (Join-Path $root 'frontend') -ArgumentList 'run', 'dev'
    Write-Host 'Open http://localhost:3000'
    while (-not ($processes | Where-Object { $_.HasExited })) { Start-Sleep -Milliseconds 500 }
} finally {
    foreach ($process in $processes) {
        if (-not $process.HasExited) { & taskkill.exe /PID $process.Id /T /F | Out-Null }
    }
}
