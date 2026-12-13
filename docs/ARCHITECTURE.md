# Mac Agent architecture

[Animated architecture](architecture.gif) · [Static diagram](architecture.svg) · [Setup](../README.md#quickstart--run-commands) · [Security policy](../SECURITY.md)

## Two services on one Mac

| Service | Entry point | Trust boundary |
| --- | --- | --- |
| Desktop | `app.main`, loopback port 8765 by default | Local browser and the desktop `APP_TOKEN`. Agent tools and approvals live here. Do not proxy this service. |
| Phone companion | `app.phone`, loopback port 8766 by default | Separate `PHONE_TOKEN`. If using an iPhone, expose only this service through private Tailscale Serve. |

Both services deliver data to the UI using server-sent events where
appropriate. Phone chat is text-only. It does not import the desktop
agent or give its model access to app control, screen contents, the
clipboard, workspace files, or credentials. Phone UI controls call their
own explicitly scoped endpoints and are not tools that phone chat can execute.

## Desktop request and approval flow

1. An authenticated request enters the chat stream or the command queue.
   Commands waiting for a permit are skipped if cancelled before dispatch.
2. The agent asks the selected local Ollama model for a response and can
   use registered tools. It checks arguments, matches call IDs to results,
   bounds concurrent execution, and wraps tool observations as untrusted data.
3. State-changing actions are proposed, not executed without desktop
   approval. Approval is single-use, expires, and does not persist after
   restart. Approval executes the selected action; it does not replay the
   whole paused run. `/api/command` distinguishes completed, failed and
   pending-approval results.
4. The safe audit log records result metadata and salted argument hashes.
   The desktop browser can retain its token, session ID and command history
   locally, so use a trusted macOS user account and browser. Phone pairing
   state and chat history are held in the current page instead.

The default limits are 15 model turns, 30 tool proposals, a 50,000-token
run budget (estimated plus reported usage), and 300 seconds. Configure
lower values with `AGENT_MAX_TURNS`, `AGENT_MAX_TOOL_CALLS`,
`AGENT_MAX_TOKENS`, and `AGENT_MAX_WALL_SECONDS`. These are agent limits,
not an OS sandbox. Raw shell execution, arbitrary AppleScript, and keyboard
injection are not exposed to the desktop chat model.

### Workspace safety

Desktop input paths are resolved before use. Writes must be inside the
configured workspace; reads can also use configured read roots. Protected
system and credential locations are denied separately. Desktop deletion
requires a backup and compares the current filesystem object with the one
reviewed for approval. It is still prudent to use a dedicated workspace and
keep a separate backup.

The phone file API uses a separate workspace. A reviewed top-level text file
can only be replaced against its current revision. The replacement is a
private copy; don't use it for files whose ACLs or extended attributes must
survive the replacement.

## Phone control and discovery

- The catalog scans bounded macOS application roots and uses Spotlight
  results only when they resolve within the trusted roots. Phone responses
  omit local paths. Discovering an app does not grant launch or control.
- App launch and app-menu actions use exact configured bundle IDs.
  The quick-action grid uses a fixed set of actions. Custom workflows in
  this UI are explicitly allowed macOS Shortcuts, not commands from chat.
- Health SSE reports aggregate resource and local model state. The
  notification relay reports successful Mac Agent app events, not arbitrary
  macOS notification contents. Clipboard transfers are deliberate one-shot
  actions and are disabled by default.

### Experimental native Accessibility and window preview

Separate from the existing app catalog and MCP providers, the native
backend is default-off and requires macOS and its optional PyObjC packages.
Only Finder, Notes and TextEdit are eligible for the implementation's
native scope; individual operations are narrower still. The native
catalog read/refresh routes report discovery without granting permission.

Live App View requires all of the following: the paired phone token, the
configured Tailscale Serve HTTPS origin and owner identity, the existing
phone and native app allowlists, and a short-lived approval for exactly
one window created on the Mac. A stream is tied to that approval and stops
rather than inheriting a replacement approval. It does not fall back to
desktop mirroring or fake frames. The preview is read-only; it does not
relay phone taps, text, keypresses, or sign-in credentials to the Mac.

Native action/capture code and guardrails are tested with fixtures on Linux.
Physical Mac/Tailscale validation, including exact window capture and
Apple permissions, is still pending. See the [Mac verification checklist](native-mac-verification.md).

## Model routing and warm-up

The example configuration uses `qwen3:4b` for desktop generation and the
fast and reasoning routes. Choose installed tags appropriate for the Mac's
available memory. Local generation options use context buckets and a shared
keep-alive setting; Ollama controls Flash Attention at the service level.
If already running Ollama, update its configuration and restart that
service separately.

The default startup probe preloads the configured fast local tag, then
measures a minimal local generation. An optional second-model warm-up is
not a promise that both models fit in memory. The phone's default chat
provider is local Ollama. NVIDIA is an explicit alternative for phone chat;
there is no automatic cloud fallback from phone Ollama mode.

## Optional MCP

`ENABLE_MCP=false` by default. Use `mcpServers` in
[mcp-config.json](../mcp-config.json) for desktop servers. The older
`servers` key is accepted. Use an explicit `tools` list: it limits both
discovery and execution; an empty list exposes no tools. Omitting the list
preserves legacy behavior. Use only trusted locally installed servers.

Stdio children receive a minimal inherited environment and their explicit
configuration. The HTTP MCP client connects only to literal IPv4 loopback
on an explicit port. It does not follow redirects or use environment
proxies. Set a dedicated `MCP_HTTP_BEARER_TOKEN`; do not reuse a Mac Agent
token. If sending an Origin, list the exact value in `ALLOWED_ORIGINS`.
The client does not replay a negotiated MCP session with a different
bearer. The upstream server is responsible for incoming session
authorization and origin validation. Mac Agent does not host an MCP
listener or an OAuth server.

The optional desktop `macos-apps-mcp` adapter is read-only and
per-app opt-in via `MACOS_APPS_ALLOW`. Install the published pinned
provider separately with `uv tool install 'macos-apps-mcp==0.16.1'` and
ensure its launcher is on the desktop process's PATH. Full Disk Access
is probed without prompting when a selected private-store tool requires
it; those tools are withheld if permission is not confirmed. This is
separate from the native preview feature and is not available in phone chat.
