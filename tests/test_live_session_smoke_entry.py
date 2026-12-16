import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.live_session.smoke import main

BASE = ["--bundle", "FixtureApp.app", "--sha256", "a" * 64]


class SmokeEntryTests(unittest.TestCase):
    def test_list_never_prompts_or_applies(self):
        with (
            patch("app.live_session.smoke.sys.platform", "darwin"),
            patch("app.live_session.smoke.sys.stdin", SimpleNamespace(isatty=lambda: True)),
            contextlib.redirect_stdout(io.StringIO()) as out,
            patch.object(out, "isatty", return_value=True),
            patch("app.live_session.macos_fixture.MacFixturePort") as port,
            patch("builtins.input", side_effect=AssertionError("No action prompt while listing")),
        ):
            port.list_window_ids.return_value = (24,)
            self.assertEqual(main([*BASE, "--list-windows"]), 0)
            self.assertEqual(json.loads(out.getvalue()), {"fixture_window_ids": [24], "frames_captured": 0})
            port.assert_not_called()
