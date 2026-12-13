# Mac Agent

A self-hosted Ollama assistant for a Mac you own. It pairs a mobile web interface with a FastAPI backend and optional macOS tools. Start with chat on localhost; enable only the integrations you actually need.

![Mac Agent architecture: browser, FastAPI, local Ollama and tool policy](docs/architecture.svg)

## Quick start on macOS

You need Homebrew, Git, and a Mac that can run the configured Ollama model. The setup script creates a Python environment and a local configuration, installs missing dependencies, and pulls the configured model. Review [setup.sh](setup.sh) before running it, especially if Brave or Tailscale is not already installed.

```sh
git clone https://github.com/rriyansh/macagent.git
cd macagent
python3 make_icons.py
./setup.sh
./run.sh
```

Open the local URL printed by the launcher (normally `http://127.0.0.1:8765`). Use your own access token from `.env` in the web UI. Do not commit the file or copy the token into issue reports, screenshots, or logs.

```sh
curl --fail --silent http://127.0.0.1:8765/api/health
```

The health request checks HTTP reachability only. For an end-to-end smoke test, send a simple chat message and then ask for battery status. Stop the launcher with Ctrl+C.

## What is local, and what is optional?

| Layer | Role |
| --- | --- |
| [Web app](web/) | Chat, streamed responses, and a mobile-friendly interface. |
| [FastAPI backend](app/main.py) | Handles API requests and the chat session. |
| [Ollama](app/llm.py) | Generates responses with the model configured in `.env`. |
| [Tool policy](app/safety.py) | Checks local file paths. macOS controls depend on OS-level permissions. |

The desktop agent is loopback-only. Do not publish its port or proxy it through Tailscale or another remote service.

## iPhone companion (private HTTPS)

1. On the Mac, create a dedicated folder, such as `mkdir -p ~/MacAgentPhone`. Put only text files you want to edit from the phone there.
2. In `.env`, set `PHONE_WORKSPACE`, choose the exact bundle IDs in `PHONE_APPS`, and set a separate `PHONE_TOKEN` generated with `python3 -c 'import secrets; print(secrets.token_hex(32))'`. Keep the token private.
3. Start the separate companion with `./run.sh phone`. Use [Tailscale Serve](https://tailscale.com/kb/1312/serve) to share **only** `http://127.0.0.1:8766` on your own private tailnet, or use an equivalent authenticated private HTTPS proxy. On the Mac, `tailscale serve http://127.0.0.1:8766` keeps Serve in the foreground. Restrict tailnet access to the intended devices; never use Funnel or forward the port to the internet.
4. On your iPhone, connect to that private network, open the HTTPS URL in Safari, and enter the token. The token is held only in the current page session.

The phone can open allowlisted installed apps and preview existing UTF-8
`.txt`, `.md`, or `.csv` files at the top level of the dedicated folder.
Saving requires explicit approval and refuses a stale preview. It replaces the file with a private copy, so only use the dedicated folder for files whose ACLs or extended attributes you don’t need to preserve; there is no
shell, browser automation, delete, upload, or access to other Mac folders
through the companion. Launching an app does not remotely operate its UI.

The default phone chat uses local Ollama with the configured fast model,
streamed text, bounded history, and no tool round trips. Keep Ollama running
on loopback port 11434 and pre-pull `OLLAMA_FAST_MODEL`. Actual latency
depends on the model and Mac. To opt into NVIDIA, set
`PHONE_PROVIDER=nvidia`, `NVIDIA_API_KEY`, and `NVIDIA_MODEL` on the Mac and
restart the companion. This sends chat text and recent chat turns to NVIDIA,
never the separately opened files or the phone token. Local mode never falls
back to cloud automatically.

## Troubleshooting

- **HTTP health fails:** check the port the launcher printed and look for a startup error in `logs/server.log`.
- **Health works but chat fails:** verify Ollama is running and `ollama list` includes the exact model configured in `.env`. See [the example configuration](.env.example).
- **A native action fails:** check the relevant macOS permission. Don't grant broader access just to make other actions pass.
- **iPhone access fails:** check that both devices are signed in to your private network and that the HTTPS certificate is valid. Local chat is independent of phone access.

## Checks

```sh
bash -n setup.sh run.sh
python3 -m compileall -q app tests make_icons.py
.venv/bin/python -m pytest -q
```

GitHub Actions checks source syntax, configuration, and local-only unit tests with mock model responses on Linux. Phone access, native macOS permissions, and real inference require a Mac and are not covered by that check. See [architecture notes](docs/ARCHITECTURE.md) for implementation details.
