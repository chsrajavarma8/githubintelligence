# Development: backend on :8765 and Vite dev server with hot reload on :5173.
$root = $PSScriptRoot
Start-Process -NoNewWindow -FilePath (Join-Path $root "backend\.venv\Scripts\python.exe") -ArgumentList "-m","app.main" -WorkingDirectory (Join-Path $root "backend")
Set-Location (Join-Path $root "frontend")
Write-Host "Open http://127.0.0.1:5173"
npx vite
