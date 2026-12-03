# Architecture & Engineering Decisions

## Topology

```
 iPhone (Safari PWA, Home Screen)
        |  HTTPS, WireGuard-encrypted (Tailscale)
        v
 [Tailscale node on MacBook]  `tailscale serve` -> https://<mac>.<tailnet>.ts.net
        |  loopback only
        v
 FastAPI (127.0.0.1:8765)  -- bearer token, lockout, CSP
   |-- /api/chat (SSE)  -->  Agent (ReAct loop, 1 task at a time)
   |                           |-- dual-mode parser (native tools + JSON fallback)
   |                           |-- rolling memory + context pruning
   |                           `-- Ollama http://localhost:11434 (llama3.2:3b, CPU)
   |-- /api/command      -->  Shortcuts/Siri compatible command endpoint (non-streaming)
   |-- /api/confirm      -->  approval queue (deletes)
   `-- /api/file         -->  sandboxed download/preview
                                  Tools
                                  |-- fs: workspace-write, read-roots-read, CSV support, folder summary
                                  |-- shell: zsh, blocklist, timeout, nice
                                  |-- browser: Playwright -> Brave (dedicated persistent profile)
                                  `-- macapps: list/list_json/launch/focus/quit/running/info/type/hotkey/menu/windows/screenshot/open_url/applescript
                                                 over ALL installed .app bundles via osascript/System Events/
                                                 open -a (system-critical processes are protected)
   caffeinate -ims wraps the server; Ollama keeps one model resident for 10 min.
   ./run.sh test starts uvicorn, polls /api/health until ready, runs e2e, then shuts the server down.
```

## Model and Ollama parameters (2019 Intel i7, CPU/AVX2 only)

| Setting | Value | Why |
|---|---|---|
| Model | `llama3.2:3b` (Q4_K_M, ~1.9 GB) | Default local model; 3B parameter class; fits 16GB RAM easily; ~5-10 tokens/s on 2019 Intel i7 CPU; native tool calling support |
| `num_ctx` | 4096 | KV-cache and prompt-eval cost grow with context; 4k is enough for tool loops |
| `num_thread` | 4 | Leaves cores for macOS and Brave, keeps fans/thermals sane (6-core i7: raise to 6 only if cool) |
| `num_predict` | 768 | Caps runaway generations |
| `temperature` | 0.1 | Deterministic tool calls |
| `keep_alive` | 10m | Model unloads when idle, so the Mac cools down between tasks |
| `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1` | set by `run.sh` | No concurrent inference, no second model in RAM |

Additional thermal governance: one agent run at a time (global lock), shell commands run under `nice -n 10`, Brave closes after 5 idle minutes, history pruned to about half the prompt budget, tool output capped (2500 chars).

`qwen2.5:3b` and `llama2:7b` also work: set `OLLAMA_MODEL`. `llama2:7b` lacks native tool calling and the agent falls back to text-JSON parsing (slower on CPU). Any model that rejects `tools` is detected and the agent switches to text-JSON mode automatically.

## Agent engine

1. Native Ollama `tools` calling first. If the model returns text instead, the fallback parser extracts JSON from prose, code fences, `<tool_call>` tags, single-quoted dicts and trailing commas.
2. Self-correction: tool names are fuzzy-matched, argument aliases (`file` -> `path`) and types are coerced, missing arguments produce an `ERROR:` observation so the model retries; malformed attempts and empty replies get one nudge each.
3. Memory: only user/assistant turns persist between tasks (tool traces are dropped); oldest turns are pruned by token estimate; old tool observations inside a task are truncated before every model call.

## Universal macOS application control

The agent is no longer limited to Brave. `app/tools/macapps.py` discovers every installed `.app` bundle in `/Applications`, `/System/Applications`, and `~/Applications` (reading `CFBundleName`/`CFBundleIdentifier` from each `Info.plist`) and exposes:

- `list_apps` — enumerate installed apps (optionally filtered by name/bundle id/category)
- `list_apps_json` — structured JSON with running status for programmatic use
- `launch_app` — launch any app with retry + process verification (`open -a` + AppleScript fallback)
- `focus_app` — `tell application <name> to activate`
- `quit_app` — `tell application <name> to quit`
- `get_running_apps` — list currently running user applications
- `app_info` — detailed app info (bundle ID, version, path, running status)
- `run_applescript` — run AppleScript (destructive commands blocked)
- `type_text` / `hotkey` — keystrokes via System Events
- `click_menu` — menu bar navigation via System Events UI scripting
- `get_windows` — list an app's open windows
- `screenshot_app` — screen capture via `screencapture`
- `open_url` — open a URL in the default browser or a specific app

Safety guardrails:
- System-critical processes (loginwindow, Dock, Finder, SystemUIServer, WindowServer, kernel_task, launchd, spindump, sysdiagnose) can never be quit (`is_protected_app` in `app/safety.py`).
- `run_applescript` blocks destructive commands (rm, sudo, shutdown, reboot, diskutil, launchctl, chown, chmod, passwd, tmutil, crontab, redirects, curl-to-shell).
- `APP_CONTROL=true` in `.env` gates the entire app-control tool set.
- Brave/Playwright browser automation is retained alongside universal app control.

## Security model

- Network: server binds loopback; Tailscale Serve is the only way in (tailnet devices only, never the public internet). If Serve is unavailable, it binds the Tailscale IP, never `0.0.0.0`.
- Auth: random 48-hex bearer token, constant-time compare, 5-failure lockout, token stored in the PWA's localStorage (password field lets iCloud Keychain remember it).
- Files: reads limited to workspace + `READ_ROOTS`; writes, moves and deletes only inside the workspace; `/System`, `/Library`, `~/Library`, dotfiles with secrets, this project (`.env`) and the Brave profile (cookies) are always denied; paths are resolved through symlinks.
- Deletes: never executed by the model; they queue an approval card on the phone.
- Shell: blocklist (rm, sudo, interpreters, kill, osascript, protected paths, pipe-to-shell, redirects outside workspace), 60 s max timeout, output truncated, environment stripped of the token. A blocklist is defense in depth, not a sandbox: treat the agent as having the Mac user's trust level inside the workspace.
- Browser: private/loopback/tailnet addresses blocked; logins live in a dedicated Brave profile you sign into once, so no passwords are ever stored in code.
- Prompt injection: web pages and files can contain hostile instructions. The guardrails above limit the damage; do not point the agent at untrusted sites with sensitive sessions open.
