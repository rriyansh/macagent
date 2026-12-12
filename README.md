# Mac Agent: Self-Hosted Ollama Assistant for macOS

Mac Agent runs a local language model on a Mac with Ollama and provides a mobile-first web interface you can open from your iPhone over Tailscale. It supports chat, macOS app control, system status, and file search. Use it on your own Mac and private network.

The agent chats, manages files, controls macOS applications, monitors system metrics (battery, hardware info), searches for files autonomously, runs safe terminal commands, drives Brave Browser, and integrates with iPhone Apple Shortcuts and Siri — all from a mobile-first PWA.

---

## Workflow preview

![Mac Agent architecture: private PWA client, FastAPI session, local Ollama, policy and response](docs/architecture.svg)

The diagram is an architecture illustration, not a screenshot. The [architecture notes](docs/ARCHITECTURE.md) cover internals; for current defaults, use [the configuration loader](app/config.py) and [the launcher](run.sh).

```mermaid
flowchart LR
  A["Owner's browser or installed PWA"] --> B["FastAPI authentication and session"]
  B --> C["Local Ollama inference"]
  C --> D{"Tool needed?"}
  D -->|No| G["Stream response"]
  D -->|Yes| F["Validate against device policy and approval rules"]
  F --> C
```

**First-run preview:** start on the Mac locally, confirm the health endpoint returns `{"ok":true}`, then open the printed local address and ask “What is my battery percentage?” This is a read-only end-to-end check. Before connecting from a phone, verify that the private HTTPS address matches your own Mac and that Safari shows a valid certificate.

```sh
curl --fail --silent http://127.0.0.1:8765/api/health
```

The health endpoint checks that the HTTP service is running; it does not establish that Ollama, phone access or native macOS actions are working.

## Core Capabilities

### 1. Conversational AI Assistant
- Natural, fluid, human-like conversation via voice dictation or text
- Direct, clean, human-readable text responses — never JSON unless explicitly requested
- Warm, polite, proactive tone optimized for phone screens

### 2. macOS Application Control (Universal)
Control **every installed macOS application**, not just Brave. The agent discovers all `.app` bundles in `/Applications`, `/System/Applications`, and `~/Applications` with full metadata (bundle ID, version, category, running status).

| Tool | What it does |
|---|---|
| `list_apps` | Plain-text list of installed apps (filter by name/category) |
| `list_apps_json` | Structured JSON with running status for programmatic use |
| `launch_app` | Launch any app with retry + process verification |
| `focus_app` | Bring an app to the foreground |
| `quit_app` | Quit an app (system-critical processes protected) |
| `get_running_apps` | List currently running user applications |
| `app_info` | Detailed app info (bundle ID, version, path, running status) |
| `type_text` | Type text into the focused application |
| `hotkey` | Press keyboard shortcuts (e.g. `cmd+space`) |
| `click_menu` | Click menu bar items via System Events UI scripting |
| `get_windows` | List an app's open windows |
| `screenshot_app` | Capture the screen |
| `open_url` | Open a URL in the default browser or a specific app |
| `run_applescript` | Run AppleScript (destructive commands blocked) |

App name matching is fuzzy: `"notes"`, `"notes.app"`, `"chrome"`, `"vscode"` all resolve to the correct `.app` bundle.

**Protected processes:** `loginwindow`, `Dock`, `Finder`, `SystemUIServer`, `WindowServer`, `kernel_task`, `launchd`, `spindump`, `sysdiagnose` can never be quit by the agent.

### 3. macOS System Metrics
Monitor and report system-level information:

| Tool | What it does |
|---|---|
| `battery_status` | Current battery percentage, charging state, time remaining |
| `system_info` | macOS version, model, processor, memory |

### 4. File Management with Deep Search
Work inside a sandboxed workspace (`~/AgentWorkspace` by default) plus read-only access to Documents, Desktop, and Downloads.

| Tool | What it does |
|---|---|
| `list_dir` | List folder tree (depth 1–4) |
| `search_files` | Find files by name and/or extension |
| `read_file` | Read text, PDF, Markdown, code, CSV files |
| `summarize_file` | LLM summary of a file |
| `summarize_folder` | LLM summary of a folder tree |
| `make_dir` | Create folders |
| `write_file` | Create/overwrite/append files |
| `move_path` | Move/rename files |
| `delete_path` | Delete files (requires phone approval) |

**Deep file search:** If you mention a filename without a path, the agent autonomously searches the file system to locate it, then reads its contents — you never need to provide a full path.

### 5. Terminal Execution
Run safe zsh/bash commands with:
- Timeouts and output truncation
- Destructive command blacklist (`rm -rf /`, `sudo`, interpreters, kill, pipe-to-shell, etc.)
- Commands run under `nice -n 10` for thermal safety

### 6. Brave Browser Automation
Persistent Brave profile with Playwright:
- Web search and page reading
- File downloads and screenshots
- Persistent logins (sign in once via `./run.sh login`)

### 7. iPhone Remote Control
- **Safari PWA:** Add to Home Screen, full-screen mobile app, voice dictation, live tool-step streaming
- **Apple Shortcuts & Siri:** `/api/command` endpoint accepts plain text commands via POST with Bearer token
- **Real-time feedback:** Tool execution steps stream live; file results appear as tap-to-preview chips

---

## Install (on the MacBook)

```bash
git clone https://github.com/rriyansh/macagent.git
cd macagent
python3 make_icons.py      # creates the PWA icons
./setup.sh                 # Homebrew deps, venv, .env with a random token, pulls llama3.2:3b
```

`./setup.sh` will print your access token. Save it — you need it on the iPhone.

## Required macOS Permissions

