#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Tailscale.app/Contents/MacOS:$PATH"
[ -f .env ] || { echo "Missing .env - run ./setup.sh first" >&2; exit 1; }
[ -d .venv ] || { echo "Missing .venv - run ./setup.sh first" >&2; exit 1; }

cfg() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true; }
PORT="$(cfg PORT)"; PORT="${PORT:-8765}"
MODEL="$(cfg OLLAMA_MODEL)"; MODEL="${MODEL:-qwen3:4b}"
OLLAMA_URL="$(cfg OLLAMA_URL)"; OLLAMA_URL="${OLLAMA_URL:-http://localhost:11434}"

# --- Port conflict detection: kill existing process on PORT or exit with clear message ---
if lsof -ti:"$PORT" >/dev/null 2>&1; then
  echo "Port $PORT is already in use. Killing existing process..."
  lsof -ti:"$PORT" | xargs -r kill -9 2>/dev/null
  sleep 1
  if lsof -ti:"$PORT" >/dev/null 2>&1; then
    echo "ERROR: Could not free port $PORT. Another process may be using it." >&2
    echo "       Run: lsof -ti:$PORT | xargs kill -9" >&2
    exit 1
  fi
  echo "Port $PORT freed."
fi

# --- Hardware-aware model recommendation ---
RAM_BYTES=$(sysctl -n hw.memsize 2>/dev/null || echo "0")
RAM_GB=$((RAM_BYTES / 1024 / 1024 / 1024))
CHIP=$(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo "unknown")
MACOS_VER=$(sw_vers -productVersion 2>/dev/null || echo "unknown")
echo "Mac Agent | hardware: ${CHIP} | ${RAM_GB}GB RAM | macOS ${MACOS_VER}"
if [ "$RAM_GB" -le 8 ]; then
  echo "Recommendation: qwen3:4b (Q4) or llama3.2:3b — safe for 8GB RAM"
elif [ "$RAM_GB" -le 16 ]; then
  echo "Recommendation: qwen3:8b or llama3.1:8b — fits 16GB RAM"
else
  echo "Recommendation: gpt-oss:20b or llama3.1:70b (Q4) — fits 32GB+ RAM"
fi
echo "Configured model: $MODEL"
if [ "$RAM_GB" -le 8 ] && [ "$MODEL" != "qwen3:4b" ] && [ "$MODEL" != "llama3.2:3b" ]; then
  echo "WARNING: $MODEL may be too large for 8GB RAM. Consider: ollama pull qwen3:4b" >&2
fi

# --- Instant Access Token: generate on first run, print to console ---
TOKEN_DIR="$HOME/.macagent"
TOKEN_HASH_FILE="$TOKEN_DIR/token.hash"
mkdir -p "$TOKEN_DIR"
CURRENT_TOKEN="$(cfg APP_TOKEN)"
if [ -z "$CURRENT_TOKEN" ] || [ "$CURRENT_TOKEN" = "change-me" ]; then
  GENERATED_TOKEN="$(openssl rand -hex 32)"
  # Store SHA-256 hash for verification
  echo -n "$GENERATED_TOKEN" | shasum -a 256 | awk '{print $1}' > "$TOKEN_HASH_FILE"
  echo ""
  echo "═══════════════════════════════════════════════════════════════"
  echo "  MacAgent Access Token (COPY THIS — printed only once):"
  echo ""
  echo "  $GENERATED_TOKEN"
  echo ""
  echo "  Expires: 30 days"
  echo "  Use:   Authorization: Bearer $GENERATED_TOKEN"
  echo "  Refresh: ./run.sh token-refresh"
  echo "═══════════════════════════════════════════════════════════════"
  echo ""
else
  echo "Access token: (stored in .env)"
fi
mkdir -p logs
# shellcheck disable=SC1091
source .venv/bin/activate

# --- Ollama lifecycle: start if needed, wait, ensure the model is present ---
if ! curl -sf "$OLLAMA_URL/api/tags" >/dev/null 2>&1; then
  echo "Starting Ollama..."
  OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 nohup ollama serve >logs/ollama.log 2>&1 &
  for _ in $(seq 1 40); do curl -sf "$OLLAMA_URL/api/tags" >/dev/null 2>&1 && break; sleep 1; done
fi
curl -sf "$OLLAMA_URL/api/tags" >/dev/null 2>&1 || { echo "Ollama did not start; see logs/ollama.log" >&2; exit 1; }
ollama list | awk 'NR>1{print $1}' | grep -qx "$MODEL" || { echo "Model $MODEL not installed. Run: ollama pull $MODEL" >&2; exit 1; }

# --- Warm-up both models so first user request is sub-second ---
FAST_MODEL="${OLLAMA_FAST_MODEL:-qwen3:4b}"
REASONING_MODEL="${OLLAMA_REASONING_MODEL:-qwen3:4b}"
FALLBACK_MODEL="${OLLAMA_FALLBACK_MODEL:-llama3.2:3b}"
for WM in "$MODEL" "$FAST_MODEL" "$REASONING_MODEL" "$FALLBACK_MODEL"; do
  ollama list | awk 'NR>1{print $1}' | grep -qx "$WM" || continue
  curl -sf "$OLLAMA_URL/api/generate" -d "{\"model\":\"$WM\",\"prompt\":\"\",\"keep_alive\":\"${OLLAMA_KEEP_ALIVE:-30m}\"}" >/dev/null 2>&1 &
done
wait

