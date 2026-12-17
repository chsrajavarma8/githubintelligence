# Starts GitHub Intelligence: backend on http://127.0.0.1:8765 serving the API and the built interface.
# First run installs dependencies; the interface is rebuilt when its source is newer than the build.
#   .\start.ps1             start and open the browser
#   .\start.ps1 --rebuild   force a fresh interface build
#   .\start.ps1 --no-open   do not open the browser
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$port = if ($env:GHI_PORT) { $env:GHI_PORT } else { "8765" }
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $sys = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
    & $sys -m venv (Join-Path $root "backend\.venv")
}
& $py -m pip install -q -r (Join-Path $root "backend\requirements.txt")
$envFile = Join-Path $root "backend\.env"
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $root "backend\.env.example") $envFile }

Push-Location (Join-Path $root "frontend")
if (-not (Test-Path "node_modules")) { npm ci --no-audit --no-fund --loglevel=error }
$dist = "dist\index.html"
$stale = -not (Test-Path $dist)
if (-not $stale) {
    $built = (Get-Item $dist).LastWriteTime
    $stale = [bool](Get-ChildItem src, index.html, package.json, vite.config.ts -Recurse -File |
        Where-Object { $_.LastWriteTime -gt $built } | Select-Object -First 1)
}
if ($stale -or $args -contains "--rebuild") { npm run build --silent }
Pop-Location

$url = "http://127.0.0.1:$port"
if ($args -notcontains "--no-open") {
    # Open the browser as soon as the server answers (up to 60 s), without blocking the server start.
    Start-Job -ArgumentList $url {
        param($u)
        for ($i = 0; $i -lt 60; $i++) {
            try { Invoke-WebRequest "$u/api/version" -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process $u; break }
            catch { Start-Sleep 1 }
        }
    } | Out-Null
}
Push-Location (Join-Path $root "backend")
Write-Host "GitHub Intelligence is running at $url  (press Ctrl+C to stop)"
try { & $py -m app.main } finally { Pop-Location }
