# Creates a Super Administrator. Asks for the details and the password.
Push-Location (Join-Path (Split-Path $PSScriptRoot -Parent) 'backend')
try { & '.venv\Scripts\python.exe' -m app.cli create-admin } finally { Pop-Location }
exit $LASTEXITCODE
