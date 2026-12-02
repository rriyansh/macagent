#!/usr/bin/env bash
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"

command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh" >&2; exit 1; }

PY=python3
if ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  brew install python@3.12
  PY="$(brew --prefix python@3.12)/bin/python3.12"
fi

command -v ollama >/dev/null || brew install ollama
[ -d "/Applications/Brave Browser.app" ] || brew install --cask brave-browser
[ -d "/Applications/Tailscale.app" ] || command -v tailscale >/dev/null || brew install --cask tailscale

"$PY" -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
mkdir -p logs

if [ ! -f .env ]; then
  TOKEN="$(openssl rand -hex 24)"
  sed "s/^APP_TOKEN=.*/APP_TOKEN=$TOKEN/" .env.example > .env
  chmod 600 .env
  echo "Generated access token (also stored in .env):"
  echo "  $TOKEN"
fi

MODEL="$(grep -E '^OLLAMA_MODEL=' .env | tail -1 | cut -d= -f2-)"
MODEL="${MODEL:-qwen2.5:3b}"
if ! curl -sf http://localhost:11434/api/tags >/dev/null; then
  OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 nohup ollama serve >logs/ollama.log 2>&1 &
  for _ in $(seq 1 40); do curl -sf http://localhost:11434/api/tags >/dev/null && break; sleep 1; done
fi
ollama list | awk 'NR>1{print $1}' | grep -qx "$MODEL" || ollama pull "$MODEL"

if [ "${1:-}" = "--launchd" ]; then
  PLIST="$HOME/Library/LaunchAgents/com.local.macagent.plist"
  cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.local.macagent</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>$PWD/run.sh</string></array>
<key>WorkingDirectory</key><string>$PWD</string>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><true/>
<key>ThrottleInterval</key><integer>30</integer>
<key>StandardOutPath</key><string>$PWD/logs/agent.log</string>
<key>StandardErrorPath</key><string>$PWD/logs/agent.log</string>
</dict></plist>
PLISTEOF
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load "$PLIST"
  echo "LaunchAgent installed: starts at login and restarts on crash."
fi

cat <<MSG

Setup complete. One-time power settings (run in Terminal, needs your password):
  sudo pmset -c sleep 0 displaysleep 2 disksleep 0 powernap 0 womp 1
  (-c = only while on AC power. Keep the lid OPEN: a closed lid on this Mac under CPU load overheats.)

Next:
  1. Open Tailscale, sign in, enable HTTPS in the admin console (DNS > HTTPS Certificates).
  2. ./run.sh login     # log into your sites once in Brave, then close the window
  3. ./run.sh           # start the agent
MSG
