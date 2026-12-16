# Native menu bar shell (preview)

This independent AppKit executable is a no-live shell, not a replacement for
the permissioned desktop workflow. It shows a status item, an About dialog and explicit Keychain setup. It does not start a server or runtime, capture screen or microphone
data, send input, make network requests, listen for global hotkeys, or load a saved key into a runtime.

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

## Optional API key storage

The user can explicitly save or remove an OpenAI key using the menu. Storage uses
a non-synchronizing generic-password item via Security.framework. There is no
plaintext file, CLI key argument, environment fallback, network call, or retrieval
path in this shell. Removing the local item does not revoke the key at the provider.

The separate mocked vision planner is not connected to this shell. Native signing,
Keychain prompts and actual save/revoke behavior still need a real Mac check.

### Verification boundary

The preview is a standalone Swift package and depends only on system frameworks.
AppKit launch, menu rendering and interaction require a real macOS session.
