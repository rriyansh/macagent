"""Onboarding: mocked permission/provider/probe paths + integration."""
import tempfile
import unittest
from pathlib import Path

from app.onboarding import OnboardingError, OnboardingFlow, SETTINGS_URLS


def make_flow(tmp, granted=True, codex=(0, "Logged in"), http=None):
    opened = []
    flow = OnboardingFlow(
        permission_api={name: (lambda: granted) for name in
                        ("screen_recording", "accessibility",
                         "input_monitoring", "microphone")},
        opener=opened.append,
        runner=lambda argv: codex,
        which=lambda name: "/usr/local/bin/codex",
        http_json=http or (lambda url, headers=None: {"models": [{"name": "qwen3:4b"}]}),
        store_path=Path(tmp) / "provider.json")
    return flow, opened


class PermissionPathTests(unittest.TestCase):
    def test_granted_each_permission(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, opened = make_flow(tmp, granted=True)
            flow.set_microphone_enabled(True)
            for name in ("screen_recording", "accessibility",
                         "input_monitoring", "microphone"):
                result = flow.request_permission(name)
                self.assertEqual(result["status"], "ok")
            self.assertEqual(opened, [])

    def test_denied_opens_correct_settings_pane_with_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, opened = make_flow(tmp, granted=False)
            for name in ("screen_recording", "accessibility", "input_monitoring"):
                result = flow.request_permission(name)
                self.assertTrue(result["settings_opened"])
                self.assertEqual(result["settings_url"], SETTINGS_URLS[name])
                self.assertTrue(result["message"])
            self.assertEqual(opened, [SETTINGS_URLS[n] for n in
                                      ("screen_recording", "accessibility",
                                       "input_monitoring")])

    def test_microphone_hidden_until_toggle(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp)
            self.assertNotIn("microphone",
                             [r["name"] for r in flow.ui_state()["permissions"]])
            with self.assertRaises(OnboardingError):
                flow.request_permission("microphone")
            flow.set_microphone_enabled(True)
            self.assertIn("microphone",
                          [r["name"] for r in flow.ui_state()["permissions"]])


class ProviderPathTests(unittest.TestCase):
    def test_chatgpt_plan_reuses_codex_login_stores_no_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp)
            result = flow.connect_chatgpt_plan()
            self.assertTrue(result["connected"])
            self.assertEqual(flow.provider["provider"], "chatgpt:")
            self.assertNotIn("api_key", flow.provider)

    def test_codex_not_logged_in_instructs_login_and_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp, codex=(1, "Not logged in"))
            with self.assertRaises(OnboardingError) as ctx:
                flow.connect_chatgpt_plan()
            self.assertEqual(ctx.exception.code, "codex_not_logged_in")
            self.assertIn("codex login", str(ctx.exception))

    def test_api_key_written_to_local_store_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp)
            result = flow.connect_api_key("openai", "sk-test-123")
            self.assertTrue(result["connected"])
            self.assertEqual(flow.provider["env_var"], "OPENAI_API_KEY")
            self.assertTrue((Path(tmp) / "provider.json").is_file())

    def test_local_fetch_models_and_connect(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp)
            self.assertEqual(flow.fetch_local_models(), ["qwen3:4b"])
            result = flow.connect_local()
            self.assertTrue(result["connected"])
            self.assertEqual(flow.provider["model"], "qwen3:4b")

    def test_probe_failure_typed_error(self):
        def boom(url, headers=None):
            raise ConnectionError("down")
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp, http=boom)
            with self.assertRaises(OnboardingError) as ctx:
                flow.connect_local()
            self.assertIn(ctx.exception.code,
                          ("local_server_unreachable", "provider_probe_failed"))
            self.assertFalse(flow.connected)


class IntegrationTests(unittest.TestCase):
    def test_no_permissions_no_provider_to_session_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow, _ = make_flow(tmp, granted=True)
            self.assertFalse(flow.session_available())
            for name in ("screen_recording", "accessibility", "input_monitoring"):
                flow.request_permission(name)
            self.assertFalse(flow.session_available())  # provider still missing
            flow.connect_local()
            self.assertTrue(flow.session_available())
            self.assertTrue(flow.ui_state()["session_available"])


if __name__ == "__main__":
    unittest.main()
