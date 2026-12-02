#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Tailscale.app/Contents/MacOS:$PATH"
[ -f .env ] || { echo "Missing .env - run ./setup.sh first" >&2; exit 1; }
[ -d .venv ] || { echo "Missing .venv - run ./setup.sh first" >&2; exit 1; }

cfg() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true; }
PORT="$(cfg PORT)"; PORT="${PORT:-8765}"
MODEL="$(cfg OLLAMA_MODEL)"; MODEL="${MODEL:-qwen2.5:3b}"
OLLAMA_URL="$(cfg OLLAMA_URL)"; OLLAMA_URL="${OLLAMA_URL:-http://localhost:11434}"
BIND_HOST="$(cfg BIND_HOST)"; BIND_HOST="${BIND_HOST:-127.0.0.1}"
mkdir -p logs
# shellcheck disable=SC1091
source .venv/bin/activate

case "${1:-}" in
  login) exec python -m app.brave_login ;;
  test) exec python tests/e2e.py ;;
esac

if ! curl -sf "$OLLAMA_URL/api/tags" >/dev/null; then
  echo "Starting Ollama..."
  OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 nohup ollama serve >logs/ollama.log 2>&1 &
  for _ in $(seq 1 40); do curl -sf "$OLLAMA_URL/api/tags" >/dev/null && break; sleep 1; done
fi
curl -sf "$OLLAMA_URL/api/tags" >/dev/null || { echo "Ollama did not start; see logs/ollama.log" >&2; exit 1; }
ollama list | awk 'NR>1{print $1}' | grep -qx "$MODEL" || ollama pull "$MODEL"

TS_URL=""
if command -v tailscale >/dev/null && tailscale status >/dev/null 2>&1; then
  if tailscale serve --bg "$PORT" >/dev/null 2>&1; then
    BIND_HOST="127.0.0.1"
    TS_URL="https://$(tailscale status --json | python -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
    trap 'tailscale serve reset >/dev/null 2>&1 || true' EXIT
  else
    TS_IP="$(tailscale ip -4 | head -1)"
    BIND_HOST="$TS_IP"
    TS_URL="http://$TS_IP:$PORT"
    echo "tailscale serve unavailable (enable HTTPS certificates in the admin console); using plain HTTP over the tailnet." >&2
  fi
else
  echo "Tailscale is not running: server stays on 127.0.0.1 (no remote access)." >&2
fi

echo "Mac Agent | model=$MODEL | local=http://127.0.0.1:$PORT | remote=${TS_URL:-none}"
caffeinate -ims python -m uvicorn app.main:app --host "$BIND_HOST" --port "$PORT" --log-level warning
