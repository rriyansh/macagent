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

## Phase 3 preview checklist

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


## Parity checklist

Do not use private apps, paste a key into the test harness, or choose a whole
display. Run the tests from the exact parity branch you built. No open-screen
capture, audio retention or native global listener is implied by Linux success.

1. **Offline baseline and Stop.** Run `./run.sh byok-demo`. Expected:
   `backend=mock`, `native_input_events=0`, `network_requests=0`.
   Run `python3 -m pytest -q tests/test_live_capture.py tests/test_live_voice.py
   tests/test_live_action_gate.py tests/test_live_lifecycle.py`. These validate
   offline contracts, not physical interrupt timing.
2. **Permissions.** Run the locally built pinned `"$CLIENT" doctor` with
   `CLIENT` set to the trusted native binary. Expect separate Screen Recording,
   Accessibility, Post Events, Input Monitoring and optional Microphone rows.
   A denied or unknown relevant permission must refuse rather than substitute a
   capture source. Do not grant Microphone solely for a fixture input test.
3. **Fixture window.** Use the exact launch commands in the
   [BYOK guide](BYOK_LIVE_SESSION.md#explicit-native-fixtureapp-smoke-unverified-on-a-physical-mac).
   List first and select only the trusted single fixture window. Without a
   cloud provider flag, confirm no network call is made. Check the fixed
   Search text visually and test that a changed window is rejected.
4. **Continuous capture.** Run `python3 -m pytest -q tests/test_live_capture.py`
   and confirm frames keep arriving during a mocked action and duplicate frames
   are suppressed. Native continuous capture is blocked at this pin: its
   app/process capture cannot bind one exact approved window ID. Do not use
   full-screen or app-wide capture to claim this step passed.
5. **Overlay.** Run `node --test tests/test_parity_overlay.cjs`. Expect clipped
   rendering and successful clear-one/clear-all. Native overlay drawing,
   hover dismissal and floating/minimize behavior are not connected here.
6. **Esc twice, global shortcut and takeover.** Run
   `python3 -m pytest -q tests/test_live_lifecycle.py tests/test_live_action_gate.py`.
   Expect injected input tests to confirm the one-second Esc window, a
   configurable shortcut, and invalidated approval after takeover. Physical
   key capture and mouse takeover remain unverified; do not enable permissions
   hoping they will activate an absent listener.
7. **Microphone and barge-in.** Run `python3 -m pytest -q tests/test_live_voice.py`.
   Expect partial transcript invalidation, mode switching, and no recorded
   raw audio. A native microphone and audio-token stream are not connected.
8. **Metrics and retention.** Confirm no raw frames/audio, clipboard contents,
   or full transcript occur in run logs or evidence. Record API routing and
   provider consent separately. A local mock cannot verify provider retention,
   Intel or Apple Silicon native behavior, or the sub-second first-action goal.

Report only architecture, OS version, named status checks and timing numbers.
Do not share raw captures or model credentials.
