# Mac Agent

Free, self-hosted AI agent on your MacBook (Ollama, local model), controlled from your iPhone over Tailscale. No cloud APIs, no Apple Developer account.

It can chat, list/search/read/summarize/create/move files in a workspace folder, delete with phone approval, run safe zsh commands, drive Brave (search, read pages, download files, screenshots) using a persistent logged-in profile, and — new — control **any installed macOS application** (Finder, Terminal, Notes, Safari, Chrome, VS Code, Music, Mail, Messages, Preview, etc.) via AppleScript / System Events / `open -a`.

Design details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Install (on the MacBook)

```bash
git clone <your-repo-url> macagent && cd macagent
python3 make_icons.py   # creates the PWA icons
./setup.sh              # Homebrew deps, venv, .env with a random token, pulls llama3.2:3b
```

## Required macOS permissions

Before remote control works reliably, grant these in **System Settings > Privacy & Security**:

| Permission | Grant to | Why |
|---|---|---|
| Accessibility | Terminal (or iTerm), and the app you run the agent from | System Events UI scripting (focus, click menu, type, hotkey) |
| Automation | Terminal (or iTerm) | AppleScript control of other apps |
| Full Disk Access | Terminal (or iTerm) | Read/write files outside the default sandbox (optional; workspace + READ_ROOTS work without it) |

On first run you may also be prompted to allow Screen Recording for `screenshot_app`. System-critical processes (loginwindow, Dock, Finder, WindowServer, kernel_task, etc.) can never be quit by the agent.

## Power settings (once, keeps the Mac awake on AC with the screen dark)

```bash
sudo pmset -c sleep 0 displaysleep 2 disksleep 0 powernap 0 womp 1
```

`run.sh` wraps the server in `caffeinate -ims`. Keep the lid open: a closed lid under load overheats this 2019 Intel MacBook Pro.

## Tailscale

1. Install the Tailscale app on the Mac and the iPhone; sign in with the same account.
2. Admin console > DNS: enable MagicDNS and HTTPS Certificates (needed for the PWA service worker).
3. `./run.sh` runs `tailscale serve --bg 8765` and prints your `https://<mac>.<tailnet>.ts.net` URL.

## Brave login (once, at home)

```bash
./run.sh login     # sign into your sites in Brave, then close the window
```

Stop the agent first: only one process can use the Brave profile. Sessions persist for later phone tasks.

## Run

```bash
./run.sh                      # foreground (blocks)
./setup.sh --launchd          # optional: start at login, restart on crash
```

Run `./run.sh` once in Terminal first and approve any macOS prompts for Documents/Desktop/Downloads access, otherwise a background start will block on a dialog nobody can click.

## Verify (edit-test-push)

```bash
.venv/bin/python -m pytest -q     # unit + agent-loop tests, no Ollama needed
./run.sh                          # in one terminal: start the server
./run.sh test                     # in another: health, file create/summarize, web search, shell,
                                   # multi-app discovery, delete approval
```

`./run.sh test` starts uvicorn in the background, polls `/api/health` until the server is bound and healthy, runs `tests/e2e.py`, then shuts the server down gracefully — so you never hit `Connection refused` on a cold port.

## iPhone

1. Open the printed URL in Safari, enter the token from `.env` (`APP_TOKEN`).
2. Share > Add to Home Screen.
3. Use the keyboard mic for dictation. Tool steps stream live; file results appear as tap-to-preview chips with Save/Share.

### iPhone — Apple Shortcuts & Siri

The `/api/command` endpoint accepts a plain text command and returns the agent's output, making it compatible with iPhone Apple Shortcuts and Siri:

```
POST /api/command
Headers: Authorization: Bearer <APP_TOKEN>
Body: {"command": "What is the weather in Cupertino?", "session_id": "shortcuts-session"}
Response: {"ok": true, "output": "..."}
```

In Shortcuts, use "Get Contents of URL" with the POST method, your Bearer token, and a JSON body. The `output` field contains the agent's response.

### Multi-app control from the iPhone

Ask the agent (by voice or text) to control any installed app, e.g.:

- "List the applications installed on this Mac."
- "Open Notes and write a new note."
- "Bring Safari to the front."
- "Quit Music."
- "Type 'hello world' into the focused app."
- "Press cmd+space."
- "Click the File menu in TextEdit."
- "Take a screenshot."

### Enhanced macOS app control

The agent now discovers all installed `.app` bundles with full metadata (bundle ID, version, category, running status) and supports:

- **`list_apps`** — plain-text list of installed apps (optionally filtered by name/category)
- **`list_apps_json`** — structured JSON with running status for programmatic use
- **`launch_app`** — launch any app with retry + process verification (e.g. "open Notes", "launch Chrome")
- **`focus_app`** — bring an app to the foreground
- **`quit_app`** — quit an app (system-critical processes protected)
- **`get_running_apps`** — list currently running user applications
- **`app_info`** — detailed info about a specific app (bundle ID, version, path, running status)
- **`type_text`** / **`hotkey`** — keystrokes and keyboard shortcuts via System Events
- **`click_menu`** — menu bar navigation via UI scripting
- **`get_windows`** — list an app's open windows
- **`screenshot_app`** — screen capture
- **`open_url`** — open a URL in the default browser or a specific app
- **`run_applescript`** — run AppleScript (destructive commands blocked)

App name matching is fuzzy: "notes", "notes.app", "chrome", "vscode" all resolve to the correct `.app` bundle.

System-critical processes (loginwindow, Dock, Finder, WindowServer, kernel_task, etc.) can never be quit. Destructive AppleScript is blocked.

## Configuration (`.env`)

| Key | Default | Notes |
|---|---|---|
| `APP_TOKEN` | generated | 12+ chars required |
| `OLLAMA_MODEL` | `llama3.2:3b` | or `llama2:7b`, `qwen2.5:3b` |
| `NUM_THREAD` / `NUM_CTX` | 4 / 4096 | lower threads if the fans spin up |
| `WORKSPACE` | `~/AgentWorkspace` | the only writable area |
| `READ_ROOTS` | Documents, Desktop, Downloads | read-only extras |
| `BRAVE_HEADLESS` | true | set false if headless Brave misbehaves |
| `APP_CONTROL` | true | set false to disable universal macOS app control |

## Troubleshooting

- Cannot reach the Mac: `tailscale status` on both devices; confirm `./run.sh` printed a remote URL.
- Slow first reply: the model is loading (about 10-20 s); afterwards it stays warm for 10 minutes.
- Search returns nothing: search page markup changed; the DuckDuckGo fallback is automatic, otherwise adjust selectors in `app/tools/browser.py`.
- Brave not found: set `BRAVE_PATH`.
- App control not working: grant Accessibility + Automation to Terminal in System Settings; confirm `APP_CONTROL=true`; check `logs/server.log`.
- `Connection refused` on `./run.sh test`: should no longer happen — `run.sh` starts the server and polls `/api/health` before running `tests/e2e.py`.
