"""UNVERIFIED ON REAL MAC — see docs/native-mac-verification.md."""
from __future__ import annotations

import secrets
import sys
import threading
import time
from functools import wraps

from .backend import APPS, ActionResult, AxRef, NativeError, Snapshot, Window

SAFE_ROLES = {"AXApplication", "AXWindow", "AXToolbar", "AXGroup", "AXButton", "AXMenuBar",
              "AXMenuBarItem", "AXMenu", "AXMenuItem", "AXList", "AXScrollArea", "AXOutline",
              "AXTextArea", "AXTextField", "AXSplitter", "AXSplitGroup", "AXTabGroup"}
SAFE_LABELS = {"View", "Go", "Window", "Help", "Toolbar", "Sidebar", "Back", "Forward",
               "Up", "Down", "Search", "File", "Edit", "Finder", "Notes", "TextEdit"}
FINDER_VIEW = ("View",)


def guarded(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except NativeError:
            raise
        except Exception:
            raise NativeError("native_operation_failed") from None
    return wrapper


class MacOSBackend:
    name = "macos"

    def __init__(self) -> None:
        self._refs = {}
        self._lock = threading.RLock()
        self.ax = self.appkit = self.sck = self.cg = self.foundation = None
        if sys.platform == "darwin":
            try:
                import ApplicationServices
                import AppKit
                import ScreenCaptureKit
                import Quartz
                import Foundation
                self.ax, self.appkit, self.sck, self.cg, self.foundation = (
                    ApplicationServices, AppKit, ScreenCaptureKit, Quartz, Foundation)
            except ImportError:
                pass

    def is_available(self) -> bool:
        return bool(self.ax and getattr(self.sck, "SCScreenshotManager", None))

    def _permission(self) -> None:
        if not self.ax.AXIsProcessTrusted():
            raise NativeError("accessibility_permission_required", "System Settings > Privacy & Security > Accessibility")

    def _running(self, app):
        if app not in APPS.values():
            raise NativeError("native_app_not_allowed")
        active = self.appkit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(app)
        if len(active) != 1:
            raise NativeError("native_app_not_running")
        return active[0]

    def _read(self, element, attribute):
        status, value = self.ax.AXUIElementCopyAttributeValue(element, attribute, None)
        return value if status == 0 else None

    def _tree(self, pid, *, inspect_menu=False):
        self._permission()
        application = self.ax.AXUIElementCreateApplication(pid)
        focused = self._read(application, "AXFocusedWindow")
        if focused is None:
            raise NativeError("native_window_not_focused")
        # Inspect only that window and its focused descendant. Never ask macOS
        # for AXValue, selected text, descriptions or user-supplied labels.
        nodes = [focused]
        if inspect_menu:
            menu = self._read(application, "AXMenuBar")
            if menu is not None:
                nodes.append(menu)
        focus = self._read(application, "AXFocusedUIElement")
        if focus is not None:
            nodes.insert(0, focus)
        results = []
        seen = set()
        while nodes:
            element = nodes.pop(0)
            if element in seen:
                continue
            seen.add(element)
            if len(seen) > 200 or len(nodes) > 240:
                raise NativeError("native_tree_incomplete")
            role = self._read(element, "AXRole")
            subrole = self._read(element, "AXSubrole")
            if role is None:
                raise NativeError("native_tree_incomplete")
            if "secure" in str(role).lower() or "secure" in str(subrole).lower():
                return True, ()
            if role in SAFE_ROLES:
                label = self._read(element, "AXTitle") if role in {"AXButton", "AXMenuBarItem", "AXMenuItem"} else None
                results.append((element, role, label if isinstance(label, str) and label in SAFE_LABELS else None))
            children = self._read(element, "AXChildren")
            if children is not None:
                nodes.extend(children)
        return False, tuple(results)

    @guarded
    def ax_snapshot(self, app: str) -> Snapshot:
        pid = int(self._running(app).processIdentifier())
        with self._lock:
            self._refs.clear()
            secure, nodes = self._tree(pid, inspect_menu=True)
            if secure:
                return Snapshot(paused=True)
            epoch = secrets.token_hex(6)
            rows = []
            for index, (element, role, name) in enumerate(nodes):
                ref = f"e{index+1}-{epoch}"
                self._refs[ref] = (app, pid, element, role, name, time.monotonic() + 40)
                rows.append(AxRef(ref, role, name))
            return Snapshot(tuple(rows))

    def _target(self, app, ref):
        entry = self._refs.pop(ref, None)
        if entry is None or entry[0] != app or entry[5] <= time.monotonic():
            raise NativeError("native_ref_stale")
        _, pid, element, role, name, _ = entry
        if int(self._running(app).processIdentifier()) != pid:
            raise NativeError("native_ref_stale")
        secure, rows = self._tree(pid, inspect_menu=True)
        if secure:
            raise NativeError("native_paused")
        if not any(item[0] == element and item[1:] == (role, name) for item in rows):
            raise NativeError("native_ref_stale")
        return element, role, name

    @guarded
    def ax_click(self, app: str, ref: str) -> ActionResult:
        with self._lock:
            element, role, label = self._target(app, ref)
            if app != APPS["finder"] or role != "AXMenuBarItem" or label != "View":
                raise NativeError("native_click_not_allowed")
            if self.ax.AXUIElementPerformAction(element, "AXPress") != 0:
                raise NativeError("native_action_failed")
            return ActionResult(True, "ax_click")

    @guarded
    def ax_type(self, app: str, ref: str, text: str) -> ActionResult:
        if app != APPS["textedit"]:
            raise NativeError("native_target_not_allowed")
        if not isinstance(text, str) or not 0 < len(text) <= 280 or not text.isprintable():
            raise NativeError("native_text_invalid")
        deadline = time.monotonic() + 5
        # The local owner, not the agent, must switch to TextEdit.
        while not self._running(app).isActive():
            if time.monotonic() >= deadline:
                raise NativeError("native_target_not_focused")
            time.sleep(0.1)
        with self._lock:
            element, role, _ = self._target(app, ref)
            if role != "AXTextArea":
                raise NativeError("native_target_not_allowed")
            pid = int(self._running(app).processIdentifier())
            target = self._read(self.ax.AXUIElementCreateApplication(pid), "AXFocusedUIElement")
            if element != target or not self._running(app).isActive():
                raise NativeError("native_target_not_focused")
            if self.ax.AXUIElementSetAttributeValue(element, "AXSelectedText", text) != 0:
                raise NativeError("native_action_failed")
            return ActionResult(True, "ax_type")

    @guarded
    def ax_menu(self, app: str, path: list[str]) -> ActionResult:
        if app != APPS["finder"] or tuple(path) != FINDER_VIEW:
            raise NativeError("native_menu_not_allowed")
        snapshot = self.ax_snapshot(app)
        matches = [item for item in snapshot.elements if item.name == "View" and item.role == "AXMenuBarItem"]
        if len(matches) != 1:
            raise NativeError("native_menu_missing")
        return self.ax_click(app, matches[0].ref)

    @guarded
    def app_open(self, app: str) -> ActionResult:
        if app not in APPS.values():
            raise NativeError("native_app_not_allowed")
        workspace = self.appkit.NSWorkspace.sharedWorkspace()
        url = workspace.URLForApplicationWithBundleIdentifier_(app)
        if url is None or not workspace.openURL_(url):
            raise NativeError("native_action_failed")
        return ActionResult(True, "app_open")

    @guarded
    def app_quit(self, app: str) -> ActionResult:
        if app == APPS["finder"]:
            raise NativeError("native_app_protected")
        if not self._running(app).terminate():
            raise NativeError("native_action_failed")
        return ActionResult(True, "app_quit")

    def _callback(self, register):
        done = threading.Event()
        outcome = []
        def on_result(value, error):
            outcome[:] = [value, error]
            done.set()
        register(on_result)
        if not done.wait(2) or not outcome or outcome[1] is not None or outcome[0] is None:
            raise NativeError("native_capture_unavailable")
        return outcome[0]

    def _shareable(self, app):
        self._permission()
        if not self.cg.CGPreflightScreenCaptureAccess():
            raise NativeError("screen_recording_permission_required", "System Settings > Privacy & Security > Screen & System Audio Recording")
        pid = int(self._running(app).processIdentifier())
        share = self._callback(lambda cb: self.sck.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(True, True, cb))
        return [(pid, item) for item in share.windows() if item.owningApplication() is not None
                and str(item.owningApplication().bundleIdentifier()) == app
                and int(item.owningApplication().processID()) == pid and int(item.windowLayer()) == 0]

    @guarded
    def windows(self, app: str) -> tuple[Window, ...]:
        return tuple(Window(app, pid, int(item.windowID())) for pid, item in self._shareable(app))

    @guarded
    def capture_window(self, window: Window) -> bytes:
        # Experimental privacy boundary: only the locally selected, *single*
        # eligible window. Refuse ambiguous window/AX associations.
        approved = [(pid, item) for pid, item in self._shareable(window.bundle)]
        if len(approved) != 1 or ((approved[0][0], int(approved[0][1].windowID())) != (window.pid, window.window_id)):
            raise NativeError("native_window_changed")
        if not self._running(window.bundle).isActive() or self._tree(window.pid)[0]:
            raise NativeError("native_paused")
        item = approved[0][1]
        rect = item.frame()
        if rect.size.width <= 0 or rect.size.height <= 0:
            raise NativeError("native_capture_unavailable")
        scale = min(1.0, 1280 / rect.size.width, 720 / rect.size.height)
        cfg = self.sck.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(max(1, int(rect.size.width * scale)))
        cfg.setHeight_(max(1, int(rect.size.height * scale)))
        cfg.setShowsCursor_(False)
        source = self.sck.SCContentFilter.alloc().initWithDesktopIndependentWindow_(item)
        image = self._callback(lambda cb: self.sck.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(source, cfg, cb))
        if not self._running(window.bundle).isActive() or self._tree(window.pid)[0]:
            raise NativeError("native_paused")
        data = self.foundation.NSMutableData.data()
        dest = self.cg.CGImageDestinationCreateWithData(data, "public.jpeg", 1, None)
        self.cg.CGImageDestinationAddImage(dest, image, {self.cg.kCGImageDestinationLossyCompressionQuality: 0.6})
        if not self.cg.CGImageDestinationFinalize(dest):
            raise NativeError("native_capture_unavailable")
        return bytes(data)
