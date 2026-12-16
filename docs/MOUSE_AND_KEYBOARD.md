# Supervised mouse and keyboard input

Mac Agent's terminal can dispatch one owner-confirmed action at a time to
the focused **Finder, Notes, or TextEdit** window. Keyboard actions are
limited to the document area in Notes or TextEdit. This is not unattended
computer use: the model, screenshot contents, microphone transcript, and
phone companion cannot call this input path.

## Install and use

From your existing Mac Agent checkout with Python 3.12 set up:

```sh
.venv/bin/python -m pip install pyobjc-framework-ApplicationServices pyobjc-framework-Cocoa pyobjc-framework-Quartz
./run.sh control
```

Grant Accessibility to the local Terminal or Python launcher when macOS
asks. No browser or cloud key is needed. In the control prompt:

| Command | Effect |
| --- | --- |
| `position textedit` | Read the current pointer coordinates. Use this to choose a point, rather than guessing from a resized screenshot. |
| `move finder 300 250` | Move the pointer to an accessible point inside the focused Finder window on the main display. |
| `click textedit 300 250` | Send one left click to that point in the focused TextEdit window. |
| `type textedit "Hello from Mac Agent"` | Insert plain text into the focused TextEdit document, replacing any selection. |
| `key notes left` | Send Left in the focused Notes document. Also supports Right, Up, Down and Tab. |
| `quit` | Exit. |

Review the action, type `GO`, and switch to the named app in four seconds.
For `position`, hover over the target while the countdown runs. Press Ctrl+C
during the countdown to cancel; this doesn't undo an already-dispatched action.
Inside `./run.sh voice`, type the same command with `/control ` in front.
Speech never triggers local input actions.

The dispatcher rechecks the app, window, and applicable focus immediately
before acting. It rejects secure fields, dialog and menu targets, modifier
combos, and out-of-window points. No platform credentials, shortcuts, clipboard
paste, or action queues are used. The app may ignore a synthetic input event;
a “sent” receipt is not proof the UI changed. Terminal scrollback includes the
preview, so don't type secrets there.

## Real-Mac check

Open a blank TextEdit document. Test decline, successful text insertion,
Left arrow, position, move, and click. Confirm that switching to the wrong
app or opening a dialog causes no action. Keep the test document open while
switching back to Terminal. See Apple's [Quartz Event Services](https://developer.apple.com/documentation/coregraphics/quartz-event-services)
and [frontmost app documentation](https://developer.apple.com/documentation/appkit/nsworkspace/frontmostapplication)
for the native input mechanisms.

## Guide a single action with voice or text

[Skydive](https://openai.com/index/meet-skydive/) can guide or act, with a
separate native cursor, live sensory streams, and an immediate Stop. Mac
Agent's terminal version adds the reviewed single-action part of that
workflow without putting model output directly on the input device.

1. Run `./run.sh voice` and choose an eligible model in the
   [voice setup](VOICE_AND_VISION.md). Use `VOICE_PROVIDER=local` for private text.
2. Type `/guide In TextEdit type Hello from Mac Agent` or type `/guide-voice`
   and speak a similar instruction. Ordinary `/voice` and `/screen` never enter the control path.
3. For a hosted route, `PLAN` sends the non-sensitive request as text only.
   It sends no audio, screenshot, or focused-window content to the planner.
   The model can only propose a single, validated action.
4. Read the exact proposed action. Type `GO` to approve, then switch to the
   named app. Anything else cancels. While Terminal is focused, Ctrl+C
   during the countdown cancels before dispatch.

For a click or pointer move, first use the local `position` command and
include both exact coordinates in your request, for example
`/guide click in TextEdit at 320 240`. Vision may describe what it sees in
a selected image, but screenshots are not converted into global click
coordinates. No unrestricted app switching, persistent listening, native
overlay, or full-desktop video stream is included.

## Dry-run, readiness and reviewed walkthroughs

Inspired by [Anil-matcha/Open Skydive](https://github.com/Anil-matcha/open-skydive#how-it-works),
a separate open-source project from OpenAI Skydive. Its README documents an
Apple Silicon desktop app, change-gated frames, local shortcuts, several
control modes, and replay. This implementation is independent. Mac Agent
keeps a terminal path for Intel users, but real Intel permissions and native
input must still be verified on hardware.

```sh
./run.sh doctor
./run.sh rehearse
./run.sh rehearse --json --step 'type textedit "Hello"' --step 'key textedit left'
```

These run before normal setup. No microphone, screenshot, input event, or
provider call occurs in rehearsal. The sample uses fictional text. The JSON
receipt lists action types, app names and timing only, without typed text
or screen coordinates. Nothing is written to a replay log.

On a Mac with native input configured, use an explicit reviewed walkthrough
only after checking the preview:

```sh
./run.sh rehearse --live --step 'type textedit "Hello"' --step 'key textedit left'
```

The sequence is restricted to one app and five explicit steps. Return to
Terminal for each review, then confirm and switch to the target again. A
decline, cancellation, or failed focus check stops the sequence; later
steps do not run. A dispatched action is not rolled back and the app may
ignore it. This is not an unattended screen-driven loop.

In the voice session, `/guide key textedit left` and other explicit supported
control commands skip the model entirely. They still require `GO` and the
same target checks. Natural language that doesn't match the local command
grammar uses the existing proposal flow.
