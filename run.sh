#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
usage() {
  printf '%s\n' \
    'Usage: ./run.sh [phone|login|test|install-daemon|uninstall-daemon|status|start-daemon|token-refresh]' \
    'Run with no arguments to start the desktop service. Use phone for the companion.' \
    'BYOK: ./run.sh byok-demo | byok-fixture --help | byok-menu [--check]'
}

# The opt-in BYOK commands run without reading legacy config or starting Ollama.
byok_python() {
  if [ -x .venv/bin/python ]; then
    exec .venv/bin/python "$@"
  fi
  exec python3 "$@"
}

case "${1:-}" in
  byok-demo)
    if (( $# != 1 )); then usage >&2; exit 2; fi
    byok_python -m app.live_session.demo
    ;;
  byok-fixture)
    shift
    byok_python -m app.live_session.smoke "$@"
    ;;
  byok-menu)
    shift
    if (( $# > 1 )) || { (( $# == 1 )) && [ "$1" != "--check" ]; }; then
      usage >&2
      exit 2
    fi
    if [ "$(uname -s)" != "Darwin" ]; then
      echo 'The native menu app requires macOS. Use ./run.sh byok-demo for the offline core.' >&2
      exit 1
    fi
    if ! command -v swift >/dev/null 2>&1; then
      echo 'Install Xcode Command Line Tools to run the native menu app.' >&2
      exit 1
    fi
    exec swift run --package-path native/menubar SkydiveMenu "$@"
    ;;
esac

if (( $# > 1 )); then
  usage >&2
  exit 2
fi

case "${1:-}" in
  -h|--help|help) usage; exit 0 ;;
  ''|phone|login|test|install-daemon|uninstall-daemon|status|start-daemon|token-refresh) ;;
  *) printf '%s\n' 'Unknown launcher command.' >&2; usage >&2; exit 2 ;;
esac

# Phase 1 replaces no tools. Only an opt-in, no-argument launch runs the canned preview.
if [ "$#" -eq 0 ] && [ "${SKYDIVE_ENGINE:-off}" != "off" ]; then
  if [ -x .venv/bin/python ]; then
    exec .venv/bin/python -m app.engine.skydive_adapter
  fi
  exec python3 -m app.engine.skydive_adapter
fi

export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Tailscale.app/Contents/MacOS:$PATH"
[ -f .env ] || { echo "Missing .env - run ./setup.sh first" >&2; exit 1; }
[ -d .venv ] || { echo "Missing .venv - run ./setup.sh first" >&2; exit 1; }

cfg() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true; }
PORT="$(cfg PORT)"; PORT="${PORT:-8765}"
MODEL="$(cfg OLLAMA_MODEL)"; MODEL="${MODEL:-qwen3:4b}"
OLLAMA_URL="$(cfg OLLAMA_URL)"; OLLAMA_URL="${OLLAMA_URL:-http://localhost:11434}"

# Phone mode never exposes the full desktop agent or starts desktop tools.
if [ "${1:-}" = "phone" ]; then
  PHONE_PORT="$(cfg PHONE_PORT)"; PHONE_PORT="${PHONE_PORT:-8766}"
  echo "MacAgent phone companion: http://127.0.0.1:$PHONE_PORT (loopback only)"
  exec .venv/bin/python -m uvicorn app.phone:app --host 127.0.0.1 --port "$PHONE_PORT"
fi

if lsof -ti:"$PORT" >/dev/null 2>&1; then
  echo "Port $PORT is already in use. Stop the known server or choose another PORT in .env." >&2
  exit 1
fi

# --- Hardware-aware model recommendation ---
RAM_BYTES=$(sysctl -n hw.memsize 2>/dev/null || echo "0")
RAM_GB=$((RAM_BYTES / 1024 / 1024 / 1024))
CHIP=$(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo "unknown")
MACOS_VER=$(sw_vers -productVersion 2>/dev/null || echo "unknown")
echo "Mac Agent | hardware: ${CHIP} | ${RAM_GB}GB RAM | macOS ${MACOS_VER}"
SUGGESTED_MODEL="$(.venv/bin/python scripts/ollama_model.py --tag-only 2>/dev/null || true)"
if [ -n "$SUGGESTED_MODEL" ]; then
  echo "Suggested local Qwen3 tag: $SUGGESTED_MODEL (current workload and context size affect fit)"
fi
echo "Configured model: $MODEL"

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
ollama_ready() {
  curl --connect-timeout 1 --max-time 2 -fsS "$OLLAMA_URL/api/tags" >/dev/null 2>&1
}
if ! ollama_ready; then
  echo "Starting Ollama..."
  case "$(cfg OLLAMA_FLASH_ATTN)" in
    0|false|no) FLASH_ATTENTION=0 ;;
    *) FLASH_ATTENTION=1 ;;
  esac
  case "$(cfg OLLAMA_WARM_REASONING)" in
    1|true|yes) LOADED_MODELS=2 ;;
    *) LOADED_MODELS=1 ;;
  esac
  OLLAMA_FLASH_ATTENTION="$FLASH_ATTENTION" OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS="$LOADED_MODELS" \
    nohup ollama serve >logs/ollama.log 2>&1 &
  for _ in $(seq 1 40); do ollama_ready && break; sleep 1; done
fi
ollama_ready || { echo "Ollama did not start; see logs/ollama.log" >&2; exit 1; }
ollama list | awk 'NR>1{print $1}' | grep -qx "$MODEL" || { echo "Model $MODEL not installed. Run: ollama pull $MODEL" >&2; exit 1; }

# Keep legacy desktop endpoints off the network. Share only the phone port.
BIND_HOST="127.0.0.1"
HEALTH_URL="http://127.0.0.1:$PORT/api/health"
echo "Mac Agent | model=$MODEL | local=http://127.0.0.1:$PORT"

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
    trap 'kill "$SERVER_PID" 2>/dev/null || true; wait "$SERVER_PID" 2>/dev/null || true' EXIT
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
  '')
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

esac
