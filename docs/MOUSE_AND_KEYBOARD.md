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
