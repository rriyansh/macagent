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

Use it on a private network only; do not forward the port to the internet. For optional iPhone access, use a valid private HTTPS connection on your own Tailscale network. Verify the certificate before entering the token; Safari's **Add to Home Screen** makes it a PWA, not a native iOS app. Only grant macOS Accessibility, Automation, or Screen Recording permission for a feature you intend to use. Full Disk Access is not needed to start a chat.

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

GitHub Actions checks source syntax and checked-in configuration on Linux without starting tools, networking services, or a model. Phone access, native macOS permissions, and real inference require a Mac and are not covered by that check. See [architecture notes](docs/ARCHITECTURE.md) for implementation details.
