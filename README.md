# Mac Agent

A self-hosted assistant for a Mac you own. Chat with Ollama, work with a
dedicated local workspace, and use a separate iPhone companion over your
private Tailscale network. The desktop agent and phone companion have
different permissions and separate pairing tokens.

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/architecture.svg">
  <img src="docs/architecture.gif" alt="Two separate services on the Mac. The phone reaches only its loopback service through private Tailscale Serve. The desktop browser connects locally to the agent, Ollama, and approval-gated tools.">
</picture>

[Static architecture](docs/architecture.svg) · [How it works](docs/ARCHITECTURE.md) · [Skydive workflow comparison](docs/SKYDIVE_WORKFLOW.md) · [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md)

## What you can do

| Surface | Available features | What stays off by default or out of scope |
| --- | --- | --- |
| **Desktop** | Stream Ollama replies; read and summarize workspace files; propose supported app and file actions; review changes before they run. | Raw shell, arbitrary AppleScript, and keyboard injection are not exposed to the desktop chat model. |
| **iPhone companion** | Text chat, app catalog and icons, allowlisted launches, fixed quick actions, app status, and an aggregate health view. | Phone chat has no desktop tools. No full-desktop mirroring, remote keyboard, or public endpoint. |
| **Optional phone controls** | One-shot clipboard transfers, owner-allowlisted Shortcuts, and a relay of successful Mac Agent app events. | Clipboard is opt-in. Shortcut and notification lists start empty. This is not a macOS Notification Center reader. |
| **Experimental native tools** | Scoped desktop Accessibility actions and read-only preview of one locally approved Finder, Notes, or TextEdit window. | `NATIVE_ENABLED=false`. Linux fixture tests pass; real Mac permissions, capture, and iPhone/Tailscale behavior still need device verification. |
| **Optional MCP** | Multiple owner-configured desktop servers, per-server tool allowlists, and loopback-only HTTP connections. | `ENABLE_MCP=false`. No inbound MCP listener or OAuth server is provided by this project. |

