# Runs every check. They do not depend on each other, so they run at the same time.
$root = Split-Path $PSScriptRoot -Parent
$tmp = Join-Path $root '.cache\tmp'
New-Item -ItemType Directory -Force $tmp | Out-Null
$checks = [ordered]@{
    'backend lint'   = @('backend', '.venv\Scripts\ruff.exe check app tests && .venv\Scripts\ruff.exe format --check app tests')
    'backend tests'  = @('backend', '.venv\Scripts\python.exe -m pytest -n 4')
    'frontend types' = @('frontend', 'npm run typecheck')
    'frontend lint'  = @('frontend', 'npm run lint')
    'frontend tests' = @('frontend', 'npm test')
}
$run = {
    param($folder, $command, $tmp)
    $env:TEMP = $env:TMP = $tmp
    Set-Location $folder
    cmd /c "$command 2>&1"
    "exit:$LASTEXITCODE"
}
$jobs = foreach ($name in $checks.Keys) {
    Start-Job -Name $name -ScriptBlock $run -ArgumentList (Join-Path $root $checks[$name][0]), $checks[$name][1], $tmp
}
$jobs += Start-Job -Name 'browser tests' -ScriptBlock $run -ArgumentList (Join-Path $root 'frontend'), 'npm run test:e2e', $tmp
$failed = $false
foreach ($job in $jobs) {
    $output = @(Receive-Job $job -Wait)
    if ($output[-1] -eq 'exit:0') { Write-Host "PASS  $($job.Name)" }
    else { $failed = $true; Write-Host "FAIL  $($job.Name)"; $output | Write-Host }
}
$jobs | Remove-Job
exit [int]$failed
