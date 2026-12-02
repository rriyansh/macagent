# Mac Agent

Free, self-hosted AI agent on your MacBook (Ollama, local model), controlled from your iPhone over Tailscale. No cloud APIs, no Apple Developer account.

It can chat, list/search/read/summarize/create/move files in a workspace folder, delete with phone approval, run safe zsh commands, and drive Brave (search, read pages, download files, screenshots) using a persistent logged-in profile.

Design details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Install (on the MacBook)

```bash
git clone <your-repo-url> macagent && cd macagent
python3 make_icons.py   # creates the PWA icons
./setup.sh              # Homebrew deps, venv, .env with a random token, pulls qwen2.5:3b
```

Power settings (once, keeps the Mac awake on AC with the screen dark):

```bash
sudo pmset -c sleep 0 displaysleep 2 disksleep 0 powernap 0 womp 1
```

`run.sh` wraps the server in `caffeinate -ims` (not `-d`, so the display can still sleep and the panel does not heat up or burn in). Keep the lid open: a closed lid under load overheats this Mac.

## Tailscale

1. Install the Tailscale app on the Mac and the iPhone; sign in with the same account.
2. Admin console > DNS: enable MagicDNS and HTTPS Certificates (needed for the PWA service worker).
3. `./run.sh` runs `tailscale serve --bg 8765` and prints your `https://<mac>.<tailnet>.ts.net` URL.

## Brave login (once, at home)

```bash
./run.sh login     # sign into your sites, close the window
```

Stop the agent first: only one process can use the profile. Sessions persist for later phone tasks.

## Run

```bash
./run.sh                      # foreground
./setup.sh --launchd          # optional: start at login, restart on crash
```

Run `./run.sh` once in Terminal first and approve any macOS prompts for Documents/Desktop/Downloads access, otherwise a background start will block on a dialog nobody can click.

## iPhone

1. Open the printed URL in Safari, enter the token from `.env` (`APP_TOKEN`).
2. Share > Add to Home Screen.
3. Use the keyboard mic for dictation. Tool steps stream live; file results appear as tap-to-preview chips with Save/Share.

## Verify

```bash
.venv/bin/python -m pytest -q     # unit + agent-loop tests, no Ollama needed
./run.sh                          # in one terminal
./run.sh test                     # in another: end-to-end file create, summarize, web search, shell, delete approval
```

## Configuration (`.env`)

| Key | Default | Notes |
|---|---|---|
| `APP_TOKEN` | generated | 12+ chars required |
| `OLLAMA_MODEL` | `qwen2.5:3b` | or `llama3.2:3b` |
| `NUM_THREAD` / `NUM_CTX` | 4 / 4096 | lower threads if the fans spin up |
| `WORKSPACE` | `~/AgentWorkspace` | the only writable area |
| `READ_ROOTS` | Documents, Desktop, Downloads | read-only extras |
| `BRAVE_HEADLESS` | true | set false if headless Brave misbehaves |

## Troubleshooting

- Cannot reach the Mac: `tailscale status` on both devices; confirm `./run.sh` printed a remote URL.
- Slow first reply: the model is loading (about 10-20 s); afterwards it stays warm for 10 minutes.
- Search returns nothing: search page markup changed; the DuckDuckGo fallback is automatic, otherwise adjust selectors in `app/tools/browser.py`.
- Brave not found: set `BRAVE_PATH`.