Maintained by [Reyansh Dixit](https://github.com/rriyansh), with related projects in the [portfolio](https://iamreyansh.online/).

## Terminal voice and vision

`./run.sh` now starts the terminal agent instead of the desktop web server.
Use speech input, spoken replies, or ask about one selected part of the screen.
See the [voice setup, privacy limits, and verification guide](docs/VOICE_AND_VISION.md).
The optional browser desk is still available with `./run.sh desktop`; the phone
companion is unchanged. The model answers and guides but cannot run input actions. For opt-in,
one-action-at-a-time control in Finder, Notes, or TextEdit, see the
[mouse and keyboard guide](docs/MOUSE_AND_KEYBOARD.md). Run `./run.sh doctor`
for setup checks or `./run.sh rehearse` for an offline sample before granting permissions.

## Optional browser desk: quickstart & run commands

Requires macOS, Git, Python 3.12, and Ollama. Use a fresh clone, and keep
the workspace separate from personal files or other projects. The steps
below do not install Brave, expose network ports, or grant macOS permissions.

```sh
git clone https://github.com/rriyansh/macagent.git
cd macagent

# If Python 3.12 or Ollama is missing:
brew install python@3.12 ollama

"$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# Fresh clone only: write private tokens directly to .env without printing them.
if [ ! -e .env ]; then
  (
    umask 077
    set -C
    printf 'APP_TOKEN=%s\nPHONE_TOKEN=%s\nBIND_HOST=127.0.0.1\nOLLAMA_MODEL=qwen3:4b\nENABLE_MCP=false\nAPP_CONTROL=false\nWORKSPACE="%s/MacAgentWorkspace"\nREAD_ROOTS="%s/MacAgentWorkspace"\n' \
      "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$HOME" "$HOME" > .env
  )
fi
```

If Ollama is not already running, start it in a separate terminal with
`OLLAMA_HOST=127.0.0.1:11434 ollama serve`. Then, from the repo:

```sh
ollama pull qwen3:4b
./run.sh desktop
```

Open **`http://127.0.0.1:8765`** on your Mac. Enter the local
`APP_TOKEN` from `.env` in the desktop UI. Never send the token in chat
or include it in screenshots. For an existing checkout, pull with
`git pull --ff-only origin main` and restart the launchers. Keep the
existing `.env`; do not replace it with the sample.

**Copy the desktop access token on your Mac:** Use `./run.sh --copy-token`
instead of `./run.sh desktop` to copy `APP_TOKEN` as the server starts. If the server is
already running, use `./run.sh copy-token` in another terminal. Paste into the
local desktop login field. This replaces the macOS clipboard without printing
the token; it never copies `PHONE_TOKEN` and is off unless you request it.
It does not rotate the token. Copy harmless text afterward if you use
clipboard history or Universal Clipboard.


### Desktop control desk

Try the [practice desk](http://127.0.0.1:8765/practice/) after starting the desktop service. It demonstrates the guide, review, and stop flow with a sample page: no token, model, or macOS permissions required.

Start with a typed task or a starter card. Cards and recent commands fill
the draft without sending it. Use **Send** or Enter, with Shift+Enter for
a new line. Recent command text is saved in this browser, so only use a
trusted browser profile. Enter used to pick an input-method (IME) candidate does not
submit, and you can keep editing a draft during an earlier task.

The **Run activity** panel shows live events from the desktop service.
Tool calls and results appear in the conversation, and any proposed
state-changing action is shown with its arguments and separate Approve
and Deny buttons. Resolve pending reviews before starting a new task, or select **Stop task** to discard that task's unapproved proposals. On an active run, the service acknowledges the stop request and stops before dispatching further work at its next safe boundary. **Task stopped** is final feedback, not an undo; an action already sent to macOS or another tool can still finish.

**Check connection** checks the local Ollama model without sending a task.

- **Live dictation:** Pick a language under **Live session**, then click the
  microphone. On compatible browsers with an installed on-device language
  pack, speech appears live and finalized phrases go into the editable draft.
  Click the microphone again to stop. Listening also stops after 60 seconds or
  when leaving the tab. No background listening or cloud speech fallback.
- **Live screen preview:** Select **Choose screen source** and choose a tab,
  window, or display in the browser's own picker. The preview stays in the
  active browser session: no screen audio, recording, storage, upload, or
  model input. Select **Stop screen preview**, use the browser's own stop
  control, or wait for the five-minute limit. Avoid sharing a source that
  shows passwords or other private information.
- **Control:** Send the reviewed draft to act using the existing scoped
  workspace and supported tools. Keep approvals on. A screen preview does not
  grant system-wide mouse or keyboard control.

The interface takes design cues from the live activity and owner review
flows of [Open Skydive](https://valen-team.github.io/open-skydive/) and
[OpenAI Skydive](https://openai.com/index/meet-skydive/). Browser screen previews are local-only; the agent cannot inspect their
frames, take over the mouse, or type arbitrarily. It leaves the optional scoped native tools and the separate
iPhone companion unchanged.

### Readiness and model selection

```sh
curl -fsS http://127.0.0.1:8765/api/health
curl -fsS http://127.0.0.1:8765/api/health/ready
.venv/bin/python scripts/ollama_model.py
.venv/bin/python scripts/ollama_model.py --check --model qwen3:4b
```

The basic endpoint checks that FastAPI is alive. Readiness checks loopback
Ollama, installed local tags, disk space, audit storage, and startup
warm-up. A successful startup probe stays ready only while the fast model is still loaded. `checks.fast_model_loaded` is false when it was unloaded and null when unverified or the warm-up check was skipped. Readiness never reloads a model. `checks.model_warm_ms` is the historical warm-model probe, not a guarantee
about response speed. If you switch tags, keep `OLLAMA_MODEL`,
`OLLAMA_FAST_MODEL`, and `OLLAMA_REASONING_MODEL` aligned unless you
intentionally install and route to different models. Turn off automatic
warm-up with `OLLAMA_WARMUP=false`; loading a second model requires a
separate opt-in and enough RAM.

## Connect your iPhone privately

1. Keep **both devices** on your private Tailscale network. Choose the apps
   the phone is allowed to launch and grant only the macOS permissions
   those actions need. For file routes, create a separate phone workspace.
2. In the Mac's gitignored `.env`, set the options you need:

   ```dotenv
   PHONE_APPS=com.apple.Notes,com.apple.Safari
   # Opt in to launch apps discovered in the standard macOS Applications folders.
   PHONE_LAUNCH_DISCOVERED=true
   PHONE_PROVIDER=ollama
   PHONE_CLIPBOARD_ENABLED=false
   SHORTCUTS_ALLOW=
   NOTIFY_APPS=
   # Optional, with a matching existing folder:
   PHONE_WORKSPACE=~/MacAgentPhone
   ```

3. Start the phone companion in a separate terminal with `./run.sh phone`.
   Share **only the phone port** through an existing private Tailscale
   Serve setup, or run:

   ```sh
   tailscale serve http://127.0.0.1:8766
   ```

4. Open the HTTPS URL printed by Serve in iPhone Safari. Pair with the
   **`PHONE_TOKEN`**, not the desktop token. Keep the launchers running on
   the Mac. Do not enable Funnel or forward the desktop port.

The Health tab pauses live updates when Safari goes into the background. Returning to the same paired Health tab resumes updates; stopping the stream or leaving the tab clears that behavior.

The app catalog lists names and bundle IDs from bounded Mac application
roots; seeing an app does not authorize opening it. Optional phone
Shortcuts and app-event notifications use exact allowlists. The phone
UI has no Files tab; its authenticated file routes remain available to
existing clients within the configured workspace. Updates require an
explicit review and an unchanged file revision.

The Apps tab shows compact tiles with native full-color icons and refreshes while
visible. With `PHONE_LAUNCH_DISCOVERED=true`, the paired phone can launch discovered apps
under `/Applications`, `~/Applications` and `/System/Applications` (including system utilities)
without updating bundle IDs when apps are installed. Use **Refresh apps** after installing a new app;
the existing short refresh cooldown still applies. Search matches each word across the app name
and bundle ID (for example, `code microsoft`), ignoring case and accents. Launch-only access does not add menu actions,
native preview, or app data access. To use a narrower list, leave discovery launch off and apply the optional launcher
preset to matching installed apps, run this from the repo and restart the phone
companion:

```sh
.venv/bin/python -m app.phone_launcher_setup
```

The preset replaces only the local `PHONE_LAUNCH_APPS` setting. Existing
`PHONE_APPS` entries still work. Apps added by the preset can open and show their running status; they do not
gain menu actions, native window preview, or data access. Missing and
ambiguous matches are reported without guessing bundle IDs.

### Optional integrations

- **Hosted phone chat:** `PHONE_PROVIDER=nvidia` uses the configured
  `NVIDIA_MODEL` and local `NVIDIA_API_KEY`. It sends chat messages and
  recent chat turns to NVIDIA, not the paired token, audit rows, or file
  routes. Ollama mode does not fall back to the cloud automatically.
- **MCP:** Keep servers off until you need them. Use `mcpServers` in
  [mcp-config.json](mcp-config.json) and explicit per-server tool names.
  Read the [transport and native provider notes](docs/ARCHITECTURE.md#optional-mcp)
  before giving a connector access to private app data.
- **Native capture:** Leave `NATIVE_ENABLED=false` until you can run the
  [real-Mac verification checklist](docs/native-mac-verification.md).
  The phone preview requires the exact Tailscale origin and owner identity,
  the existing paired token, and an expiring approval created on the Mac.
  It cannot send clicks, keys, or credentials back to the Mac.

## Security and privacy

| Boundary | How it works |
| --- | --- |
| **Network and pairing** | Both services bind to loopback. Use private Tailscale Serve for the phone service only. The phone bearer token stays in the page session, not in a URL or browser storage. |
| **Tool approvals** | The desktop agent checks tool arguments and gates state changes behind single-use approvals. A cancelled queued command does not start; a failed or pending command does not report success. |
| **Filesystem** | Desktop writes use the resolved workspace boundary. Deletion requires a successful backup and rechecks the reviewed target. Use a dedicated workspace and keep its contents backed up independently. |
| **Native window preview** | Default-off. Shares only a single, locally approved window. An expired, renewed, or changed approval ends the stream. No whole-screen fallback, phone input, or sign-in relay. |
| **Audit** | The current JSONL log records tool metadata, salted argument hashes and, for native actions, a ref hash when available. Clipboard transfers record their action name, not contents or a content hash. Native mutations fail closed if the audit log isn’t writable. |
| **Untrusted content** | Tool results are sent to the model as untrusted data. This does not make arbitrary files, web pages, MCP servers, or tool outputs safe. Use tools and data you trust. |

See the [security policy](SECURITY.md) for private reporting instructions,
operational limits, and verified vs. unverified behavior.

## Verification and troubleshooting

```sh
bash -n setup.sh run.sh
.venv/bin/python -m compileall -q app tests scripts
.venv/bin/python -m pytest -q
NATIVE_BACKEND=mock .venv/bin/python -m pytest tests/native -v
```

[GitHub Actions](https://github.com/rriyansh/macagent/actions) runs source checks,
pytest and CodeQL. Fixtures test policy and streaming, not Apple framework
permissions, real hardware, or your tailnet.

- **Desktop won’t start:** confirm Ollama is reachable and the configured
  tag is installed. Create `APP_TOKEN` in `.env` before first launch.
- **Launch interrupted:** A cancelled server request cleans up the launcher and records it as cancelled. It cannot undo an app already opened by macOS.
- **Phone won’t pair:** use the Serve HTTPS URL, the phone token, and a
  device signed into the intended tailnet. Don’t change either bind host
  to a LAN or public address to work around pairing.
- **App shown but blocked:** the Apps tab shows which launch mode is active. To open more apps, enable `PHONE_LAUNCH_DISCOVERED` locally and restart the phone service, or add the exact bundle ID to `PHONE_LAUNCH_APPS`. An app outside the trusted roots is never auto-allowed.
- **Preview ends or won’t start:** check the local window approval,
  Mac permissions, and Tailscale identity. Close other windows for the
  selected app. Never enable broader capture as a workaround.

The architecture loop is a diagram, not a recording of a user's Mac.
To regenerate it, install Pillow in a separate authoring environment and
run `python scripts/render_architecture.py`.
