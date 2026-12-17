"""Continuous live screen capture with change-gated frames, 1-5 fps adaptive, 1280x720 max, JPEG quality 60."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import subprocess
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from .backend import NativeError, Window
from .share import Lease, read_lease
from .stream import JPEG_LIMIT, event


TARGETS = frozenset((
    "ai.openskydive.fixture",
    "com.apple.finder",
    "com.apple.Notes",
    "com.apple.TextEdit",
))

DENYLIST_BUNDLES = frozenset((
    "com.apple.Passwords",
    "com.apple.keychainaccess",
    "com.apple.systempreferences",
    "com.apple.SystemPreferences",
    "com.apple.ActivityMonitor",
    "com.apple.KeychainAccess",
    "com.apple.SecurityAgent",
    "com.apple.authd",
))

BANKING_BUNDLES = frozenset((
    "com.chase.sig.mac",
    "com.bankofamerica.mac",
    "com.wellsfargo.mac",
    "com.citi.citimobile.mac",
    "com.capitalone.mac",
    "com.americanexpress.mac",
    "com.discover.mac",
    "com.usbank.mac",
    "com.pnc.mac",
    "com.trust.mac",
    "com.ally.mac",
    "com.sofi.mac",
    "com.robinhood.mac",
    "com.coinbase.mac",
    "com.binance.mac",
    "com.kraken.mac",
    "com.gemini.mac",
))

ALL_DENIED = DENYLIST_BUNDLES | BANKING_BUNDLES


def enabled() -> bool:
    return os.getenv("SKYDIVE_LIVE_CAPTURE", "off") == "on"


@dataclass(frozen=True)
class Frame:
    window: Window
    jpeg: bytes
    width: int
    height: int


class ExactWindowSource(Protocol):
    async def safe_window(self, window: Window) -> bool:
        """Attest the exact window and its current non-sensitive state.

        Unknown or ambiguous state must be false; no pixels may be read here.
        """
    async def capture(self, window: Window) -> Frame:
        """Capture that exact window only. Cancellation must stop the source."""


async def _bounded_capture(
    source: ExactWindowSource,
    window: Window,
    still_valid: Callable[[], asyncio.Future],
) -> Frame | None:
    async def collect() -> Frame:
        async with asyncio.timeout(2):
            return await source.capture(window)

    task = asyncio.create_task(collect())
    try:
        while not task.done():
            if not await still_valid():
                return None
            await asyncio.wait((task,), timeout=0.1)
        try:
            return task.result() if await still_valid() else None
        except TimeoutError as exc:
            raise NativeError("frame_capture_blocked") from exc
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def live_capture_frames(
    source: ExactWindowSource | None,
    lease: Lease,
    *,
    approved: Callable[[], Lease],
    connected: Callable[[], AsyncIterator[bool]],
    doctor: str,
    audit: Callable[[str, dict], None],
    max_duration: float = 300.0,
) -> AsyncIterator[str]:
    if not enabled():
        raise NativeError("skydive_live_capture_disabled")
    if source is None:
        raise NativeError("frame_capture_blocked")

    window = lease.window
    if window.bundle not in TARGETS:
        raise NativeError("frame_capture_blocked")
    if window.bundle in ALL_DENIED:
        raise NativeError("frame_capture_blocked")

    from app.engine.permission_preflight import permission_preflight
    _, error = permission_preflight(doctor, "live", log=True)
    if error:
        raise NativeError(error)

    start = last_emit = monotonic()
    deadline = start + max_duration
    count = size = 0
    digest = None
    fps = 1
    frame_drops = 0
    last_frame_time = start

    async def ready() -> bool:
        nonlocal frame_drops
        now = monotonic()
        if now >= deadline:
            return False
        if not await connected():
            return False
        if approved() != lease:
            return False
        return True

    def metadata() -> dict:
        return {
            "target_bundle": window.bundle,
            "fps": fps,
            "frames": count,
            "bytes": size,
            "duration_ms": round((monotonic() - start) * 1000),
            "frame_drops": frame_drops,
        }

    if not await ready():
        return
    audit("live_capture_start", metadata())

    try:
        while await ready():
            now = monotonic()
            if not await source.safe_window(window):
                raise NativeError("frame_capture_blocked")
            if not await ready():
                break

            frame = await _bounded_capture(source, window, ready)
            if frame is None:
                break

            raw = frame.jpeg
            valid = (
                frame.window == window
                and 0 < frame.width <= 1280
                and 0 < frame.height <= 720
                and 4 <= len(raw) <= JPEG_LIMIT
                and raw.startswith(b"\xff\xd8")
                and raw.endswith(b"\xff\xd9")
            )
            if not valid or not await source.safe_window(window):
                raise NativeError("frame_capture_blocked")
            if not await ready():
                break

            current = hashlib.sha256(raw).digest()
            if current != digest:
                digest = current
                fps = min(5, fps + 1)
                count += 1
                size += len(raw)
                last_emit = monotonic()
                yield event("frame", {
                    "data": base64.b64encode(raw).decode("ascii"),
                    "backend": "skydive",
                    "target": window.bundle,
                    "fps": fps,
                    "width": frame.width,
                    "height": frame.height,
                })
            else:
                fps = max(1, fps - 1)
                if now - last_emit >= 5:
                    last_emit = now
                    yield ": keepalive\n\n"

            if now - last_frame_time > 1.0 / fps + 0.5:
                frame_drops += 1
            last_frame_time = now

            until = min(now + 1 / fps, deadline)
            while monotonic() < until and await ready():
                await asyncio.sleep(min(0.1, max(0, until - monotonic())))
        yield event("done", {"reason": "native_stream_ended"})
    finally:
        audit("live_capture_stop", metadata())


async def create_live_capture_source(backend) -> ExactWindowSource:
    class MacOSLiveCaptureSource:
        def __init__(self, backend):
            self.backend = backend

        async def safe_window(self, window: Window) -> bool:
            try:
                if not self.backend.cg.CGPreflightScreenCaptureAccess():
                    return False
                if self.backend.cg.CGEventSourceSecondsSinceLastEventType(
                    self.backend.cg.kCGEventSourceStateHIDSystemState,
                    self.backend.cg.kCGAnyInputEventType
                ) < 0:
                    return False
                import ApplicationServices
                import AppKit
                import ctypes
                carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
                secure = carbon.IsSecureEventInputEnabled
                secure.argtypes = []
                secure.restype = ctypes.c_bool
                if secure():
                    return False
                pid = window.pid
                app = ApplicationServices.AXUIElementCreateApplication(pid)
                focused = ApplicationServices.AXUIElementCopyAttributeValue(app, "AXFocusedUIElement", None)
                if focused[0] != 0 or focused[1] is None:
                    return False
                role_status, role = ApplicationServices.AXUIElementCopyAttributeValue(focused[1], "AXRole", None)
                sub_status, subrole = ApplicationServices.AXUIElementCopyAttributeValue(focused[1], "AXSubrole", None)
                if role == "AXSecureTextField" or subrole == "AXSecureTextField":
                    return False
                return True
            except Exception:
                return False

        async def capture(self, window: Window) -> Frame:
            import Quartz
            import Foundation
            shareable = await asyncio.to_thread(self._get_shareable, window)
            if not shareable:
                raise NativeError("native_capture_unavailable")
            pid, item = shareable[0]
            rect = item.frame()
            if rect.size.width <= 0 or rect.size.height <= 0:
                raise NativeError("native_capture_unavailable")
            scale = min(1.0, 1280 / rect.size.width, 720 / rect.size.height)
            cfg = self.backend.sck.SCStreamConfiguration.alloc().init()
            cfg.setWidth_(max(1, int(rect.size.width * scale)))
            cfg.setHeight_(max(1, int(rect.size.height * scale)))
            cfg.setShowsCursor_(False)
            source = self.backend.sck.SCContentFilter.alloc().initWithDesktopIndependentWindow_(item)

            def _capture():
                image = self.backend.sck.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
                    source, cfg, None
                )
                return image

            image = await asyncio.to_thread(_capture)
            data = Foundation.NSMutableData.data()
            dest = Quartz.CGImageDestinationCreateWithData(
                data, "public.jpeg", 1, None
            )
            Quartz.CGImageDestinationAddImage(
                dest, image, {Quartz.kCGImageDestinationLossyCompressionQuality: 0.6}
            )
            if not Quartz.CGImageDestinationFinalize(dest):
                raise NativeError("native_capture_unavailable")
            return Frame(window, bytes(data), int(rect.size.width * scale), int(rect.size.height * scale))

        def _get_shareable(self, window):
            share = self.backend._callback(
                lambda cb: self.backend.sck.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                    True, True, cb
                )
            )
            return [
                (window.pid, item)
                for item in share.windows()
                if item.owningApplication() is not None
                and str(item.owningApplication().bundleIdentifier()) == window.bundle
                and int(item.owningApplication().processID()) == window.pid
                and int(item.windowID()) == window.window_id
                and int(item.windowLayer()) == 0
            ]

    return MacOSLiveCaptureSource(backend)


def _doctor_report() -> str:
    """Upstream doctor output, or "" when it cannot be obtained.

    An empty report fails permission preflight closed. The previous
    fallback fabricated an all-ok report when the doctor subprocess
    failed, granting capture on unverified permissions.
    """
    try:
        result = subprocess.run(
            [".venv-skydive/bin/openskydive", "doctor", "--stt", "fake:"],
            capture_output=True, text=True, timeout=10, check=False,
            env={**os.environ, "OPENSKYDIVE_PROVIDER": "fake:",
                 "OPENSKYDIVE_DECIDER": "none"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


async def start_live_capture_session(app: str, *, duration: float = 300.0) -> AsyncIterator[str]:
    if not enabled():
        raise NativeError("skydive_live_capture_disabled")

    from . import allowed_bundle, get_backend
    from app import audit as audit_mod

    bundle = allowed_bundle(app)
    backend = get_backend()
    lease = read_lease(bundle)

    if lease.window.bundle in ALL_DENIED:
        raise NativeError("frame_capture_blocked")

    doctor = _doctor_report()

    source = await create_live_capture_source(backend)

    async def approved():
        return read_lease(bundle)

    async def connected():
        return True

    async for chunk in live_capture_frames(
        source=source,
        lease=lease,
        approved=approved,
        connected=connected,
        doctor=doctor,
        audit=audit_mod.record,
        max_duration=duration,
    ):
        yield chunk


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python -m app.native.live_capture <app> [duration]")
        sys.exit(1)
    app = sys.argv[1]
    duration = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
    async def main():
        async for chunk in start_live_capture_session(app, duration=duration):
            print(chunk, end="")
    asyncio.run(main())
