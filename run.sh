#!/usr/bin/env bash
# AURA-SHIELD - one-command start (macOS / Linux)
#   First time:  ./run.sh --setup     Afterwards: ./run.sh
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
PY="$ROOT/.venv/bin/python"
if [[ "$1" == "--setup" || ! -x "$PY" ]]; then
  python3 -m venv "$ROOT/.venv"
  "$PY" -m pip install --upgrade pip
  "$PY" -m pip install -r "$ROOT/backend/requirements.txt"
  [[ -f "$ROOT/backend/data/resources.json" ]] || "$PY" "$ROOT/ml/fetch_resources.py"
  [[ -f "$ROOT/backend/data/incidents.csv" ]] || "$PY" "$ROOT/ml/generate_data.py"
  "$PY" "$ROOT/ml/train.py"
  (cd "$ROOT/frontend" && npm install && npm run build)
fi
echo "== Starting AURA-SHIELD on http://localhost:8000  (API docs: /docs)"
cd "$ROOT/backend" && exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
