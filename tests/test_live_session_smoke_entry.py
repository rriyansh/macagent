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

    def test_declining_cloud_does_not_create_the_port_or_load_a_key(self):
        with (
            patch("app.live_session.smoke.sys.platform", "darwin"),
            patch("app.live_session.smoke.sys.stdin", SimpleNamespace(isatty=lambda: True)),
            contextlib.redirect_stdout(io.StringIO()) as out,
            patch.object(out, "isatty", return_value=True),
            patch("app.live_session.smoke.choose_planner") as planner,
            patch("app.live_session.macos_fixture.MacFixturePort") as port,
            patch("builtins.input", return_value="RUN FIXTURE") as confirm,
        ):
            result = main([*BASE, "--window-id", "24", "--provider", "gemini"])
            self.assertEqual(result, 2)
            confirm.assert_called_once_with("Type RUN CLOUD FIXTURE to proceed: ")
            planner.assert_not_called()
            port.assert_not_called()

    def test_cloud_planner_receives_only_the_selected_fixture_and_explicit_consent(self):
        from app.live_session.core import FIXTURE_BUNDLE, Window
        fixture = Window(FIXTURE_BUNDLE, 5, 24, "fixture")
        arguments = []
        class FakeSession:
            def __init__(self, consent, port, planner):
                arguments.append((consent, port, planner))
            async def run(self, instruction):
                self.instruction = instruction
                return ("done",)

        with (
            patch("app.live_session.smoke.sys.platform", "darwin"),
            patch("app.live_session.smoke.sys.stdin", SimpleNamespace(isatty=lambda: True)),
            contextlib.redirect_stdout(io.StringIO()) as out,
            patch.object(out, "isatty", return_value=True),
            patch("app.live_session.smoke.choose_planner") as planner,
            patch("app.live_session.smoke.Session", FakeSession),
            patch("app.live_session.macos_fixture.MacFixturePort") as port,
            patch("app.live_session.smoke.time.sleep"),
            patch("builtins.input", return_value="RUN CLOUD FIXTURE"),
        ):
            port.return_value.window = fixture
            self.assertEqual(main([*BASE, "--window-id", "24", "--provider", "gemini"]), 0)
            planner.assert_called_once_with("gemini", None)
            consent, _, selected = arguments[0]
            self.assertEqual(consent.window, fixture)
            self.assertTrue(consent.share_screen)
            self.assertEqual(consent.provider, "gemini")
            self.assertEqual(selected, planner.return_value)
            self.assertEqual(json.loads(out.getvalue().splitlines()[-1])["provider"], "gemini")
