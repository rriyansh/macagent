# Verify Skydive on a real Mac

**Native live behavior is unverified.** A Linux mock proves the planner, gate,
event routing, and audit contract, not macOS event delivery. Upstream documents
macOS 14+ on Apple Silicon. Intel is not a verified native target. Use Python
3.12 for the reproducible project setup (Python 3.11+ is the baseline).
Run this from the Mac's local terminal, not SSH, CI, or the phone companion.

## Setup and permissions

Follow the three [install commands](../README.md#install) to use the pinned
upstream environment. In **System Settings → Privacy & Security**, grant
**Screen Recording**, **Accessibility**, and **Input Monitoring** to the
terminal hosting the worker. Quit and reopen the terminal after granting
permission. Upstream doctor also reports **Post events**; all four entries must
be `ok` for the native worker. Do not grant Microphone for this text-only test.

```sh
OPENSKYDIVE_PROVIDER=fake: OPENSKYDIVE_DECIDER=none .venv-skydive/bin/openskydive doctor --stt fake:
SKYDIVE_ENGINE=dry_run OPENSKYDIVE_PROVIDER=fake: ./run.sh
```

The doctor output can include local diagnostics; omit host/user-specific details
when sharing it. Dry-run should list the synthetic Safari commands and report
`backend_used: mock` and `input_events_sent: 0`. It must not open Safari.

## Parity features verification checklist

Each feature below is behind a default-off environment flag. Enable the flag,
run the test command, and record the result. **UNVERIFIED** means the feature
works in Linux mock tests but has not been tested on a physical Mac.

### S1: Continuous live screen video (SKYDIVE_LIVE_CAPTURE)

- **Flag**: `SKYDIVE_LIVE_CAPTURE=on`
- **Test**: Start a live capture session on a single approved window (Finder, Notes, or TextEdit). Verify:
  - Frames arrive at 1-5 fps adaptive (faster when changing, slower when static)
  - Max resolution 1280x720, JPEG quality 60
  - No frames when window content unchanged
  - Stop within 500ms of client disconnect
  - Denylist blocks: Passwords, Keychain, System Preferences, banking apps
  - No pixels logged, metadata-only audit rows
- **Command**: `SKYDIVE_LIVE_CAPTURE=on python3 -m app.native.live_capture TextEdit 10`
- **Expected**: JSON stream of frames with `event: frame` and `event: done`
- **Status**: UNVERIFIED on real Mac

### S2: Voice streaming input (SKYDIVE_VOICE)

- **Flag**: `SKYDIVE_VOICE=on`
- **Test**: Use whisper.cpp for local STT streaming. Verify:
  - Partial transcripts reach planner before sentence ends
  - Barge-in callback fires on final transcript
  - Local STT only (no cloud unless provider explicitly configured)
  - Stop event terminates early
- **Command**: `SKYDIVE_VOICE=on python3 -m app.native.voice --mock`
- **Expected**: Mock partial/final transcript sequence
- **Status**: UNVERIFIED on real Mac (requires whisper.cpp install)

### S3: Voice/text switch mid-session

- **Test**: Toggle between voice and text input in browser UI. Verify:
  - Single endpoint (`/api/voice`) accepts both partial and final transcripts
  - UI toggle switches mode without resetting task
  - Voice input reaches planner via same streaming chat flow
- **Status**: UNVERIFIED on real Mac

### S4: Broad mouse/keyboard actions (SKYDIVE_INPUT)

- **Flag**: `SKYDIVE_INPUT=on`
- **Test**: Execute each action type. Verify per-action approval and denylist:
  - `mouse_move`, `mouse_click` (left/right/double), `mouse_drag`, `mouse_scroll`
  - `key_type`, `key_press`, `key_combo` (e.g., "cmd,c")
  - `wait`, `open_app` (bundle ID), `focus_window` (bundle, pid, window_id)
  - Denylist blocks: Passwords, Keychain, System Preferences, banking apps
- **Command**: `SKYDIVE_INPUT=on SKYDIVE_INPUT_BACKEND=mock python3 -m pytest tests/engine/test_input.py -v`
- **Expected**: All 30 tests pass
- **Status**: UNVERIFIED on real Mac (requires Accessibility + Input Monitoring)

### S5: Overlay drawing (SKYDIVE_OVERLAY)

- **Flag**: `SKYDIVE_OVERLAY=on`
- **Test**: Draw each shape type via browser canvas. Verify:
  - Circle, arrow, rectangle, freehand line, text label
  - Flowchart shapes: rectangle, diamond, ellipse
  - Mirror overlay as canvas layer in browser live view
- **Command**: `SKYDIVE_OVERLAY=on python3 -m pytest tests/engine/test_overlay.py -v`
- **Expected**: All 17 tests pass
- **Status**: UNVERIFIED on real Mac

### S6: Overlay styling

- **Test**: Set text color, background color, stroke width, font size. Verify:
  - Style persists per device (saved to `~/.macagent/overlay_style.json`)
  - Applied to new shapes by default
- **Status**: UNVERIFIED on real Mac

### S7: Overlay clear

- **Test**: Per-item X on hover, clear-all command. Verify:
  - Click X removes individual shape
  - Clear-all removes all shapes
- **Status**: UNVERIFIED on real Mac

### S8: Action speed profiles (SKYDIVE_ACTION_SPEED)

- **Flag**: `SKYDIVE_ACTION_SPEED=on`
- **Test**: Switch between Deliberate/Balanced/Fast. Verify:
  - Mouse move duration, typing delay, wait between actions, click delay, scroll delay change
  - Profile persists per device (`~/.macagent/action_speed.json`)
- **Command**: `SKYDIVE_ACTION_SPEED=on python3 -m pytest tests/engine/test_action_speed.py -v`
- **Expected**: All 11 tests pass
- **Status**: UNVERIFIED on real Mac

### S9: Model speed tiers (SKYDIVE_MODEL_SPEED)

- **Flag**: `SKYDIVE_MODEL_SPEED=on`
- **Test**: Switch between Default/Fastest. Verify:
  - Provider timeout, max_tokens, temperature, num_predict change
  - Tier persists per device (`~/.macagent/model_tier.json`)
- **Command**: `SKYDIVE_MODEL_SPEED=on python3 -m pytest tests/engine/test_model_speed.py -v`
- **Expected**: All 11 tests pass
- **Status**: UNVERIFIED on real Mac

### S10: Unified Stop lifecycle (SKYDIVE_UNIFIED_STOP)

- **Flag**: `SKYDIVE_UNIFIED_STOP=on`
- **Test**: Verify three stop paths:
  1. On-screen Stop button in UI
  2. Esc twice within 1 second (physical key listener)
  3. Global shortcut (Control+Space by default)
- **Command**: `SKYDIVE_UNIFIED_STOP=on python3 -m pytest tests/engine/test_unified_stop.py -v`
- **Expected**: All 9 tests pass
- **Status**: UNVERIFIED on real Mac (Esc listener requires Input Monitoring)

### S11: Minimise does not stop (SKYDIVE_MINIMIZE_NOT_STOP)

- **Flag**: `SKYDIVE_MINIMIZE_NOT_STOP=on`
- **Test**: Minimize or hide floating panel. Verify:
  - Task continues running (visible running state)
  - Panel restore shows task still active
  - X on panel only hides, doesn't end task
- **Command**: `SKYDIVE_MINIMIZE_NOT_STOP=on python3 -m pytest tests/engine/test_minimize_not_stop.py -v`
- **Expected**: All tests pass
- **Status**: UNVERIFIED on real Mac

### S12: Takeover pause (SKYDIVE_TAKEOVER)

- **Flag**: `SKYDIVE_TAKEOVER=on`
- **Test**: Physical mouse move or keypress pauses agent. Verify:
  - Agent pauses immediately on user input
  - User input has priority over agent input
  - Agent resumes only after user stops and confirms
  - Input-priority gate tested with mocks
- **Command**: `SKYDIVE_TAKEOVER=on python3 -m pytest tests/engine/test_takeover.py -v`
- **Expected**: All 17 tests pass
- **Status**: UNVERIFIED on real Mac

### S13: Confirmation countdown (SKYDIVE_CONFIRM_COUNTDOWN)

- **Flag**: `SKYDIVE_CONFIRM_COUNTDOWN=on`
- **Test**: 3s cancellable countdown for dangerous actions. Verify:
  - Actions: send, post, pay, delete, overwrite, submit, credentials
  - No action fires while countdown is live
  - Cancel button stops countdown
- **Command**: `SKYDIVE_CONFIRM_COUNTDOWN=on python3 -m pytest tests/engine/test_confirm_countdown.py -v`
- **Expected**: All 18 tests pass
- **Status**: UNVERIFIED on real Mac

### S14: Real-time safety block (SKYDIVE_SAFETY_BLOCK)

- **Flag**: `SKYDIVE_SAFETY_BLOCK=on`
- **Test**: Pre-dispatch policy blocks actions. Verify:
  - Blocks: denylist apps, secure fields, destructive actions, payments
  - Typed error: `action_blocked_by_safety` plus audit row
  - Extends coverage to all action types
- **Command**: `SKYDIVE_SAFETY_BLOCK=on python3 -m pytest tests/engine/test_safety_block.py -v`
- **Expected**: All 25 tests pass
- **Status**: UNVERIFIED on real Mac

### S15: Permission matrix in UI (SKYDIVE_PERMISSION_MATRIX)

- **Flag**: `SKYDIVE_PERMISSION_MATRIX=on`
- **Test**: UI shows each permission with status. Verify:
  - Screen Recording, Accessibility, Post events, Input Monitoring, Microphone
  - Each has typed error code and how-to-grant hint
  - Reuses existing permission preflight
- **Command**: `SKYDIVE_PERMISSION_MATRIX=on python3 -m pytest tests/engine/test_permission_matrix.py -v`
- **Expected**: Matrix displays with correct status/error/hint
- **Status**: UNVERIFIED on real Mac

### S16: Global configurable shortcut (SKYDIVE_GLOBAL_SHORTCUT)

- **Flag**: `SKYDIVE_GLOBAL_SHORTCUT=on`
- **Test**: Default Control+Space, configurable. Verify:
  - Shortcut persists per device (`~/.macagent/global_shortcut.json`)
  - Parses/serializes "modifiers+key" format
- **Command**: `SKYDIVE_GLOBAL_SHORTCUT=on python3 -m pytest tests/engine/test_global_shortcut.py -v`
- **Expected**: Shortcut loads/saves correctly
- **Status**: UNVERIFIED on real Mac (requires Input Monitoring for global listener)

### S17: Floating panel (SKYDIVE_FLOATING_PANEL)

- **Flag**: `SKYDIVE_FLOATING_PANEL=on`
- **Test**: Floating panel behavior. Verify:
  - Positions: top_center, top_left, top_right, bottom_left, bottom_right
  - States: expanded, minimized, hidden
  - Draggable, minimizable, content updates
  - Browser mirror via `to_dict()`
- **Command**: `SKYDIVE_FLOATING_PANEL=on python3 -m pytest tests/engine/test_floating_panel.py -v`
- **Expected**: All 15 tests pass
- **Status**: UNVERIFIED on real Mac

### S18: Custom instructions (SKYDIVE_CUSTOM_INSTRUCTIONS)

- **Flag**: `SKYDIVE_CUSTOM_INSTRUCTIONS=on`
- **Test**: Per-user text field injected into planner. Verify:
  - Stored locally (`~/.macagent/custom_instructions.json`)
  - Never sent anywhere except configured provider
  - Default empty
- **Command**: `SKYDIVE_CUSTOM_INSTRUCTIONS=on python3 -m pytest tests/engine/test_custom_instructions.py -v`
- **Expected**: Instructions load/save/inject correctly
- **Status**: UNVERIFIED on real Mac

### S19: Usage meter (SKYDIVE_USAGE_METER)

- **Flag**: `SKYDIVE_USAGE_METER=on`
- **Test**: Local counter with soft pause. Verify:
  - Session seconds and actions tracked
  - Soft pause at configured % (default 80%)
  - Notices at 10, 25, 50, 75, 90%
- **Command**: `SKYDIVE_USAGE_METER=on python3 -m pytest tests/engine/test_usage_meter.py -v`
- **Expected**: Meter tracks, pauses, and notifies correctly
- **Status**: UNVERIFIED on real Mac

### S20: No-retention proof (SKYDIVE_NO_RETENTION)

- **Flag**: `SKYDIVE_NO_RETENTION=on`
- **Test**: Runtime assertions and audit rows. Verify:
  - Capture path: frames in memory only, no disk write
  - Voice path: audio in memory only, no disk write
  - Audit row proves no media persisted
- **Command**: `SKYDIVE_NO_RETENTION=on python3 -m pytest tests/engine/test_no_retention.py -v`
- **Expected**: Assertions pass, audit rows written
- **Status**: UNVERIFIED on real Mac

### S21: Guide and Act modes (SKYDIVE_GUIDE_ACT)

- **Flag**: `SKYDIVE_GUIDE_ACT=on`
- **Test**: Guide draws/explains, Act executes after approval. Verify:
  - Guide mode: draws overlay shapes, explains, waits for user
  - Act mode: executes actions after approval
  - Same targets and denylist as S4
- **Command**: `SKYDIVE_GUIDE_ACT=on python3 -m pytest tests/engine/test_guide_act.py -v`
- **Expected**: All 13 tests pass
- **Status**: UNVERIFIED on real Mac

### S22: Latency measurement (SKYDIVE_LATENCY)

- **Flag**: `SKYDIVE_LATENCY=on`
- **Test**: Track latency metrics. Verify:
  - First-frame latency, first-action latency
  - Frame drops, action-to-next-frame gap
  - Persists last 100 samples
  - Target: first action after first frame < 1s on local provider
- **Command**: `SKYDIVE_LATENCY=on python3 -m pytest tests/engine/test_latency.py -v`
- **Expected**: All 15 tests pass
- **Status**: UNVERIFIED on real Mac

### S23: Limitations surfaced (SKYDIVE_LIMITATIONS_SURFACED)

- **Flag**: `SKYDIVE_LIMITATIONS_SURFACED=on`
- **Test**: Surface limitations in UI. Verify:
  - "Waiting on app" when target app slow
  - Exact missing permission shown
  - Primary limitation prioritized (permission > waiting > model > network)
- **Command**: `SKYDIVE_LIMITATIONS_SURFACED=on python3 -m pytest tests/engine/test_limitations.py -v`
- **Expected**: Correct limitations detected and surfaced
- **Status**: UNVERIFIED on real Mac

## One supervised native task

Close sensitive documents. Open a new unsaved, disposable TextEdit document and
leave it empty. In a local terminal run:

```sh
SKYDIVE_ENGINE=live OPENSKYDIVE_PROVIDER=fake: python3.12 -m app.engine.skydive_adapter --live
```

During the five-second handoff, focus the blank document and stop using the mouse
or keyboard. The only permitted native action is to type the fixed practice
phrase `Skydive practice` once into that TextEdit process. No screenshot, mouse
event, app switch, click, arbitrary text, shortcut, send, save, or shell command
is supported. No screenshots or characters are observed to verify delivery:
check the document yourself. Keep permissions enabled only as long as needed.

Run it again with the terminal left frontmost. It should refuse with
`skydive_requires_textedit`; no input may be posted. Also test denied
Input Monitoring in a separate attempt. The expected error is
`skydive_requires_input_monitoring` when that is the only missing check;
multiple unverified checks use `skydive_requires_permissions`.

While the native worker is active, upstream's input monitor cancels the action
on real user input and recognizes Esc-Esc. The single command may already have
finished by the time you press a key. Report an interrupt result only if you
actually saw it during the active task; Ctrl+C during the countdown cancels
before the worker starts.

Report the Mac model/architecture, macOS version, four relevant doctor lines,
the redacted JSON summary/error, observed TextEdit result, and whether
interrupt and focus rejection were observed. Do not share raw audit logs,
screenshots of other apps, keys, tokens, or document content. Until completed,
native permissions, targeted Unicode delivery, and physical interrupt behavior
are all **unverified** on a real Mac.

## Phase 3+ preview checklist

**Native preview: UNVERIFIED on real Mac.** This branch does not register a
desktop preview endpoint. The pinned client captures an app/process, not
one exact window. Do not try to substitute raw app or full-screen capture.

Before any future native test, run the signed pinned Swift client's
`doctor` locally. Check Screen Recording, Accessibility, Post events, and
Listen to input (Input Monitoring). Never grant microphone for this test.
The preview itself needs only Screen Recording and Accessibility; the
other two checks are for live action modes. Verify that leaving the flag off
makes no Phase 3 request.

When an exact-window source is available and reviewed:

1. Use a single disposable FixtureApp window, with no sensitive apps or
   documents visible. Approve exactly that window locally. No preview may
   start without approval or persist after it is revoked or replaced.
2. Confirm JPEG frames stay on loopback, fit within 1280×720, arrive at
   1–5 fps when changing, and are not resent when unchanged. No raw pixels
   should be stored or included in status or audit output.
3. Withhold Screen Recording and then Accessibility separately. Each test
   should return its matching typed permission error, send zero frames, and
   not activate any alternate capture path. Dry-run must still work.
4. Use the test fixture to simulate a secure or ambiguous window. Expect
   `frame_capture_blocked` before capture. Do not open actual passwords,
   banking pages, Keychain, or private content for a test.
5. Disconnect the desktop stream during capture. Measure that the capture
   source stops within 500 ms and no late frame is delivered. Check the
   start/stop audit rows contain only bundle, FPS, frame count, byte count,
   and duration. The mocked timing test is not evidence of native timing.

Report OS/architecture, redacted doctor status, and test results only.

## Wiring pass checklist (FIX1-FIX7) — all UNVERIFIED on real Mac

Run each step on a physical Mac with the named flag set to `on` in the
shell environment (never edit any `.env*` file). Record actual output.

1. **Retention failure (S20)** — Command:
   `SKYDIVE_NO_RETENTION=on python3 -c "from pathlib import Path; from app.engine.no_retention import start_retention_session, assert_no_media_persisted; s=start_retention_session([Path('/tmp/skydive-capture')]); Path('/tmp/skydive-capture').mkdir(exist_ok=True); Path('/tmp/skydive-capture/frame_1.jpg').write_bytes(b'x'); assert_no_media_persisted('capture', session=s)"`
   Expected: raises `MediaRetentionError: media_retention_detected: /tmp/skydive-capture/frame_1.jpg`. Delete the fake file afterwards and re-run without writing it: expected `RetentionAssertion(passed=True, ...)`.
2. **Target mismatch (S4/S12)** — Focus Safari, approve TextEdit, then run a guarded `key_type` via `MacOSInputBackend` with `approved_bundle="com.apple.TextEdit"` and an approval token. Expected: `NativeError: input_target_mismatch` and an `input_target_mismatch` audit row; nothing typed.
3. **Protected field (S4)** — Focus a password field in the approved app and repeat step 2 with the correct approved bundle. Expected: `NativeError: input_protected_field`; nothing typed. Repeat with no approval token in a normal field: expected `input_approval_missing`.
4. **Overlay draw (S5-S7)** — `SKYDIVE_OVERLAY=on python3 -m app.native.overlay_helper` is driven by `OverlayManager.add_shape(create_circle(...))` with the target window id. Expected: transparent circle drawn over the target window; `clear_all()` removes it. Helper alone on non-macOS prints `{"error": "skydive_requires_macos"}`.
5. **Model tier (S9)** — Set tier Fastest (`SKYDIVE_MODEL_SPEED=on`, save tier), time `OllamaClient.complete(...)` against Default. Expected: request carries `think=false`, `num_predict=16`, read timeout halved (150s vs 300s); Fastest visibly returns sooner on a long prompt.
6. **Action profile (S8)** — `SKYDIVE_ACTION_SPEED=on`, save Deliberate profile, dispatch `mouse_move`/`key_type` with no explicit duration. Expected: slow move (1000ms) and typing (100ms/char), 500ms between actions; switch to Fast and repeat: 100ms move, 10ms typing, 50ms between actions.
7. **Floating panel (S17)** — `SKYDIVE_FLOATING_PANEL=on`, `PanelController.show()`. Expected: NSPanel at top center above other windows, draggable; minimise it and confirm the task keeps running; Stop/Pause buttons reach the session controller.
8. **Double-Esc stop (S10)** — `SKYDIVE_UNIFIED_STOP=on`, start `DoubleEscListener` (requires pynput + Input Monitoring), press Esc twice within one second. Expected: session stop fires once; two presses more than one second apart do not stop.
9. **Control+Space start (S16)** — `SKYDIVE_GLOBAL_SHORTCUT=on`, start `GlobalShortcutListener`, press Control+Space from another app. Expected: session start fires.

## Wiring pass 2 checklist (eight features + overlay paint + onboarding + session loop) — all UNVERIFIED on real Mac

Everything below is runtime-verified on Linux mocks only. Run on a
physical Mac, record actual output, paste results back before any
feature is called verified on real Mac. Set flags in the shell
environment only; never edit any `.env*` file.

1. **Onboarding permissions** — Command: start the app, open
   `http://127.0.0.1:8765/onboarding.html`, click Screen Recording,
   Accessibility, Input Monitoring rows in turn. Expected: macOS
   prompt (CGRequestScreenCaptureAccess /
   AXIsProcessTrustedWithOptions prompt / CGRequestListenEventAccess);
   if denied, the matching System Settings Privacy pane opens with
   guidance text; after granting and returning, each row shows `ok`.
   Toggle Microphone on and click its row: expected AVCaptureDevice
   prompt, row appears only while toggled.
2. **Provider: ChatGPT plan** — Command: `codex login` in Terminal,
   then choose "ChatGPT plan", click Refresh, click Connect.
   Expected: green "● Connected", `~/.macagent/provider.json` contains
   `"provider": "chatgpt:"` and no API key. Logged out: expected
   `codex_not_logged_in` with "Run `codex login`…" guidance.
3. **Provider: API key** — Choose "API key", pick openai
   (OPENAI_API_KEY), paste a key, Connect. Expected: green Connected
   after probe of `GET /v1/models`; key only in
   `~/.macagent/provider.json` (mode 0600), no `.env*` changed
   (`git status` clean for env files). Bad key: `provider_probe_failed`.
4. **Provider: local** — Run `ollama serve`, choose Local, URL
   `http://localhost:11434`, Fetch Models, pick a model, Connect.
   Expected: dropdown populated from `/api/tags`, green Connected.
   Server stopped: `local_server_unreachable`.
5. **Real capture session (S1/S22)** — `SKYDIVE_LIVE_CAPTURE=on
   SKYDIVE_LATENCY=on`, start a session on an approved window.
   Expected: change-gated frames 1-5 fps, max 1280x720, JPEG 60;
   disconnect client: capture stops within 500ms; latency sample
   appended to `~/.macagent/latency/latency.jsonl` with first-frame,
   first-action, drops, action-to-next-frame populated.
6. **Overlay paint (S5-S7/S21)** — `SKYDIVE_OVERLAY=on
   SKYDIVE_GUIDE_ACT=on`, Guide-draw a circle, arrow, rectangle,
   freehand, text and flowchart diamond on the target window.
   Expected: each shape actually painted (2px stroke, semi-transparent
   fill, arrowhead, label) in adapter coordinates over the target, not
   mirrored; target app keeps focus (non-activating panel); clear-all
   redraws empty.
7. **Confirmed action + countdown (S13/S14)** — `SKYDIVE_CONFIRM_COUNTDOWN=on
   SKYDIVE_SAFETY_BLOCK=on`, trigger a send/delete-category action.
   Expected: 3s countdown, action fires once after it; repeat and
   cancel mid-countdown: nothing dispatched. Trigger an action
   targeting a denylisted app: `action_blocked_by_safety` + audit row,
   nothing dispatched.
8. **Panel minimise (S11/S17)** — `SKYDIVE_MINIMIZE_NOT_STOP=on
   SKYDIVE_FLOATING_PANEL=on`, close/minimise the floating panel
   mid-task. Expected: panel hides, task keeps running, running
   indicator remains visible.
9. **Usage pause (S19)** — `SKYDIVE_USAGE_METER=on` with a short
   configured limit, run actions past the soft-pause percentage.
   Expected: session soft-pauses, `usage_soft_pause` audit row,
   further dispatch refused with `usage_soft_pause`.
10. **Permission matrix + limitations (S15/S23)** — Revoke one
    permission, restart with `SKYDIVE_PERMISSION_MATRIX=on
    SKYDIVE_LIMITATIONS_SURFACED=on`, `GET /api/permissions/matrix`.
    Expected: that row `missing` with exact `skydive_requires_<name>`
    error and how-to-grant hint; slow target app surfaces typed
    `waiting_on_app` event.
11. **Double-Esc stop (S10)** — `SKYDIVE_UNIFIED_STOP=on`, start
    session, press Esc twice within 1s. Expected: stop fires once,
    capture halts; presses >1s apart do not stop.
12. **Global shortcut stop/start (S16)** — `SKYDIVE_GLOBAL_SHORTCUT=on`,
    press Control+Space from another app. Expected: session start
    fires; Stop button also stops the session.
