#!/usr/bin/env bash
# One command to install everything and run The Social Times locally.
#   ./start.sh            install (first time) + build + run on http://localhost:8000
#   ./start.sh --dev      backend with auto-reload + Vite dev server on http://localhost:5173
set -euo pipefail
cd "$(dirname "$0")"

[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example (edit it to add your API key)."; }
set -a; . ./.env; set +a

command -v python3 >/dev/null || { echo "Python 3.10+ is required"; exit 1; }
command -v npm >/dev/null || { echo "Node.js 18+ is required"; exit 1; }

if [ ! -d backend/.venv ]; then
  echo "==> Creating Python environment"
  python3 -m venv backend/.venv
fi
backend/.venv/bin/pip install -q -r backend/requirements.txt
if [ -z "${CHROMIUM_EXECUTABLE:-}" ]; then
  backend/.venv/bin/python -m playwright install chromium >/dev/null
fi

echo "==> Installing frontend packages"
(cd frontend && npm install --no-audit --no-fund --silent)

if [ "${1:-}" = "--dev" ]; then
  (cd backend && .venv/bin/uvicorn app.main:app --reload --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}") &
  trap 'kill %1' EXIT
  cd frontend && npx vite
else
  echo "==> Building frontend"
  (cd frontend && npx vite build --logLevel warn)
  echo "==> The Social Times is running on http://localhost:${PORT:-8000}  (Ctrl+C to stop)"
  cd backend && exec .venv/bin/uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}"
fi
