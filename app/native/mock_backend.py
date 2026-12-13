"""Injected fixture backend; never selected by production configuration."""
from __future__ import annotations

import base64

from .backend import ActionResult, AxRef, NativeError, Snapshot, Window

_JPEG = base64.b64decode("/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYxLjE5LjEwMQD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABLAAEBAAAAAAAAAAAAAAAAAAAABwEBAAAAAAAAAAAAAAAAAAAAABABAAAAAAAAAAAAAAAAAAAAABEBAAAAAAAAAAAAAAAAAAAAAP/AABEIABAAEAMBIgACEQADEQD/2gAMAwEAAhEDEQA/AL+AD//Z")


class MockBackend:
    name = "mock"

    def __init__(self, *, secure=False):
        self.secure = secure
        self.captures = 0

    def is_available(self):
        return True

    def ax_snapshot(self, app):
        if self.secure:
            return Snapshot(paused=True)
        return Snapshot(tuple(AxRef(f"e{i}", "AXMenuBarItem", "View" if i == 1 else None) for i in range(1, 13)))

    def ax_click(self, app, ref):
        if self.secure:
            raise NativeError("native_paused")
        return ActionResult(True, "ax_click")

    def ax_type(self, app, ref, text):
        if self.secure:
            raise NativeError("native_paused")
        return ActionResult(True, "ax_type")

    def ax_menu(self, app, path):
        return ActionResult(True, "ax_menu")

    def windows(self, app):
        return (Window(app, 123, 42),)

    def capture_window(self, window):
        if self.secure:
            raise NativeError("native_paused")
        self.captures += 1
        comment = bytes([self.captures % 255])
        return _JPEG[:2] + b"\xff\xfe\x00\x03" + comment + _JPEG[2:]

    def app_open(self, app):
        return ActionResult(True, "app_open")

    def app_quit(self, app):
        return ActionResult(True, "app_quit")
