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
`skydive_requires_permissions`; never enable a permission silently.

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
