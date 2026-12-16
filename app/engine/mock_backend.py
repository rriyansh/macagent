"""Synthetic fixtures and the non-actuating upstream dry-run backend."""
from __future__ import annotations

from io import BytesIO


DEMO_REQUEST = "open Safari"
PLANNER_LINES = ('click 0 0', 'type "Phase 1 rehearsal"', 'wait 1', 'done "Preview complete"')


class MockSkydiveBackend:
    """Provides a synthetic frame and records calls; never forwards native events."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.mapped_events = 0

    def capture_frame(self) -> bytes:
        from PIL import Image

        self.calls.append("capture_frame")
        buf = BytesIO()
        Image.new("RGB", (1, 1), (255, 255, 255)).save(buf, format="JPEG")
        return buf.getvalue()

    def post(self, _event) -> None:
        # Upstream Executor maps would-be OS events here. No system APIs exist on this sink.
        self.calls.append("mapped_event")
        self.mapped_events += 1
