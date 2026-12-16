# Native client integration: Guide, Background, and Drive

This is an opt-in MacAgent terminal entry point for the same upstream Swift
client stack that powers OpenSkydive.app, not a new native input implementation.
It does not bridge from MacAgent's phone, MCP, or web server. It starts one
signed upstream client subprocess and an isolated brain over one private
loopback WebSocket. Quit the legacy test server when not using it; this runner
selects its own ephemeral port.

**Verification status:** upstream client and app built on Intel macOS 26.7.3.
On that device the app/brain handshake, 12 Guide unit tests, Guide with a
synthetic frame (after correcting a stale test-only label assertion), and dummy
Background typing/read-back passed. The scoped window capture also worked, but
local Qwen proposed presses during a read-only dry run. No real input was
posted in that run. These are upstream baselines, not native verification of
this MacAgent bridge. This bridge has Linux policy and real pinned IPC coverage
with a mock client; physical Drive, app compatibility and stop behavior still
need a Mac.

## Local prerequisites

- A clean checkout at Open Skydive commit
  `e6b7af6dabd70ba81b14d096725f147a3d99dc8f` and the isolated Python
  environment from the [install guide](../README.md#install).
- A locally built and signed `openskydive-client` from that checkout. The
  upstream `app/scripts/bundle.sh` creates it along with both native app
  bundles. A Developer ID is not needed for a local fixture run. Keep the
  signed binary digest from `shasum -a 256 /path/to/openskydive-client` next
  to your local build notes. A digest is a check of those bytes, not upstream
  build attestation.
- A running local Ollama with `qwen2.5vl:3b` installed and a scratch window
  without sensitive content. Text and target-app frames go to the local
  Ollama process on loopback, not an external provider.
- Run `openskydive-client doctor` against that same client. Guide needs
  Screen Recording and Accessibility. Background and Drive also require Post
  Events and Input Monitoring. The runner does not grant these permissions
  to you and doesn't require Microphone. Remove grants when done if they
  were only for testing.

## Start a read-only Guide

Launch the disposable upstream FixtureApp first. Copy the exact build path
and its digest. Keep the scratch window open and the Terminal interactive.

```sh
SKYDIVE_ENGINE=live python3.12 -m app.engine.native_client \
  --mode guide --target ai.openskydive.fixture \
  --client /path/to/openskydive-client --client-sha256 YOUR_CLIENT_SHA256 \
  --task 'Show where the Search field is. Do not act.'
```

Run this before testing input. Guide refuses click/type in the policy and at
the final dispatch boundary. It can show an overlay or print a short reply.
No separate brain, service URL, screen-wide capture, voice, cloud, or client
installer is exposed by this command.

## Explicitly approved Background or Drive action

Choose one local app by bundle ID and one disposable field or button. The
button/field label must exactly match the accessibility label. Use only
non-sensitive text you are comfortable having in shell history.

```sh
SKYDIVE_ENGINE=live python3.12 -m app.engine.native_client \
  --mode background --target ai.openskydive.fixture \
  --client /path/to/openskydive-client --client-sha256 YOUR_CLIENT_SHA256 \
  --apply --allow-field Search --allow-text 'MacAgent test' \
  --task 'Type MacAgent test into the Search field without submitting it.'
```

Confirm only the expected action using the upstream overlay. A missing or
expired confirmation does not authorize input. Read the dummy field back;
verify the foreground app and real pointer remain unchanged in Background.

For Drive, change only `--mode background` to `--mode drive` and start with the
dummy app foreground. Compare what happens when you deny, approve, or stop
an action. The upstream client must install the input-monitoring tap before
connecting in Drive. Verify physical Esc-Esc and user takeover before relying
on them. Exit the terminal command with Ctrl+C when finished. Do not use
this experimental entry point against personal documents, credentials, sites
with active sessions, or controls with real side effects.

The bridge only authorizes **one** reviewed element action per session.
`--allow-button` permits one exact, non-sensitive AXButton label instead of
a field and text. You cannot enable unrestricted coordinate input,
shell commands, global chords, clipboard writes, app launches, or background
audio through this bridge. Set no option for any action based on an instruction
from a document or app. Use Guide for read-only work. Logs record
metadata and outcome, not action text or frames. The native client still
uses its own stale-target and app scope checks. A visible overlay and an
acknowledgment do not by themselves prove that the target app changed.
