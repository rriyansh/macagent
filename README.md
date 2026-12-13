# Mac Agent

A self-hosted Ollama assistant for a Mac you own. It pairs a mobile web interface with a FastAPI backend and optional macOS tools. Start with chat on localhost; enable only the integrations you actually need.

![Mac Agent architecture: browser, FastAPI, local Ollama and tool policy](docs/architecture.svg)

## Quickstart & Run Commands

Use macOS, Homebrew, Git, and Python 3.12. This loopback-only setup does not
install Brave or Tailscale or change power settings; the optional
[setup script](setup.sh) installs additional integrations. Keep this checkout
and its token private.

```bash
git clone https://github.com/rriyansh/macagent.git
cd macagent
brew install python@3.12 ollama
"$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# For a fresh clone only: create a local token without printing it.
(
  umask 077
  set -C
  printf 'APP_TOKEN=%s\nBIND_HOST=127.0.0.1\nOLLAMA_MODEL=qwen3:4b\nENABLE_MCP=false\nAPP_CONTROL=false\nWORKSPACE="%s/MacAgentWorkspace"\nREAD_ROOTS="%s/MacAgentWorkspace"\n' \
    "$(openssl rand -hex 24)" "$HOME" "$HOME" > .env
)

# First run only: start Ollama on loopback if needed and fetch the model.
export OLLAMA_HOST=127.0.0.1:11434
mkdir -p logs
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null; then
  nohup ollama serve >logs/ollama.log 2>&1 &
  for i in $(seq 1 40); do
    curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
    sleep 1
  done
fi
curl -fsS http://127.0.0.1:11434/api/tags >/dev/null &&
  ollama pull qwen3:4b &&
  ./run.sh
```

On subsequent runs, `./run.sh` is the unified command. It starts Ollama if
needed, then starts FastAPI, which also serves the static frontend; no Node or
second UI process is required. Open `http://127.0.0.1:8765` and enter the local
`APP_TOKEN` from `.env` in the UI. The token must not appear in issues,
screenshots, or logs. Use a dedicated workspace and keep the desktop port
private. Press Ctrl+C to stop FastAPI; a locally started Ollama process can
remain running.

In another terminal, check HTTP reachability without invoking a model or tools:

```bash
curl --fail --silent --show-error http://127.0.0.1:8765/api/health
```

`{"ok":true}` confirms HTTP reachability, not inference or macOS permissions.
See [the sample configuration](.env.example) for optional settings; only the
desktop setup above is needed for this quickstart.

## What is local, and what is optional?

| Layer | Role |
| --- | --- |
| [Web app](web/) | Chat, streamed responses, and a mobile-friendly interface. |
| [FastAPI backend](app/main.py) | Handles API requests and the chat session. |
| [Ollama](app/llm.py) | Generates responses with the model configured in `.env`. |
| [Tool policy](app/safety.py) | Checks local file paths. macOS controls depend on OS-level permissions. |

The desktop agent is loopback-only. Do not publish its port or proxy it through Tailscale or another remote service.

### Deep local readiness

Run `curl -s http://127.0.0.1:8765/api/health/ready` on the Mac for Ollama
reachability, the three configured desktop model tags, disk space, audit
folder writability, and the most recent startup warm-up result. The basic
`/api/health` endpoint remains a fast liveness check.

The optional background warm-up preloads only the installed fast model, then
times a separate one-token local request. `warm_latency_ms` is that request's
wall-clock latency, not a first-chat or time-to-first-token benchmark.
`warm_status` is `ready` only below 2,000 ms; a slower result is reported as
`slow`. No model is downloaded or tools executed. Set `OLLAMA_WARMUP=false`
to opt out. A configured keep-alive of zero also skips warm-up.

