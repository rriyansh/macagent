# Skydive Agent

**Independent macOS agent with an Open Skydive dry-run integration.**
**Not affiliated with OpenAI or Anil-matcha/open-skydive.**

[![CI](https://github.com/rriyansh/skydive-macagent/actions/workflows/ci.yml/badge.svg)](https://github.com/rriyansh/skydive-macagent/actions/workflows/ci.yml)
[![Upstream MIT](https://img.shields.io/badge/upstream%20license-MIT-blue)](https://github.com/Anil-matcha/open-skydive/blob/e6b7af6dabd70ba81b14d096725f147a3d99dc8f/LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue)](requirements.txt)
[![GitHub release](https://img.shields.io/github/v/release/rriyansh/skydive-macagent)](https://github.com/rriyansh/skydive-macagent/releases)

Try Open Skydive's planner on Linux or macOS with synthetic input, no API key, and no mouse or keyboard events. The separate desktop and private iPhone workflows retain their existing MCP tools, approval rules, and audit history.

[Features](#features) · [Architecture](#architecture) · [Install](#install) · [Usage](#usage) · [Environment](#environment) · [Safety](#safety) · [Roadmap](#roadmap)

## What is this?

| Project | What it does |
| --- | --- |
| [OpenAI Skydive](https://openai.com/index/meet-skydive/) | OpenAI's proprietary Mac app experience with real-time voice, screen, and controls. |
| [Open Skydive](https://github.com/Anil-matcha/open-skydive) | Independent MIT-licensed engine referenced at a fixed upstream commit. |
| **Skydive Agent** | Wrapper with a mock-only upstream preview. Existing Mac Agent desktop, approvals, audit, health, MCP client, and iPhone/Tailscale companion stay separate. |

## Features

- Real upstream planner and safety gate in Phase 1, tested against a synthetic JPEG and a mock destination. No cloud key, real screen capture, or native input.
- Existing desktop chat with Ollama, scoped workspace tools, and approval-gated actions.
- Separate iPhone companion using private Tailscale Serve, its own pairing token, allowlisted app operations, and health views.
- Optional, default-off native single-window preview and configured MCP servers; no new permissions from the Phase 1 engine.
- Linux CI exercises the pinned adapter. Native macOS permission behavior and Intel compatibility for upstream remain unverified.

## Architecture

```text
Opt-in terminal preview
  -> isolated pinned Open Skydive worker
  -> fake provider + synthetic frame -> planner -> safety gate
  -> mock input sink -> line-by-line verdicts, zero real input events

Existing Mac desktop -> loopback API -> Ollama + approved tools + audit
Paired iPhone -> private Tailscale Serve -> separate loopback companion
```

[Detailed architecture](docs/ARCHITECTURE.md) · [Operational guide](docs/OPERATIONS.md)

## Install

For the local Phase 1 demo, use Git and Python 3.12. No macOS permissions are needed to exercise the mock path.

```sh
git clone https://github.com/rriyansh/skydive-macagent.git && cd skydive-macagent
git clone https://github.com/Anil-matcha/open-skydive.git .skydive-upstream && git -C .skydive-upstream switch --detach e6b7af6dabd70ba81b14d096725f147a3d99dc8f
python3.12 -m venv .venv-skydive && .venv-skydive/bin/python -m pip install -e ./.skydive-upstream
```

Already cloned under the previous name? In that checkout run
`git remote set-url origin https://github.com/rriyansh/skydive-macagent.git`.
GitHub redirects the old repository link; keep the old name unused to preserve the redirect.

## Usage

```sh
# Run the opt-in demo: rehearse "open Safari" without opening it.
SKYDIVE_ENGINE=dry_run OPENSKYDIVE_PROVIDER=fake: ./run.sh

# Inspect current adapter status without connecting to a provider.
SKYDIVE_ENGINE=dry_run python3 -m app.engine.skydive_adapter --health

# Report the upstream platform and permissions (informational on Linux).
OPENSKYDIVE_PROVIDER=fake: OPENSKYDIVE_DECIDER=none .venv-skydive/bin/openskydive doctor --stt fake:
```

With no Skydive flag, launchers continue to use the existing desktop and phone paths. See the [operational guide](docs/OPERATIONS.md) for setup and troubleshooting.

### Optional local terminal dictation

On macOS, install trusted builds of [FFmpeg](https://ffmpeg.org/) (with
AVFoundation) and [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
so `ffmpeg` and `whisper-cli` are on your PATH. Download a multilingual
model separately from the [whisper.cpp model guide](https://github.com/ggml-org/whisper.cpp/tree/master/models);
a base or tiny model is a practical starting point on Intel. Once the
binaries and model are present, this command needs no network:

```sh
python3 -m app.terminal_voice --listen --model "$HOME/Models/ggml-base.bin"
```

Allow **Terminal → Microphone** in macOS Privacy & Security if prompted.
Each explicit command records at most eight seconds by default
(`--seconds 2–15`), processes it locally on CPU, prints the transcript,
and removes its temporary audio/text files on exit or Ctrl+C. Nothing
is sent to the agent, a model API, or a remote service. This command
does not enable live control, read the screen, or run the transcript as
a command. Terminal output may remain in scrollback. For Hindi try
`--language hi`; automatic detection is the default. Native microphone
and model inference are not exercised by the offline CI fixtures.

### Check Ollama discovery

The launcher caps each Ollama tag request at two seconds. To run the same bounded check manually:

```sh
curl --connect-timeout 1 --max-time 2 -fsS http://127.0.0.1:11434/api/tags
```

Use the configured local endpoint if it differs. A timeout means the endpoint did not answer within two seconds; it does not prove a model is missing. Check that Ollama is running before retrying.

### Copy the desktop token locally (macOS)

If you need to sign in to the desktop, run this explicitly from an interactive terminal on the Mac after setup:

```sh
.venv/bin/python scripts/copy_desktop_token.py
```

Paste into the local Mac Agent login field only. The command does not print the token or copy it automatically; it reads the desktop `APP_TOKEN` and replaces the system clipboard for this request. Clipboard managers and Universal Clipboard can retain or sync copied content, so clear or replace it after use. This command never copies the separate phone token.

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

## Environment

Set your own environment values outside Git; no config template is needed for the mock demo.

| Variable | Value or default |
| --- | --- |
| `SKYDIVE_ENGINE` | `off` by default. Set `dry_run` for the demo, or use `live` with the explicit local terminal flag for the fixed practice task. |
| `SKYDIVE_PREVIEW` | `off` by default. `on` reveals the desktop panel and authenticated loopback route; the route refuses capture until a verified exact-window source is available. |
| `SKYDIVE_UPSTREAM_DIR` | Defaults to the repository's `.skydive-upstream` checkout; only the pinned commit is accepted. |
| `SKYDIVE_PYTHON` | Defaults to the repository's `.venv-skydive/bin/python`. |
| `OPENSKYDIVE_PROVIDER` | Defaults to `fake:`. Both practice paths reject all cloud providers. |
| `OPENSKYDIVE_DECIDER` | Set `none` for the standalone upstream doctor command above. The adapter uses the upstream local gate. |
| `APP_TOKEN`, `PHONE_TOKEN` | Separate private credentials for the existing desktop and phone; not used by the dry run. |
| `BIND_HOST`, `PORT`, `PHONE_PORT` | Keep loopback `127.0.0.1`; desktop `8765`, phone `8766` by default. |
| `OLLAMA_MODEL`, `OLLAMA_URL` | Existing desktop defaults: `qwen3:4b` and `http://localhost:11434`. |
| `WORKSPACE`, `READ_ROOTS` | Set a dedicated workspace and narrow readable roots for existing desktop tools. |
| `ENABLE_MCP`, `NATIVE_ENABLED` | Default `false`. Separate from the Open Skydive flag. |

### Verify desktop and phone separately

1. Launch the desktop and send a short message to confirm its local Ollama connection.
2. Pair the phone using the [operational guide](docs/OPERATIONS.md), then test phone chat and an explicitly allowed app. Appearing in the catalog does not grant launch permission.
3. Try optional window preview after those checks. Before sharing logs, redact pairing tokens and private tailnet addresses.

## Permissions (macOS)

Phase 1 dry-run requests none. For any future native integration, check **Screen Recording** for capture, **Accessibility** for app inspection/control, and **Input Monitoring** for key and pointer interruption using upstream doctor. [Upstream lists macOS 14+ and Apple Silicon](https://github.com/Anil-matcha/open-skydive#install). Do not infer Intel support from a passing Linux test. See the [real Mac verification checklist](docs/verify-on-mac.md).

## Open Skydive native client bridge

The [native client guide](docs/native-client.md) covers Guide, Background and
supervised Drive through a pinned Swift subprocess and isolated local IPC.
It is separate from the fixed TextEdit practice path below. The bridge
is default-off and has not been verified on a real Mac yet. Upstream test
results do not count as native verification of this bridge.

## Fixed TextEdit practice (Phase 2)

**Experimental; requires macOS verification.** The local terminal command below
allows one fixed typing exercise in an explicitly focused, disposable TextEdit
document. It is not general mouse/keyboard automation.

```sh
SKYDIVE_ENGINE=live OPENSKYDIVE_PROVIDER=fake: python3.12 -m app.engine.skydive_adapter --live
```

Check the [macOS prerequisites, walkthrough and no-input checks](docs/verify-on-mac.md)
before running it. The only input destination is the guarded TextEdit PID; the
worker refuses unsupported targets without switching apps. In the pinned upstream,
Background (targeted app execution without taking the pointer) and Guide (overlays
without acting) need the upstream macOS app client. The fixed TextEdit practice entry point
refuses those modes with typed errors; use the separate native client bridge above. It does not expose native control through
MCP, the phone, or the desktop API.

## Safety

The adapter starts **off**. Dry-run remains the only mode without explicit native confirmation. In Drive practice, the upstream gate runs before the wrapper permits one fixed action. The existing desktop and phone approval paths are unchanged. The private audit log stores verdict outcomes and timing without raw input, screen data or passwords.

- Contextual actions such as sending, deleting, paying, entering credentials, running shell commands or changing other apps are refused, not auto-approved. The upstream gate can also deny the approved practice action.
- The worker reads only AX role metadata, refuses secure keyboard input, and never takes screenshots or reads AX values. The fake model runs offline; telemetry is disabled.
- Upstream's input monitor is mandatory. Real input interrupts the practice; its Esc-Esc stop is wired through the same monitor and still needs physical testing.
- Ctrl+C cancels before the worker starts; neither dry-run nor a failed preflight falls back to native control.

[Security and reporting](SECURITY.md)

### Phase 3 preview safety

The permission gate can return `skydive_requires_screen_recording`,
`skydive_requires_accessibility`, `skydive_requires_post_events`,
`skydive_requires_input_monitoring`, or the aggregate
`skydive_requires_permissions` when several checks are not verified.
Preview checks screen recording and accessibility; it does not need
Post Events, Input Monitoring, or Microphone. Live action modes still
require their existing input permissions. Dry-run never asks for permissions.

The Phase 3 contract refuses unverified or sensitive capture with
`frame_capture_blocked`. At this upstream pin, app capture does not bind
an exact approved window ID, so the opt-in desktop route returns
`frame_capture_blocked` without capturing anything. When off, the panel is
hidden and sends no preview requests. Do not substitute app or full-display
capture modes. The existing browser-only preview and iPhone transport are
unchanged. [Native verification checklist](docs/verify-on-mac.md#phase-3-preview-checklist).

## MCP integration

The existing desktop can act as an MCP **client** for owner-configured tools when explicitly enabled. [Read the transport boundaries](docs/ARCHITECTURE.md#optional-mcp) before configuring a server. There is no new inbound MCP listener, network exposure, or upstream MCP bridge in Phase 1.

## Roadmap

1. **Phase 1:** Pinned engine adapter, fake provider, mock frames, non-actuating sink and Linux CI.
2. **Phase 2:** Supervised TextEdit Drive practice. Native verification and broader modes are pending.
3. **Phase 3:** Permission preflight, authenticated desktop SSE and panel behind a default-off flag. The route remains fail-closed until an exact-window upstream source is available; macOS verification is pending.
4. **Phase 4:** Design and verify the upstream MCP bridge.
5. **Phase 5:** Device testing for remote transport, hardening and release readiness.

## MIT license (upstream)

[Open Skydive is MIT-licensed](https://github.com/Anil-matcha/open-skydive/blob/e6b7af6dabd70ba81b14d096725f147a3d99dc8f/LICENSE).
Copyright (c) 2026 Freefall contributors (original work) and Copyright (c) 2026 Open Skydive contributors.
The separately installed upstream source retains its full license. No upstream source was copied into this repository.