Grant these in **System Settings > Privacy & Security** to Terminal (or iTerm):

| Permission | Why |
|---|---|
| Accessibility | System Events UI scripting (focus, click menu, type, hotkey) |
| Automation | AppleScript control of other applications |
| Full Disk Access | File access outside workspace (optional; workspace + READ_ROOTS work without it) |
| Screen Recording | Required for `screenshot_app` |

## Power Settings (AC power only)

```bash
sudo pmset -c sleep 0 displaysleep 2 disksleep 0 powernap 0 womp 1
```

Keep the lid open — a closed lid under CPU load can overheat this 2019 Intel MacBook Pro.

## Tailscale Setup

1. Install Tailscale on Mac and iPhone; sign in with the same account
2. In Tailscale Admin Console (login.tailscale.com) → DNS:
   - Enable **MagicDNS**
   - Enable **HTTPS Certificates** (required for PWA service worker)
3. Verify both devices are online: `tailscale status`

## Launch the Server

```bash
./run.sh
```

Output:
```
Mac Agent | model=qwen3:4b | local=http://127.0.0.1:8765 | remote=https://<mac>.<tailnet>.ts.net
```

Press `Ctrl+C` to stop.

Optional auto-start at login:
```bash
./setup.sh --launchd
```

## Verify (edit-test-push)

```bash
.venv/bin/python -m pytest -q     # unit + agent-loop tests (no Ollama needed)
./run.sh                          # start the server in one terminal
./run.sh test                     # run e2e suite in another
```

`./run.sh test` starts uvicorn, polls `/api/health` until ready, runs `tests/e2e.py`, then shuts down gracefully — no `Connection refused` on cold ports.

## iPhone Setup

1. On iPhone, open Safari → `https://<mac>.<tailnet>.ts.net`
2. If Safari reports a certificate problem, stop and fix the private HTTPS endpoint before entering the token.
3. Enter the `APP_TOKEN` from `.env`
4. Tap **Share > Add to Home Screen**
5. Open "Mac Agent" from Home Screen

## iPhone — Commands to Try

**Conversational:**
- "Hello, how are you?"
- "What can you help me with?"
- "Tell me a joke."

**System metrics:**
- "What is my battery percentage?"
- "Tell me about this Mac's system information."

**App control:**
- "List the applications installed on this Mac."
- "Open Notes."
- "Bring Safari to the front."
- "Get detailed info about the Notes application."
- "List currently running applications."
- "Quit Music."
- "Type 'hello world' into the focused app."
- "Press cmd+space."
- "Take a screenshot."
- "Open https://example.com."

**File management:**
- "Create a file named notes.txt containing: Hello from iPhone."
- "Find and read the file named notes.txt." (agent searches autonomously)
- "Read the file notes.txt and summarize it."
- "Summarize the contents of my workspace folder."
- "Delete the file notes.txt." (phone approval required)

**Web & terminal:**
- "Search the web for 'WireGuard VPN'."
- "Run uptime."

System-critical processes cannot be quit. Destructive AppleScript is blocked. Deletes require phone approval.

## iPhone — Apple Shortcuts & Siri

Use the `/api/command` endpoint:

```
POST /api/command
Headers: Authorization: Bearer <APP_TOKEN>
Body: {"command": "What is my battery percentage?", "session_id": "shortcuts-session"}
Response: {"ok": true, "output": "Battery: 87% (charging)"}
```

In Shortcuts: "Get Contents of URL" → POST method → add Bearer header → JSON body → read the `output` field.

## Configuration (`.env`)

| Key | Default | Notes |
|---|---|---|
| `APP_TOKEN` | generated | 12+ chars required |
| `OLLAMA_MODEL` | `llama3.2:3b` | or `llama2:7b`, `qwen2.5:3b` |
| `NUM_THREAD` / `NUM_CTX` | 4 / 4096 | lower threads if fans spin up |
| `NUM_PREDICT` | 768 | caps runaway generations |
| `KEEP_ALIVE` | 10m | model unloads when idle |
| `MAX_STEPS` | 8 | max tool steps per task |
| `WORKSPACE` | `~/AgentWorkspace` | only writable area |
| `READ_ROOTS` | Documents, Desktop, Downloads | read-only extras |
| `BRAVE_HEADLESS` | true | set false if headless Brave misbehaves |
| `APP_CONTROL` | true | set false to disable macOS app control |

## Security Model

- **Network:** Server binds loopback only; Tailscale Serve is the only entry point (tailnet devices, never public internet)
- **Auth:** Random bearer token, constant-time comparison, 5-failure lockout
- **Files:** Writes/moves/deletes only inside workspace; `/System`, `/Library`, `~/Library`, dotfiles, `.env`, Brave profile are always denied
- **Deletes:** Never executed by the model — queue an approval card on the phone
- **Shell:** Blocklist for destructive commands, 60s timeout, output truncated, token stripped from environment
- **Browser:** Private/loopback/tailnet addresses blocked; dedicated Brave profile for logins

## Troubleshooting

| Issue | Fix |
|---|---|
| iPhone can't reach Mac | `tailscale status` on both devices; confirm remote URL printed by `./run.sh` |
| "Connection Not Private" | Safari → Details → Visit Website (Tailscale self-signed cert) |
| App control not working | Grant Accessibility + Automation to Terminal; confirm `APP_CONTROL=true` |
| Battery/system info fails | Grant Accessibility to Terminal; check `logs/server.log` |
| Slow first reply | Model is loading (~10–20s); stays warm for 10 minutes |
| `Connection refused` on `./run.sh test` | Should not happen — `run.sh` starts server and health-polls before tests |

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for detailed design decisions.

---

**Repository:** https://github.com/rriyansh/macagent