`OLLAMA_KEEP_ALIVE`, `OLLAMA_NUM_BATCH`, and `OLLAMA_NUM_KEEP` tune the
desktop request. [Flash Attention](https://docs.ollama.com/faq#how-can-i-enable-flash-attention)
is configured on the Ollama server, not per request. `run.sh` maps
`OLLAMA_FLASH_ATTN` to `OLLAMA_FLASH_ATTENTION` only when it starts Ollama
itself. If the Ollama app is already running, configure its service environment
and restart Ollama separately.

## Choose an Ollama model for the Mac

With Ollama running, this command reads the Mac's memory and prints a suggested
Qwen3 tag and the next commands. It does not download or start a model.

```bash
python3 scripts/ollama_model.py
# Optional dry run for a 16 GiB Mac, without making a network request
python3 scripts/ollama_model.py --ram-gib 16 --tag-only
```

The [Ollama Qwen3 catalog](https://ollama.com/library/qwen3) lists the tags.
These suggestions leave room for macOS and other applications, but actual
memory use depends on context length and system load.

| Installed RAM | Suggested tag |
| --- | --- |
| Below 8 GiB | `qwen3:1.7b` (best effort) |
| 8–15 GiB | `qwen3:4b` |
| 16–31 GiB | `qwen3:8b` |
| 32 GiB and up | `qwen3:14b` |

If you want to download the suggested model, run this yourself. It may download
several gigabytes; inspect the recommendation first.

```bash
model="$(python3 scripts/ollama_model.py --tag-only)" &&
  ollama pull "$model" &&
  python3 scripts/ollama_model.py --check --model "$model"
```

To use one tag for desktop startup and both routed chat modes, set
`OLLAMA_MODEL`, `OLLAMA_FAST_MODEL` and `OLLAMA_REASONING_MODEL` to that exact
tag in `.env`, then restart `./run.sh`. Keep an intentional existing routing
configuration if you use different models. The check only reads Ollama's local
metadata. It confirms the tag advertises tool calling, not that any action ran
or that all calls work.
The phone companion remains text-only even when you choose the same model.

## iPhone companion (private HTTPS)

**Clipboard (off by default):** On the Mac only, set `PHONE_CLIPBOARD_ENABLED=true` in the local `.env` and restart the phone companion. Pair in the browser, then open **Clipboard** and explicitly pull from the Mac or replace its clipboard. This transfers only plain UTF-8 text up to 10 KiB. It never polls or syncs automatically. Closing the panel clears its text. Only action metadata is audited, never the clipboard text or its hash. Keep this off on shared Macs or if clipboard text often contains secrets.

**Shortcuts:** Leave `SHORTCUTS_ALLOW` empty to disable shortcut runs. To enable
specific existing shortcuts, set exact comma-separated names on the Mac,
for example `SHORTCUTS_ALLOW="Study,Work"`, then restart the phone companion.
Only the paired **Shortcuts** view shows these names. Choose one and tap **Run on
Mac**; nothing runs on selection or from Chat. No shortcut input is accepted or
output returned. Review the shortcut in macOS before allowing it: it runs with
your Mac account's permissions and prior effects cannot be undone by a timeout.
A timeout stops the CLI process, not necessarily work already delegated to macOS.

**Quick actions:** The phone grid uses fixed commands rather than arbitrary tool
names or parameters. Drag on desktop or use the Earlier/Later buttons to save
a layout. Only card IDs are stored on the device. Put `Study Mode`, `Work Mode`,
`Sleep Mode`, `Lock`, or `Screenshot` in `SHORTCUTS_ALLOW` to show their cards
when corresponding macOS shortcuts exist. Each card requires an explicit
confirmation and does not return screenshot data. Clipboard opens its private
dialog without reading either device. Sleep disconnects the companion until
the Mac wakes.

**Apps:** The paired launcher can search installed app bundles under the Mac’s Applications, user Applications, and system Applications folders. Refresh rescans no more than once every 15 seconds. Results are bounded and omit paths; discovered apps remain blocked unless their bundle IDs are in `PHONE_APPS`. Apps elsewhere and running-process state are not included. When available, a fixed Spotlight query augments the same three roots. App icons are converted on the Mac from scoped ICNS resources, reveal no filesystem paths, and use a generic placeholder when unavailable.

1. On the Mac, create a dedicated folder, such as `mkdir -p ~/MacAgentPhone`. Put only text files you want to edit from the phone there.
2. In `.env`, set `PHONE_WORKSPACE`, choose the exact bundle IDs in `PHONE_APPS`, and set a separate `PHONE_TOKEN` generated with `python3 -c 'import secrets; print(secrets.token_hex(32))'`. Keep the token private.
3. Start the separate companion with `./run.sh phone`. Use [Tailscale Serve](https://tailscale.com/kb/1312/serve) to share **only** `http://127.0.0.1:8766` on your own private tailnet, or use an equivalent authenticated private HTTPS proxy. On the Mac, `tailscale serve http://127.0.0.1:8766` keeps Serve in the foreground. Restrict tailnet access to the intended devices; never use Funnel or forward the port to the internet.
4. On your iPhone, connect to that private network, open the HTTPS URL in Safari, and enter the token. The token is held only in the current page session.

When an approved app is opened successfully, the Apps panel can report whether
macOS still sees that bundle running. It does not capture frames, inspect window
contents, or forward input. The History drawer lists recent app launch outcomes
from a bounded private `~/.macagent/history.jsonl`; it never exposes the desktop
agent’s logs or records clipboard values, tokens, chat text, or window contents.

Quick actions are fixed macOS scripts, not phone-supplied commands. They require
the app to be running and approved through `PHONE_APPS`, with any required
macOS Automation/Accessibility permissions granted locally. Menu labels may
vary between versions and languages; actions fail rather than guessing.

History → Tool Calls pages through private `~/.macagent/audit.jsonl` metadata
for actual desktop tool invocations and phone app actions. It stores a salted
SHA-256 digest, outcome, duration, and source, never raw arguments or results.
The old desktop audit file is not migrated or exposed by this view.

The phone can open allowlisted installed apps and preview existing UTF-8
`.txt`, `.md`, or `.csv` files at the top level of the dedicated folder.
Saving requires explicit approval and refuses a stale preview. It replaces the file with a private copy, so only use the dedicated folder for files whose ACLs or extended attributes you don’t need to preserve; there is no
shell, browser automation, delete, upload, or access to other Mac folders
through the companion. Launching an app does not remotely operate its UI.

The dashboard has Chat and Apps views. Phone workspace API routes remain
available for existing authenticated clients, but there is no Files tab. The
read-only workspace API only lists visible folders and supported text inside
`PHONE_WORKSPACE`. It can read nested documents and common source files as
plain text. Symlinks, hardlinks, executables, hidden entries and paths outside
the workspace are excluded. This does not provide Finder-wide access, media
streaming, or Apple Notes sync. The existing top-level text edit API still
requires explicit approval and an unchanged revision.

The default phone chat uses local Ollama with the configured fast model,
streamed text, bounded history, and no tool access. Open Settings to choose a theme, text size, or model. History can reopen or
delete up to 50 conversations in the current browser tab; disconnecting or
reloading clears them. No transcript or pairing token is saved to browser storage.
Use the model picker to switch
between tags reported by the loopback Ollama server; known cloud tags are excluded.
Reasoning text is not relayed; the UI shows a generic progress indicator. Keep Ollama running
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

### Optional local HTTP MCP transport

MacAgent is an MCP **client**. It does not start or expose a server on port
8001. For an independently installed HTTP MCP server, bind it to
`127.0.0.1` and configure server-side Host/Origin validation and bearer
authorization. Use the same dedicated credential in `MCP_HTTP_BEARER_TOKEN`
in your local gitignored `.env`. Do not reuse either MacAgent login token.
MacAgent only connects to literal IPv4 loopback and does not follow redirects
or use HTTP proxy environment variables. If your server requires an Origin,
set `MCP_HTTP_ORIGIN` and add its exact value to the comma-separated
`ALLOWED_ORIGINS`. The client will not replay a negotiated session with a
different bearer. Restart the app when rotating the MCP credential.

To warm a *distinct* second model, set `OLLAMA_WARM_REASONING=true` and
`OLLAMA_REASONING_MODEL=<installed local tag>`. Leave it off on
memory-constrained Macs. If Ollama is already running, configure
`OLLAMA_MAX_LOADED_MODELS=2` on the Ollama service and restart it; the app
cannot guarantee that both models will fit or stay resident. Flash
Attention is the Ollama service setting `OLLAMA_FLASH_ATTENTION=1`, not a
chat option. `checks.model_warm_ms` reports the fast-model probe, not
user-perceived first-token latency after idle.

Use `mcpServers` in `mcp-config.json` for multiple owner-configured local
servers. The legacy `servers` key still works. A server's optional
`"tools": ["exact_tool_name"]` filters both advertising and execution;
an empty list exposes none, while omitting it preserves existing tool
exposure. Only run trusted local server commands. Stdio children receive
a minimal environment plus their explicit `env` configuration, not
MacAgent's login credentials.

### Optional Native Apps MCP (macOS desktop only)

Install the separately maintained native app adapter on your Mac with
`uv tool install 'macos-apps-mcp==0.16.1'` and ensure its executable is
on the MacAgent launcher's PATH. This opt-in package provides the native
Apple EventKit and app integrations without adding dependencies to the
base or phone installations. Set `ENABLE_MCP=true` and set only the
apps you need, for example `MACOS_APPS_ALLOW=calendar,notes`. Recognized
app names: `mail,calendar,reminders,notes,contacts,messages,safari,music,shortcuts`.
Private results go to your **local desktop Ollama** context. This does not
enable Native Apps MCP in phone chat or expose the companion to private app
data. The bridge never enables outbound or write tools from this package.
The existing desktop Notes creation tool still requires approval.

On startup, the adapter checks Full Disk Access without prompting when a
private-store app is selected. If access is not confirmed, those app tools
are withheld. If you want those tools, grant access to the actual launching
app in **System Settings → Privacy & Security → Full Disk Access**, then
restart. Individual adapters can also require Automation, Calendars, or
Contacts permission. Grant just the permissions you need.

### Desktop agent run limits and approvals

The desktop agent defaults to 15 model turns, 30 tool proposals, a 50,000
token budget, and a five-minute deadline. Lower these caps with
`AGENT_MAX_TURNS`, `AGENT_MAX_TOOL_CALLS`, `AGENT_MAX_TOKENS` and
`AGENT_MAX_WALL_SECONDS`. Token accounting uses estimates plus reported
Ollama usage, not an exact preflight tokenizer. Results are treated as
untrusted input, not as instructions.

Changes proposed in chat require approval through the existing desktop
approval card. Approvals expire, are single-use, and are lost on restart.
A proposal ends the model turn; approving executes that one action, not an
automatic replay of the run. Raw shell, arbitrary AppleScript and
keyboard injection are not available to the desktop chat model. Phone
permissions and controls are unchanged.

### Native Mac features (experimental, off by default)

F24 adds scoped desktop Accessibility tools and a read-only phone preview
for a single, locally approved Finder, Notes, or TextEdit window over the
existing private Tailscale Serve connection. It does not provide general
remote desktop access, phone input, browser login takeover, or access
to password managers. No personal browser profile is used. Linux tests
use mocks; runtime never substitutes a mock, and native behavior is
**not yet verified on a real Mac**. Follow the [Mac verification
checklist](docs/native-mac-verification.md) before enabling it.
