"""Explicit, exact-window native port for the pinned synthetic FixtureApp only.

No OS hooks run on import. Native behavior requires physical Mac validation;
this module is not selected by a launcher or network endpoint.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
from pathlib import Path
import re

from app.native.backend import NativeError, Window as NativeWindow
from app.native.macos_backend import MacOSBackend

from .core import FIXTURE_BUNDLE, Observation, Proposal, SessionDenied, Window


class _FixtureCapture(MacOSBackend):
    """Reuse the single-window ScreenCaptureKit filter without widening legacy scopes."""

    def __init__(self, bundle: Path, digest: str):
        super().__init__()
        if not self.is_available():
            raise SessionDenied("fixture_macos_dependencies_required")
        self.bundle = bundle.resolve()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SessionDenied("fixture_digest_invalid")
        self.digest = digest

    def _running(self, app):
        if app != FIXTURE_BUNDLE:
            raise NativeError("native_app_not_allowed")
        applications = self.appkit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(app)
        if len(applications) != 1:
            raise NativeError("native_app_not_running")
        candidate = applications[0]
        bundle_url, executable_url = candidate.bundleURL(), candidate.executableURL()
        if not bundle_url or not executable_url or Path(str(bundle_url.path())).resolve() != self.bundle:
            raise NativeError("native_fixture_identity_mismatch")
        executable = Path(str(executable_url.path()))
        if (executable != self.bundle / "Contents/MacOS/FixtureApp"
                or executable.resolve() != executable or not executable.is_file()):
            raise NativeError("native_fixture_identity_mismatch")
        with executable.open("rb") as file:
            actual = hashlib.file_digest(file, "sha256").hexdigest()
        if not hmac.compare_digest(actual, self.digest):
            raise NativeError("native_fixture_identity_mismatch")
        return candidate

    def identity(self, window_id: int) -> Window:
        app = self._running(FIXTURE_BUNDLE)
        date = app.launchDate()
        if date is None or not app.isActive():
            raise NativeError("native_fixture_not_active")
        pid = int(app.processIdentifier())
        windows = self.windows(FIXTURE_BUNDLE)
        if windows != (NativeWindow(FIXTURE_BUNDLE, pid, window_id),):
            raise NativeError("native_window_changed")
        return Window(FIXTURE_BUNDLE, pid, window_id, str(date.timeIntervalSince1970()))

    def search_field(self, window: Window):
        if self.identity(window.window_id) != window:
            raise NativeError("native_window_changed")
        secure, nodes = self._tree(window.pid)
        if secure:
            raise NativeError("native_paused")
        app = self.ax.AXUIElementCreateApplication(window.pid)
        active = self._read(app, "AXFocusedWindow")
        # Require exactly one recognized fixture search field inside the focused window.
        fields = []
        for element, role, _ in nodes:
            if role != "AXTextField" or self._read(element, "AXIdentifier") != "search-field":
                continue
            if self._read(element, "AXWindow") == active:
                fields.append(element)
        if active is None or len(fields) != 1:
            raise NativeError("native_fixture_search_field_unverified")
        return app, fields[0]


class MacFixturePort:
    """Native read/act bridge scoped to one locally identified synthetic fixture."""

    def __init__(self, *, bundle: Path, sha256: str, window_id: int, exact_text: str):
        if not 0 < len(exact_text) <= 80 or not exact_text.isprintable():
            raise SessionDenied("fixture_text_invalid")
        self._backend = _FixtureCapture(bundle, sha256)
        self._text = exact_text
        self._revision = 1
        try:
            self.window = self._backend.identity(window_id)
        except (NativeError, OSError, ValueError):
            raise SessionDenied("fixture_window_required") from None

    @staticmethod
    def list_window_ids(*, bundle: Path, sha256: str) -> tuple[int, ...]:
        # Window metadata only. No frame capture, focus or input calls.
        backend = _FixtureCapture(bundle, sha256)
        try:
            windows = backend.windows(FIXTURE_BUNDLE)
            return tuple(window.window_id for window in windows if window.window_id > 0)
        except (NativeError, OSError, ValueError):
            raise SessionDenied("fixture_window_unavailable") from None

    def _scope(self, window: Window):
        if window != self.window:
            raise NativeError("native_window_changed")
        return self._backend.search_field(window)

    async def observe(self, window: Window) -> Observation:
        def capture():
            self._scope(window)
            jpeg = self._backend.capture_window(NativeWindow(window.bundle, window.pid, window.window_id))
            self._scope(window)
            return Observation(window, self._revision, True, jpeg)
        try:
            return await asyncio.to_thread(capture)
        except (NativeError, OSError, ValueError):
            raise SessionDenied("frame_capture_blocked") from None

    async def still_current(self, observation: Observation) -> bool:
        if observation.window != self.window or observation.revision != self._revision:
            return False
        try:
            await asyncio.to_thread(self._scope, observation.window)
            return True
        except (NativeError, OSError, ValueError):
            return False

    async def apply_fixture(self, observation: Observation, proposal: Proposal) -> None:
        # No background input worker or OS-wide keyboard event: check and set
        # on the same event-loop dispatch boundary. Stop cannot undo an AX write.
        if observation.window != self.window or observation.revision != self._revision:
            raise SessionDenied("window_or_frame_changed")
        try:
            app, field = self._scope(observation.window)
            ax = self._backend.ax
            if proposal == Proposal("focus_search"):
                status = ax.AXUIElementSetAttributeValue(field, "AXFocused", True)
            elif (proposal == Proposal("type_search", self._text)
                  and self._backend._read(app, "AXFocusedUIElement") == field):
                status = ax.AXUIElementSetAttributeValue(field, "AXValue", self._text)
            else:
                raise NativeError("native_action_not_allowed")
            if status != 0:
                raise NativeError("native_action_failed")
        except (NativeError, OSError, ValueError):
            raise SessionDenied("fixture_action_blocked") from None
        self._revision += 1
