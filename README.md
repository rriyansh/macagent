# Mac Agent

Mac Agent is an independent, local-first macOS assistant. It gives you a desktop workspace for chatting with Ollama, reviewing proposed tool actions, and following a task as it runs. An optional iPhone companion connects over your private Tailscale network.

**Not affiliated with OpenAI or the Open Skydive project.** The optional Open Skydive adapter is a separate integration, not the engine behind the default desktop or phone workflows.

[![CI](https://github.com/rriyansh/skydive-macagent/actions/workflows/ci.yml/badge.svg)](https://github.com/rriyansh/skydive-macagent/actions/workflows/ci.yml)

[Quick start](#quick-start) · [Desktop control desk](#desktop-control-desk) · [Safety](#safety) · [Environment](#environment) · [MCP](#mcp-integration)

**Development:** The separate [BYOK live session prototype](docs/BYOK_LIVE_SESSION.md) is Ollama-free. Its offline fixture, macOS smoke entry point and menu-bar shell are not yet the default workflow.

## What you can do

- Chat with a local Ollama model, ask it to work in a scoped workspace, and review supported state-changing actions before they run.
- Practice review and stop controls offline, without a model, token, or macOS permissions.
- Dictate into an editable draft in supported browsers or transcribe locally from the macOS terminal. Dictation does not submit a task.
- Preview a screen source locally in the browser. This does not send frames to the model or give it control of your Mac.
- Use a separately paired iPhone companion over your private tailnet. Its app actions are allowlisted independently of the desktop.

## Technology stack

| Layer | Default-branch implementation |
| --- | --- |
| Local services | Python 3.12, FastAPI, Uvicorn, Pydantic, and HTTPX |
| Desktop and phone UI | Browser interfaces with server-sent events; the separately paired iPhone companion can use private Tailscale Serve |
| Model | Local Ollama in the default workflow; bring-your-own-key live-session work is a separate branch prototype, not a supported default-branch setup |
| Optional integrations | Pinned Open Skydive in its own environment, off by default; FFmpeg and whisper.cpp for optional local terminal dictation |
| Verification | pytest and Playwright; Linux checks do not verify native macOS permissions or live input control |

## Quick start

Install Git, Python 3.12, and [Ollama](https://ollama.com/). Start Ollama locally. Before running the launcher, prepare your own private, untracked `.env` in the checkout with `APP_TOKEN` and a dedicated `WORKSPACE`; see [Environment](#environment). Then run:

```sh
git clone https://github.com/rriyansh/skydive-macagent.git
cd skydive-macagent
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ollama pull qwen3:4b
./run.sh
```

Open [the local desk](http://127.0.0.1:8765/) or go straight to the [practice desk](http://127.0.0.1:8765/practice/). For phone pairing, model selection, and troubleshooting, see the [operational guide](docs/OPERATIONS.md).

## Architecture

```text
Desktop desk → loopback API → Ollama + scoped tools → review + audit
Paired iPhone → private Tailscale Serve → separate loopback companion
Optional terminal adapter → pinned Open Skydive worker (off by default)
```

See [the architecture guide](docs/ARCHITECTURE.md) for trust boundaries and data flow.

## Optional Open Skydive integration

The pinned Open Skydive adapter is separate from Mac Agent's normal startup. Its offline demo uses synthetic input, an upstream planner, and a mock destination. It needs no API key or macOS permissions and sends no mouse or keyboard events.

```sh
git clone https://github.com/Anil-matcha/open-skydive.git .skydive-upstream
git -C .skydive-upstream switch --detach e6b7af6dabd70ba81b14d096725f147a3d99dc8f
python3.12 -m venv .venv-skydive
.venv-skydive/bin/python -m pip install -e ./.skydive-upstream
SKYDIVE_ENGINE=dry_run OPENSKYDIVE_PROVIDER=fake: ./run.sh
```

The test suite exercises the pinned adapter on Linux. That does not verify this repository's native bridge, input permissions, or live control on Intel or Apple Silicon Macs.

### Inspect the adapter

```sh
SKYDIVE_ENGINE=dry_run python3.12 -m app.engine.skydive_adapter --health
OPENSKYDIVE_PROVIDER=fake: OPENSKYDIVE_DECIDER=none .venv-skydive/bin/openskydive doctor --stt fake:
```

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

The browser preview stays separate from the scoped native tools and the iPhone companion. It does not let the agent inspect frames or type and click freely.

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
| `SKYDIVE_PREVIEW` | `off` by default. `on` opts into the testable preview contract; no desktop route or native capture source is shipped at this pin. |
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
an exact approved window ID, so no production source or desktop preview
endpoint is registered. Do not substitute the upstream app or full-display
capture modes. The existing browser-only preview and iPhone transport are
unchanged. [Native verification checklist](docs/verify-on-mac.md#phase-3-preview-checklist).

## MCP integration

The existing desktop can act as an MCP **client** for owner-configured tools when explicitly enabled. [Read the transport boundaries](docs/ARCHITECTURE.md#optional-mcp) before configuring a server. There is no new inbound MCP listener, network exposure, or upstream MCP bridge in Phase 1.

## Skydive interaction parity

This is an independent, opt-in prototype; it is not OpenAI Skydive.
**DONE** means the feature is implemented with tests and behind a default-off flag.
**PARTIAL** means a scoped component or offline test exists, not that the
whole native behavior ships. **BLOCKED** means there is no safe verified
native path here. Native behavior remains **UNVERIFIED on real hardware**.
No all-app control, provider retention guarantee, or speed parity is claimed.

| ID | Status | Evidence or remaining limit |
|---|---|---|
| S1 | shipped, mocked-test verified, unverified on real Mac | Continuous live screen video with change-gated frames 1-5 fps, 1280x720, JPEG 60, single window, 500ms stop on disconnect, denylist. Flag: SKYDIVE_LIVE_CAPTURE. |
| S2 | shipped, mocked-test verified, unverified on real Mac | Voice streaming with partial transcripts, barge-in, local STT only. Flag: SKYDIVE_VOICE. |
| S3 | shipped, mocked-test verified, unverified on real Mac | Voice/text switch mid-session via unified endpoint and UI toggle. |
| S4 | shipped, mocked-test verified, unverified on real Mac | Broad mouse/keyboard actions; native dispatch now checks focused-window target (input_target_mismatch + audit), protected/secure fields (input_protected_field) and approval token (input_approval_missing) before type/key/click/drag/scroll. Flag: SKYDIVE_INPUT. |
| S5 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Overlay drawing painted in drawRect_ (circle/arrow/rect/freehand/text/flowchart) on a non-activating NSPanel, forwarded to native NSWindow helper subprocess (pinned upstream has no overlay API); browser canvas mirror. Flag: SKYDIVE_OVERLAY. |
| S6 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Overlay styling (color, background, size) sent with every draw command; per-device persistence. Flag: SKYDIVE_OVERLAY. |
| S7 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Overlay clear: per-item remove and clear-all send remove/clear commands; clear calls setNeedsDisplay so the view redraws empty. Flag: SKYDIVE_OVERLAY. |
| S8 | shipped, mocked-test verified, unverified on real Mac | Action speed profiles wired into dispatch timing: mouse-move duration, typing delay and wait-between-actions from the selected profile, re-read per action. Flag: SKYDIVE_ACTION_SPEED. |
| S9 | shipped, mocked-test verified, unverified on real Mac | Model speed tiers wired into provider calls: Fastest halves timeout, lowers max_tokens to provider minimum, disables reasoning budget (think=false); Default unchanged. Flag: SKYDIVE_MODEL_SPEED. |
| S10 | shipped, mocked-test verified, unverified on real Mac | Unified Stop wired to a real key listener: two Esc presses within 1s call session stop (pynput, injectable for tests). Flag: SKYDIVE_UNIFIED_STOP. |
| S11 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Panel close wired in SessionController: hides/minimises panel, session keeps running, running indicator stays visible. Flag: SKYDIVE_MINIMIZE_NOT_STOP. |
| S12 | shipped, mocked-test verified, unverified on real Mac | Takeover pause (physical input pauses agent, input priority gate); dispatch target check refuses input when focus moved to an unapproved window. Flag: SKYDIVE_TAKEOVER. |
| S13 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Confirmation countdown wired into SessionController approval wrapper: 3s cancellable before send/post/pay/delete/overwrite/submit/credentials; cancel dispatches nothing. Flag: SKYDIVE_CONFIRM_COUNTDOWN. |
| S14 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Real-time safety block enforced in SessionController for every action type pre-dispatch; blocked raises action_blocked_by_safety + audit row, never dispatches. Flag: SKYDIVE_SAFETY_BLOCK. |
| S15 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Permission matrix preflight runs at app startup, exposed as UI state at GET /api/permissions/matrix with typed error + how-to-grant per missing permission. Flag: SKYDIVE_PERMISSION_MATRIX. |
| S16 | shipped, mocked-test verified, unverified on real Mac | Global shortcut registered via listener (default Control+Space) calling session start. Flag: SKYDIVE_GLOBAL_SHORTCUT. |
| S17 | shipped, mocked-test verified, unverified on real Mac | Floating panel: NSPanel helper (floating level, top-center, draggable, minimise without stopping) via native subprocess contract; stop/pause forwarded to session controller. Flag: SKYDIVE_FLOATING_PANEL. |
| S18 | shipped, mocked-test verified, unverified on real Mac | Custom instructions (per-user text field injected into planner, stored locally). Flag: SKYDIVE_CUSTOM_INSTRUCTIONS. |
| S19 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Usage meter called per action and per second from SessionController/loop; soft pause at configured % pauses session + audit row. Flag: SKYDIVE_USAGE_METER. |
| S20 | shipped, tested, unverified on real Mac | No-retention assertion: session baseline scan of capture/audio temp dirs, working directory and registered writer paths; new/modified media fails with media_retention_detected. Flag: SKYDIVE_NO_RETENTION. |
| S21 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Guide/Act routed through SessionController mode field: Guide draws overlay, zero input; Act dispatches exactly one approved action. Flag: SKYDIVE_GUIDE_ACT. |
| S22 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Latency recorded from capture loop + dispatch in SessionController (first-frame/action, drops, action-to-next-frame), persisted to last-100 store. Flag: SKYDIVE_LATENCY. |
| Onboarding | shipped, runtime-verified on Linux mocks, unverified on real Mac | First-run single screen (web/onboarding.html): Screen Recording/Accessibility/Input Monitoring rows (+ optional Microphone toggle) requesting via CGRequestScreenCaptureAccess/AXIsProcessTrustedWithOptions/CGRequestListenEventAccess/AVCaptureDevice with System Settings fallback; provider via ChatGPT plan (Codex CLI login, chatgpt:, no key stored), API key (local preference store only), or local Ollama/LM Studio (Fetch Models /api/tags); non-destructive probe, green connected or typed error. |
| S23 | shipped, runtime-verified on Linux mocks, unverified on real Mac | Limitations emitted as typed events from SessionController: waiting_on_app on slow target, exact missing permission + typed error. Flag: SKYDIVE_LIMITATIONS_SURFACED. |

### Offline browser mock lab

Open `http://127.0.0.1:8765/parity-lab.html` when the local desktop server
is running, or serve the static mock without Ollama or any API key:

```sh
python3 -m http.server 17811 --bind 127.0.0.1 --directory web
```

Then open `http://127.0.0.1:17811/parity-lab.html`. This isolated demo does
not capture your desktop, use a microphone, call a provider, write your
instructions, or operate any app.

### Parity environment

| `SKYDIVE_LIVE_CAPTURE` | `off` | Enables continuous live screen video with change-gated frames. |
| `SKYDIVE_PREVIEW` | `off` | Keeps the existing scoped-preview route off. |
| `SKYDIVE_VOICE` | `off` | Enables voice streaming with partial transcripts and barge-in. |
| `SKYDIVE_OVERLAY` | `off` | Enables overlay drawing with browser canvas mirror. |
| `SKYDIVE_INPUT` | `off` | Enables broad mouse/keyboard actions with per-action approval. |
| `SKYDIVE_TAKEOVER` | `off` | Enables takeover pause (physical input pauses agent). |
| `SKYDIVE_CONFIRM_COUNTDOWN` | `off` | Enables 3s cancellable confirmation countdown for dangerous actions. |
| `SKYDIVE_SAFETY_BLOCK` | `off` | Enables real-time safety block pre-dispatch policy. |
| `SKYDIVE_ACTION_SPEED` | `off` | Enables action speed profiles (Deliberate/Balanced/Fast). |
| `SKYDIVE_MODEL_SPEED` | `off` | Enables model speed tiers (Default/Fastest). |
| `SKYDIVE_UNIFIED_STOP` | `off` | Enables unified Stop lifecycle (button, Esc twice, shortcut). |
| `SKYDIVE_MINIMIZE_NOT_STOP` | `off` | Ensures panel minimize/hide doesn't stop the task. |
| `SKYDIVE_GLOBAL_SHORTCUT` | `off` | Enables global configurable shortcut (default Control+Space). |
| `SKYDIVE_FLOATING_PANEL` | `off` | Enables floating panel (draggable, minimizable). |
| `SKYDIVE_GUIDE_ACT` | `off` | Enables Guide and Act modes. |
| `SKYDIVE_USAGE_METER` | `off` | Enables local usage meter with soft pause and notices. |
| `SKYDIVE_PERMISSION_MATRIX` | `off` | Enables permission matrix UI with typed errors. |
| `SKYDIVE_CUSTOM_INSTRUCTIONS` | `off` | Enables custom instructions injected into planner. |
| `SKYDIVE_NO_RETENTION` | `off` | Enables no-retention proof assertions and audit rows. |
| `SKYDIVE_LIMITATIONS_SURFACED` | `off` | Enables limitation surfacing (waiting on app, missing permissions). |
| `SKYDIVE_LATENCY` | `off` | Enables latency measurement (first-frame, first-action, frame drops). |

No new environment file is needed. See the [real-Mac checklist](docs/verify-on-mac.md#parity-checklist).

## Roadmap

1. **Phase 1:** Pinned engine adapter, fake provider, mock frames, non-actuating sink and Linux CI. ✅
2. **Phase 2:** Supervised TextEdit Drive practice. ✅
3. **Phase 3:** Permission and mock-stream contracts behind default-off flags. ✅
4. **Phase 4:** Skydive parity features S1–S23 implemented behind flags. ✅
5. **Phase 5:** Native macOS verification, device testing for remote transport, hardening and release readiness.

All 23 Skydive parity features (S1–S23) are now implemented behind default-off flags with comprehensive test coverage. Native macOS verification remains pending — see [docs/verify-on-mac.md](docs/verify-on-mac.md) for the real-Mac checklist.

## Upstream license and attribution

[Open Skydive is MIT-licensed](https://github.com/Anil-matcha/open-skydive/blob/e6b7af6dabd70ba81b14d096725f147a3d99dc8f/LICENSE).
Copyright (c) 2026 Freefall contributors (original work) and Copyright (c) 2026 Open Skydive contributors.
The separately installed upstream source retains its full license. No upstream source was copied into this repository.
