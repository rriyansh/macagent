# Native menu bar shell (preview)

This independent AppKit executable is a no-live shell, not a replacement for
the permissioned desktop workflow. It only shows an inactive status item and
an About dialog. It does not start a server or runtime, capture screen or microphone
data, send input, make network requests, listen for global hotkeys, or read secrets.

With Xcode Command Line Tools (Swift 5.9+) installed, start a preview from the repository root:

```sh
swift run --package-path native/menubar SkydiveMenu
```

Use **Skydive → Quit Skydive Menu** to exit. No macOS privacy permissions are
needed for this shell. For a smoke test that exits without launching AppKit:

```sh
swift run --package-path native/menubar SkydiveMenu --check
swift test --package-path native/menubar
```

## Planned credential architecture (not implemented)

If an opt-in connector later needs credential persistence, its signed macOS
app should use Security.framework with a generic password item and explicit
service/account pair. Set `kSecAttrSynchronizable` to false, manage it via
`SecItemAdd`, `SecItemUpdate`, `SecItemCopyMatching`, and `SecItemDelete`, and
let macOS mediate user-presence policy where appropriate. Keep credentials in
the owning process. Do not place them in CLI arguments, environment variables,
configuration, logs, IPC payloads, or browser storage. Lock or denial must fail
closed; nothing should silently fall back to plaintext storage. Validate
signing identity, access prompts, storage, revoke/delete, and denied access
on a real Mac before enabling persistence.

### Verification boundary

The preview is a standalone Swift package and depends only on system frameworks.
AppKit launch, menu rendering and interaction require a real macOS session.
