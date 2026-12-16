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

        let about = NSMenuItem(title: "About This Preview", action: #selector(showAbout), keyEquivalent: "")
        about.target = self
        menu.addItem(about)

        let quit = NSMenuItem(title: "Quit Skydive Menu", action: #selector(quitPreview), keyEquivalent: "")
        quit.target = self
        menu.addItem(quit)
        item.menu = menu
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