# --- Tailscale: remote access via tailscale serve; loopback stays 127.0.0.1 ---
BIND_HOST="127.0.0.1"
TS_URL=""
if command -v tailscale >/dev/null 2>&1 && tailscale status >/dev/null 2>&1; then
  if tailscale serve --bg "$PORT" >/dev/null 2>&1; then
    BIND_HOST="127.0.0.1"
    TS_URL="https://$(tailscale status --json | python -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null)"
    trap 'tailscale serve reset >/dev/null 2>&1 || true' EXIT
  else
    TS_IP="$(tailscale ip -4 | head -1)"
    BIND_HOST="${TS_IP:-127.0.0.1}"
    TS_URL="http://${BIND_HOST}:$PORT"
    echo "tailscale serve unavailable; using plain HTTP over the tailnet at $TS_URL." >&2
  fi
else
  echo "Tailscale is not running: local access only (127.0.0.1)." >&2
fi

HEALTH_URL="http://127.0.0.1:$PORT/api/health"
echo "Mac Agent | model=$MODEL | local=http://127.0.0.1:$PORT | remote=${TS_URL:-none}"

case "${1:-}" in
  login)
    exec python -m app.brave_login
    ;;
  test)
    # Start the API server in the background, wait until /api/health answers,
    # run the e2e suite, then shut the server down gracefully. The server must be
    # bound before tests run: previously ./run.sh test exec'd into e2e.py without
    # starting uvicorn, causing httpx.ConnectError: Connection refused.
    caffeinate -ims python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --log-level warning >logs/server.log 2>&1 &
    SERVER_PID=$!
    trap 'kill "$SERVER_PID" 2>/dev/null || true; wait "$SERVER_PID" 2>/dev/null || true; tailscale serve reset >/dev/null 2>&1 || true' EXIT
    # Health-check polling so tests never hit a cold port.
    for _ in $(seq 1 60); do
      curl -sf "$HEALTH_URL" >/dev/null 2>&1 && break
      if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "Server exited before becoming healthy; see logs/server.log" >&2
        cat logs/server.log >&2 2>/dev/null || true
        exit 1
      fi
      sleep 1
    done
    curl -sf "$HEALTH_URL" >/dev/null 2>&1 || { echo "Server did not become healthy; see logs/server.log" >&2; cat logs/server.log >&2 2>/dev/null || true; exit 1; }
    echo "Server healthy on $HEALTH_URL"
    set +e
    python tests/e2e.py
    STATUS=$?
    set -e
    exit $STATUS
    ;;
  *)
    exec caffeinate -ims python -m uvicorn app.main:app --host "$BIND_HOST" --port "$PORT" --log-level warning
    ;;

  install-daemon)
    PLIST_DIR="$HOME/Library/LaunchAgents"
    PLIST_FILE="$PLIST_DIR/com.macagent.plist"
    LOG_DIR="$HOME/Library/Logs"
    mkdir -p "$PLIST_DIR" "$LOG_DIR"
    cat > "$PLIST_FILE" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.macagent</string>
    <key>ProgramArguments</key>
    <array>
        <string>$(pwd)/run.sh</string>
        <string>start-daemon</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>$LOG_DIR/macagent.log</string>
    <key>StandardErrorPath</key>
    <string>$LOG_DIR/macagent.log</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>
</dict>
</plist>
PLIST
    launchctl load "$PLIST_FILE" 2>/dev/null || true
    echo "Daemon installed: $PLIST_FILE"
    echo "Logs: $LOG_DIR/macagent.log"
    echo "Start with: launchctl start com.macagent"
    ;;

  uninstall-daemon)
    PLIST_FILE="$HOME/Library/LaunchAgents/com.macagent.plist"
    launchctl unload "$PLIST_FILE" 2>/dev/null || true
    rm -f "$PLIST_FILE"
    echo "Daemon uninstalled."
    ;;

  status)
    if launchctl list com.macagent >/dev/null 2>&1; then
      echo "Daemon: loaded (com.macagent)"
    else
      echo "Daemon: not loaded"
    fi
    if curl -sf "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
      echo "Server: healthy on http://127.0.0.1:$PORT/api/health"
    else
      echo "Server: not responding"
    fi
    if pgrep -f "uvicorn app.main:app" >/dev/null 2>&1; then
      echo "Process: running"
    else
      echo "Process: not running"
    fi
    ;;

  start-daemon)
    exec caffeinate -dims python -m uvicorn app.main:app --host "$BIND_HOST" --port "$PORT" --log-level warning
    ;;

  token-refresh)
    GENERATED_TOKEN="$(openssl rand -hex 32)"
    TOKEN_HASH_FILE="$HOME/.macagent/token.hash"
    echo -n "$GENERATED_TOKEN" | shasum -a 256 | awk '{print $1}' > "$TOKEN_HASH_FILE"
    echo ""
    echo "═══════════════════════════════════════════════════════════════"
    echo "  New MacAgent Access Token (COPY THIS — printed only once):"
    echo ""
    echo "  $GENERATED_TOKEN"
    echo ""
    echo "  Expires: 30 days"
    echo "  Use:   Authorization: Bearer $GENERATED_TOKEN"
    echo "═══════════════════════════════════════════════════════════════"
    echo ""
    ;;

  *)
    echo "Usage: ./run.sh [login|test|install-daemon|uninstall-daemon|status|start-daemon|token-refresh]"
    exit 1
    ;;
esac
