# FinE AI - one-time setup (PowerShell variant of setup.bat)
# If PowerShell refuses to run this script because it came from the internet, either use setup.bat,
# or run it for this one session only (no system-wide change):
#     powershell -ExecutionPolicy Bypass -File .\setup.ps1
param([switch]$Offline)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
Write-Host "FinE AI - setup in $PSScriptRoot" -ForegroundColor Cyan

function Fail($msg) { Write-Host "[FAILED] $msg" -ForegroundColor Red; Write-Host "Setup is safe to re-run."; exit 1 }

$py = $null
try { & py -3.14 -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-3.14") } } catch { }
if (-not $py) {
    try { & python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 14) else 1)" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("python") } } catch { }
}
if (-not $py) { Fail "Python 3.14 was not found. Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH')." }
$ver = & $py[0] $py[1..9] -c "import platform; print(platform.python_version())"
Write-Host "[OK] Python $ver"
if ($ver -ne "3.14.6") { Write-Host "[NOTE] Verified on Python 3.14.6; you have $ver." -ForegroundColor Yellow }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[..] Creating .venv"
    & $py[0] $py[1..9] -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the virtual environment." }
}
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

& $vpy -m pip install --upgrade pip --disable-pip-version-check -q
& $vpy -m pip install --only-binary=:all: --disable-pip-version-check -q -r requirements-core.txt
if ($LASTEXITCODE -ne 0) { Fail "Core package installation failed (check the internet connection)." }
Write-Host "[OK] Core packages installed."
& $vpy -m pip install --only-binary=:all: --disable-pip-version-check -q -r requirements-ml.txt
if ($LASTEXITCODE -ne 0) { Write-Host "[WARN] Optional ML packages unavailable - pure-Python models will be used." -ForegroundColor Yellow }
& $vpy -m pip install --only-binary=:all: --disable-pip-version-check -q -r requirements-dev.txt
& $vpy -c "import flask, sqlalchemy, reportlab, anthropic, waitress"
if ($LASTEXITCODE -ne 0) { Fail "A required component could not be loaded (see docs\troubleshooting.md). Do not disable Windows security." }

& $vpy scripts\setup\create_env.py
if ($LASTEXITCODE -ne 0) { Fail "Could not create .env" }
$args2 = @("manage.py", "setup"); if ($Offline) { $args2 += "--offline" }
& $vpy @args2
if ($LASTEXITCODE -ne 0) { Fail "Database / data setup failed - read the messages above." }

Write-Host ""
Write-Host "SETUP COMPLETE" -ForegroundColor Green
Write-Host "  Demo login details: instance\DEMO_CREDENTIALS.txt"
Write-Host "  Start FinE AI:      .\run.ps1   (or double-click run.bat)"
