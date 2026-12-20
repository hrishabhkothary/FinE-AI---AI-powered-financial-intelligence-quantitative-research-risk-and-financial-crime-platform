# FinE AI - start the application (PowerShell variant of run.bat)
# If blocked by the execution policy:  powershell -ExecutionPolicy Bypass -File .\run.ps1   (this session only)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy) -or -not (Test-Path ".env") -or -not (Test-Path "instance\fine_ai.db")) {
    Write-Host "[ERROR] FinE AI is not set up yet. Run setup.bat (or .\setup.ps1) first." -ForegroundColor Red; exit 1
}
& $vpy manage.py preflight
if ($LASTEXITCODE -ne 0) { Write-Host "[FAILED] Pre-flight check failed - see above or docs\troubleshooting.md" -ForegroundColor Red; exit 1 }
Write-Host "Starting FinE AI - the browser opens automatically. Press Ctrl+C to stop." -ForegroundColor Cyan
& $vpy serve.py --open-browser
