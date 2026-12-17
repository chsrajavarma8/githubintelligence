#!/usr/bin/env bash
# Starts GitHub Intelligence: backend on http://127.0.0.1:8765 serving the API and the built interface.
# First run installs dependencies; the interface is rebuilt when its source is newer than the build.
#   ./start.sh             start and open the browser
#   ./start.sh --rebuild   force a fresh interface build
#   ./start.sh --no-open   do not open the browser
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PORT="${GHI_PORT:-8765}"
[ -x "$ROOT/.node/bin/node" ] && export PATH="$ROOT/.node/bin:$PATH"   # Node.js downloaded by install.sh
command -v node >/dev/null || { echo "Node.js 22+ is required. Run install.sh, or install Node.js." >&2; exit 1; }

PY="$ROOT/backend/.venv/bin/python"
if [ ! -x "$PY" ]; then
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then "$c" -m venv "$ROOT/backend/.venv"; break; fi
  done
  [ -x "$PY" ] || { echo "Python 3.11+ with venv is required. Run install.sh." >&2; exit 1; }
fi
"$PY" -m pip install -q -r "$ROOT/backend/requirements.txt"
[ -f "$ROOT/backend/.env" ] || { cp "$ROOT/backend/.env.example" "$ROOT/backend/.env"; chmod 600 "$ROOT/backend/.env"; }

cd "$ROOT/frontend"
[ -d node_modules ] || npm ci --no-audit --no-fund --loglevel=error
if [ ! -f dist/index.html ] || [[ " $* " == *" --rebuild "* ]] || \
   [ -n "$(find src index.html package.json vite.config.ts -newer dist/index.html -print -quit)" ]; then
  npm run build --silent
fi

URL="http://127.0.0.1:$PORT"
if [[ " $* " != *" --no-open "* ]] && command -v xdg-open >/dev/null && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  # Open the browser as soon as the server answers (up to 60 s).
  ( for _ in $(seq 60); do
      if curl -fsS "$URL/api/version" >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1; break; fi; sleep 1
    done ) &
fi
cd "$ROOT/backend"
echo "GitHub Intelligence is running at $URL  (press Ctrl+C to stop)"
exec "$PY" -m app.main
