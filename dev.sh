#!/usr/bin/env bash
# Development: backend on :8765 and the Vite dev server with hot reload on :5173.
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
[ -x "$ROOT/.node/bin/node" ] && export PATH="$ROOT/.node/bin:$PATH"
( cd "$ROOT/backend" && exec .venv/bin/python -m app.main ) &
BACKEND=$!
trap 'kill $BACKEND 2>/dev/null' EXIT
cd "$ROOT/frontend"
echo "Open http://127.0.0.1:5173"
npx vite
