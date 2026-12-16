import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.live_session.core import FIXTURE_BUNDLE, Observation, Proposal, SessionDenied, Window
from app.live_session.macos_fixture import MacFixturePort, _FixtureCapture
from app.native.backend import NativeError

WINDOW = Window(FIXTURE_BUNDLE, 5, 8, "launch")


class MacFixtureTests(unittest.IsolatedAsyncioTestCase):
    async def test_scope_is_rechecked_before_native_input(self):
        with (
            patch("app.live_session.macos_fixture._FixtureCapture") as backend,
        ):
            b = backend.return_value
            b.identity.return_value = WINDOW
            b.search_field.side_effect = NativeError("native_window_changed")
            port = MacFixturePort(bundle=Path("fixture"), sha256="a" * 64, window_id=8, exact_text="Demo")
            with self.assertRaisesRegex(SessionDenied, "fixture_action_blocked"):
                await port.apply_fixture(Observation(WINDOW, 1, True, b""), Proposal("focus_search"))
            b.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_only_approved_text_is_written_to_the_focused_fixture_field(self):
        with patch("app.live_session.macos_fixture._FixtureCapture") as backend:
            b = backend.return_value
            b.identity.return_value = WINDOW
            b.search_field.return_value = ("app", "field")
            b._read.return_value = "field"
            b.ax.AXUIElementSetAttributeValue.return_value = 0
            port = MacFixturePort(bundle=Path("fixture"), sha256="a" * 64, window_id=8, exact_text="Demo")
            obs = Observation(WINDOW, 1, True, b"")
            with self.assertRaisesRegex(SessionDenied, "fixture_action_blocked"):
                await port.apply_fixture(obs, Proposal("type_search", "Other"))
            b.ax.AXUIElementSetAttributeValue.assert_not_called()
            await port.apply_fixture(obs, Proposal("type_search", "Demo"))
            b.ax.AXUIElementSetAttributeValue.assert_called_once_with("field", "AXValue", "Demo")
            with self.assertRaisesRegex(SessionDenied, "window_or_frame_changed"):
                await port.apply_fixture(obs, Proposal("type_search", "Demo"))

    def test_native_source_refuses_mismatched_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "FixtureApp.app"
            executable = bundle / "Contents/MacOS/FixtureApp"
            executable.parent.mkdir(parents=True)
            executable.write_bytes(b"fixture")
            # Mirror the production constructor: Windows temp paths may use 8.3 aliases.
            bundle = bundle.resolve(strict=True)
            executable = executable.resolve(strict=True)
            def url(path):
                return SimpleNamespace(path=lambda: str(path))
            app = SimpleNamespace(bundleURL=lambda: url(bundle), executableURL=lambda: url(executable))
            workspace = SimpleNamespace(runningApplicationsWithBundleIdentifier_=lambda _: [app])
            adapter = _FixtureCapture.__new__(_FixtureCapture)
            adapter.bundle = bundle
            adapter.digest = hashlib.sha256(b"fixture").hexdigest()
            adapter.appkit = SimpleNamespace(NSRunningApplication=workspace)
            self.assertIs(adapter._running(FIXTURE_BUNDLE), app)
            executable.write_bytes(b"replacement")
            with self.assertRaisesRegex(NativeError, "native_fixture_identity_mismatch"):
                adapter._running(FIXTURE_BUNDLE)

    def test_enumeration_reports_only_identifiers_and_never_captures(self):
        with patch("app.live_session.macos_fixture._FixtureCapture") as backend:
            b = backend.return_value
            b.windows.return_value = [SimpleNamespace(window_id=81), SimpleNamespace(window_id=0)]
            self.assertEqual(MacFixturePort.list_window_ids(bundle=Path("fixture"), sha256="a" * 64), (81,))
            b.windows.assert_called_once_with(FIXTURE_BUNDLE)
            b.capture_window.assert_not_called()
            b.search_field.assert_not_called()


if __name__ == "__main__":
    unittest.main()
