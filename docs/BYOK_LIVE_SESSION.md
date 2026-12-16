# BYOK live session: development branch

This independent, Ollama-free **experimental path** is not the default app and
is not a claim of parity with OpenAI Skydive. The existing desktop and iPhone
paths are unchanged. Do not remove their dependencies until there is a verified
replacement. No cloud requests or native input happen in CI.


## Platform scope

| Desktop | Automated coverage | What is not yet shipped |
| --- | --- | --- |
| macOS, Apple Silicon (arm64) | Dedicated hosted menu-shell build and Swift tests. | Real capture, Accessibility input, and Keychain consent on a physical Mac. |
| macOS, Intel (x86_64) | Separate Intel-hosted menu-shell build and Swift tests. | Same physical-device verification; no Intel-only product restriction. |
| Windows | Shared Python session, provider mocks, and offline fixture demo. | Native window capture, accessibility actions, shell, hotkeys, and credential storage. |
| Linux | Shared Python session, provider mocks, and offline fixture demo. | Native window capture, desktop actions, shell, hotkeys, and credential storage. |

The test matrix is not an installer, feature-parity or physical-device claim.
Unsupported platforms must stay offline rather than fall back to full-screen capture.

## Run the offline demo

```sh
./run.sh byok-demo
```

On Windows, use `python -m app.live_session.demo` instead.\n\nThe mock session observes a synthetic fixture, focuses the Search field,
writes one locally preapproved string, and observes the result. It sends zero
native events and zero network requests. Unit tests cover Stop, coordinator
action gates and the fake provider boundary.

## Explicit native FixtureApp smoke (unverified on a physical Mac)

Prepare the trusted FixtureApp built locally from the pinned upstream checkout
in [the native client guide](native-client.md). Close private windows and open
only one disposable FixtureApp window. Hash the trusted, locally built fixture executable. To list the IDs for this
verified fixture without taking a screenshot, use:

```sh
shasum -a 256 /path/to/FixtureApp.app/Contents/MacOS/FixtureApp
./run.sh byok-fixture --bundle /path/to/FixtureApp.app --sha256 HASH --list-windows
```

Use the approved fixture ID returned by the second command. The smoke path reuses an exact-window
ScreenCaptureKit source, checks process instance, verified digest and scope,
and uses a single fixture Accessibility field. It does not move the cursor,
issue global key events, read field values or take over other apps.

```sh
./run.sh byok-fixture --bundle /path/to/FixtureApp.app --sha256 HASH --window-id ID
```

The command requires local interactive confirmation and asks you to focus the
fixture before it starts. The default uses an offline scripted planner, no API key and no microphone. Expected effect: the fixture's Search field displays
`Demo`; check the field visually. Ctrl+C stops waiting, but cannot undo an
Accessibility write that was already dispatched. Keep this unverified until
tested on Intel macOS; do not work around a refusal.

## Native shell and API keys

On macOS, launch the existing menu app with `./run.sh byok-menu`.

The [menu bar shell](../native/menubar/README.md) can save or remove user-owned
OpenAI and Gemini API keys in separate macOS Keychain entries.
For the experimental cloud fixture path, install the optional
`pyobjc-framework-Security` bridge in the same Python environment. Use the
same trusted synthetic FixtureApp, approved window ID and executable hash as above.

```sh
./run.sh byok-fixture --bundle /path/to/FixtureApp.app --sha256 HASH --window-id ID --provider gemini
```

For OpenAI, select `--provider openai --model YOUR_SUPPORTED_VISION_MODEL`.
The runner asks you to type `RUN CLOUD FIXTURE` and refuses other apps. The
saved key is looked up only when the opted-in provider needs it; it is not
copied into arguments, environment variables, logs, or a config file.
Provider fees, retention and free quotas are separate from the app.
Native Keychain and API calls have not been verified on a physical Mac.

Remaining: connect menu session controls, verify native capture,
single-app input and stop on the user's Intel Mac, and then add voice streaming,
a hotkey, and broader user-approved scope. No continuous capture or
unrestricted mouse/keyboard control ships on this branch.

## Optional Gemini fixture backend

A separate Gemini 3.1 Flash-Lite adapter is available in code only, not connected
to a launcher or enabled by default. Google [lists a free tier](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)
with quotas and says it may use free-tier inputs to improve its products.
Use only the synthetic fixture and explicitly opt in; no private desktop
frames, microphone data, fallback, or automatic provider switching.
Tests use a stub transport and no real API key.
