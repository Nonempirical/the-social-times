# One command to install everything and run The Social Times on Windows (PowerShell).
#   .\start.ps1           install (first time) + build + run on http://localhost:8000
#   .\start.ps1 -Dev      backend with auto-reload + Vite dev server on http://localhost:5173
# If Windows blocks the script, run once:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
param([switch]$Dev)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host "Created .env from .env.example (edit it to add your API key)."
}
# Read HOST / PORT / CHROMIUM_EXECUTABLE from .env (the backend loads the rest itself)
$cfg = @{}
Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') { $cfg[$Matches[1]] = $Matches[2].Trim('"', "'") }
}
$HostAddr = if ($cfg.HOST) { $cfg.HOST } else { "127.0.0.1" }
$Port = if ($cfg.PORT) { $cfg.PORT } else { "8000" }

# Find Python 3.10+ (python or the py launcher)
$py = $null
foreach ($c in @("python", "py")) {
    if (Get-Command $c -ErrorAction SilentlyContinue) {
        & $c -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $py = $c; break }
    }
}
if (-not $py) { throw "Python 3.10+ is required (https://www.python.org/downloads/)" }
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "Node.js 18+ is required (https://nodejs.org/)" }

$venvPy = "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "==> Creating Python environment"
    & $py -m venv backend\.venv
}
& $venvPy -m pip install -q -r backend\requirements.txt
if (-not $cfg.CHROMIUM_EXECUTABLE) { & $venvPy -m playwright install chromium | Out-Null }

Write-Host "==> Installing frontend packages"
Push-Location frontend; npm install --no-audit --no-fund --silent; Pop-Location

$uvicorn = @("-m", "uvicorn", "app.main:app", "--host", $HostAddr, "--port", $Port)
if ($Dev) {
    $backend = Start-Process -FilePath (Resolve-Path $venvPy) -ArgumentList ($uvicorn + "--reload") `
        -WorkingDirectory backend -NoNewWindow -PassThru
    try { Push-Location frontend; npx vite }
    finally { Pop-Location; if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force } }
} else {
    Write-Host "==> Building frontend"
    Push-Location frontend; npx vite build --logLevel warn; Pop-Location
    Write-Host "==> The Social Times is running on http://localhost:$Port  (Ctrl+C to stop)"
    Push-Location backend
    try { & (Resolve-Path "..\$venvPy") @uvicorn } finally { Pop-Location }
}
