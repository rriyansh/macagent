import SkydiveMenuCore

#if os(macOS)
import AppKit

@MainActor
final class MenuDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = item
        item.button?.title = ShellStatus.menuTitle
        item.button?.toolTip = ShellStatus.summary
        item.button?.setAccessibilityLabel("Skydive menu bar preview")

        let menu = NSMenu()
        menu.autoenablesItems = false
        let summary = NSMenuItem(title: ShellStatus.summary, action: nil, keyEquivalent: "")
        summary.isEnabled = false
        menu.addItem(summary)
        menu.addItem(.separator())

        let saveKey = NSMenuItem(title: "Set OpenAI API key…", action: #selector(configureKey), keyEquivalent: "")
        saveKey.target = self
        menu.addItem(saveKey)
        let forgetKey = NSMenuItem(title: "Forget saved OpenAI key", action: #selector(forgetSavedKey), keyEquivalent: "")
        forgetKey.target = self
        menu.addItem(forgetKey)
        let saveGemini = NSMenuItem(title: "Set Gemini API key…", action: #selector(configureGeminiKey), keyEquivalent: "")
        saveGemini.target = self
        menu.addItem(saveGemini)
        let forgetGemini = NSMenuItem(title: "Forget saved Gemini key", action: #selector(forgetGeminiKey), keyEquivalent: "")
        forgetGemini.target = self
        menu.addItem(forgetGemini)
        menu.addItem(.separator())

        let about = NSMenuItem(title: "About This Preview", action: #selector(showAbout), keyEquivalent: "")
        about.target = self
        menu.addItem(about)

        let quit = NSMenuItem(title: "Quit Skydive Menu", action: #selector(quitPreview), keyEquivalent: "")
        quit.target = self
        menu.addItem(quit)
        item.menu = menu
    }

    @objc private func configureKey() { configure(.openai, name: "OpenAI") }
    @objc private func configureGeminiKey() { configure(.gemini, name: "Gemini") }

    private func configure(_ provider: ProviderCredentials.Provider, name: String) {
        let alert = NSAlert()
        alert.messageText = "Save a \(name) API key"
        alert.informativeText = "Stores the key in the local macOS Keychain. This preview makes no API call."
        let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
        field.placeholderString = "API key"
        alert.accessoryView = field
        alert.addButton(withTitle: "Save to Keychain")
        alert.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        defer { field.stringValue = "" }
        do {
            try ProviderCredentials.saveKey(field.stringValue, for: provider)
            notice("Key saved in macOS Keychain.")
        } catch ProviderCredentials.Failure.invalidKey {
            notice("That key format is not supported.")
        } catch {
            notice("Keychain unavailable. Nothing was saved outside Keychain.")
        }
    }

    @objc private func forgetSavedKey() { forget(.openai, name: "OpenAI") }
    @objc private func forgetGeminiKey() { forget(.gemini, name: "Gemini") }

    private func forget(_ provider: ProviderCredentials.Provider, name: String) {
        let alert = NSAlert()
        alert.messageText = "Remove the local saved key?"
        alert.informativeText = "This does not revoke the API key at \(name)."
        alert.addButton(withTitle: "Remove")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        do {
            try ProviderCredentials.forgetKey(for: provider)
            notice("No \(name) key remains in the app’s Keychain item.")
        } catch {
            notice("Keychain unavailable. The saved item may remain.")
        }
    }

    private func notice(_ text: String) {
        let alert = NSAlert()
        alert.messageText = text
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    @objc private func showAbout() {
        let alert = NSAlert()
        alert.messageText = "Skydive Menu"
        alert.informativeText = ShellStatus.description
        alert.addButton(withTitle: "OK")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }

    @objc private func quitPreview() {
        NSApp.terminate(nil)
    }
}

@MainActor
func launchMenu() {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let delegate = MenuDelegate()
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
}
#endif

import Foundation

@main
struct MenuEntry {
    @MainActor
    static func main() {
        if CommandLine.arguments.dropFirst().elementsEqual(["--check"]) {
            print(ShellStatus.summary)
        } else if CommandLine.arguments.count != 1 {
            FileHandle.standardError.write(Data("Usage: SkydiveMenu [--check]\n".utf8))
            exit(2)
        } else {
            #if os(macOS)
            launchMenu()
            #else
            FileHandle.standardError.write(Data("The menu bar preview requires macOS.\n".utf8))
            exit(1)
            #endif
        }
    }
}
