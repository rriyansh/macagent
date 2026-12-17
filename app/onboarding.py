"""First-run onboarding: macOS permissions + model provider connection.

Single screen, three permission rows (Screen Recording, Accessibility,
Input Monitoring) plus optional Microphone behind a toggle, and one
provider row with three modes: ChatGPT plan via Codex CLI (reuses the
existing `codex login`, stores no key), API key (written only to the
local preference store ~/.macagent/provider.json, mode 0600, never a
.env file), or local Ollama/LM Studio server.

All OS/network effects are injectable so Linux tests mock every path;
the real implementations call the documented macOS APIs and open the
correct System Settings pane when a request returns False. Unverified
on real Mac.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

PERMISSIONS = ("screen_recording", "accessibility", "input_monitoring")
OPTIONAL_PERMISSIONS = ("microphone",)
SETTINGS_URLS = {
    "screen_recording":
        "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "accessibility":
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "input_monitoring":
        "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent",
    "microphone":
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
}
GUIDANCE = {
    "screen_recording": "Enable this app under Screen & System Audio Recording, then return here.",
    "accessibility": "Enable this app under Accessibility, then return here.",
    "input_monitoring": "Enable this app under Input Monitoring, then return here.",
    "microphone": "Enable this app under Microphone, then return here.",
}
# Hosted providers and the environment variable names documented for them.
API_PROVIDERS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
DEFAULT_LOCAL_URL = "http://localhost:11434"
STORE_PATH = Path.home() / ".macagent" / "provider.json"


class OnboardingError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# --- real macOS permission requests (guarded, unverified on real Mac) ---
def _request_screen_recording() -> bool:
    from Quartz import CGRequestScreenCaptureAccess
    return bool(CGRequestScreenCaptureAccess())


def _request_accessibility() -> bool:
    from ApplicationServices import AXIsProcessTrustedWithOptions
    from Foundation import NSDictionary
    options = NSDictionary.dictionaryWithObject_forKey_(
        True, "AXTrustedCheckOptionPrompt")
    return bool(AXIsProcessTrustedWithOptions(options))


def _request_input_monitoring() -> bool:
    from Quartz import CGRequestListenEventAccess
    return bool(CGRequestListenEventAccess())


def _request_microphone() -> bool:
    from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
    result: list[bool] = []
    AVCaptureDevice.requestAccessForMediaType_completionHandler_(
        AVMediaTypeAudio, lambda granted: result.append(bool(granted)))
    return bool(result and result[0])


REAL_PERMISSION_API = {
    "screen_recording": _request_screen_recording,
    "accessibility": _request_accessibility,
    "input_monitoring": _request_input_monitoring,
    "microphone": _request_microphone,
}


def _open_settings(url: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", url], check=False, timeout=5)


def _http_json(url: str, headers: dict | None = None) -> dict:
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode())


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10)
        return done.returncode, (done.stdout + done.stderr)
    except (OSError, subprocess.SubprocessError):
        return 1, ""


class OnboardingFlow:
    def __init__(self, *, permission_states: dict | None = None,
                 permission_api: dict | None = None, opener=None,
                 runner=None, which=None, http_json=None,
                 store_path: Path | None = None):
        self.states = {name: "not_determined"
                       for name in PERMISSIONS + OPTIONAL_PERMISSIONS}
        if permission_states:
            self.states.update(permission_states)
        self.microphone_enabled = False
        self._api = permission_api or REAL_PERMISSION_API
        self._opener = opener or _open_settings
        self._runner = runner or _run
        self._which = which or shutil.which
        self._http = http_json or _http_json
        self.store_path = store_path or STORE_PATH
        self.provider: dict | None = self._load_store()
        self.connected = False

    # -- state ---------------------------------------------------------
    def ui_state(self) -> dict:
        rows = [{"name": name, "status": self.states[name],
                 "optional": False} for name in PERMISSIONS]
        if self.microphone_enabled:
            rows.append({"name": "microphone",
                         "status": self.states["microphone"],
                         "optional": True})
        return {"permissions": rows,
                "microphone_enabled": self.microphone_enabled,
                "provider": self.provider, "connected": self.connected,
                "api_providers": API_PROVIDERS,
                "default_local_url": DEFAULT_LOCAL_URL,
                "session_available": self.session_available()}

    def session_available(self) -> bool:
        return (all(self.states[name] == "ok" for name in PERMISSIONS)
                and self.connected)

    # -- permissions ---------------------------------------------------
    def set_microphone_enabled(self, enabled: bool) -> dict:
        self.microphone_enabled = enabled
        return self.ui_state()

    def request_permission(self, name: str) -> dict:
        if name not in self.states:
            raise OnboardingError("unknown_permission", name)
        if name == "microphone" and not self.microphone_enabled:
            raise OnboardingError("microphone_not_enabled",
                                  "Toggle Microphone on before requesting it")
        granted = False
        if sys.platform == "darwin" or self._api is not REAL_PERMISSION_API:
            try:
                granted = bool(self._api[name]())
            except Exception:
                granted = False
        if granted:
            self.states[name] = "ok"
            return {"name": name, "status": "ok", "settings_opened": False}
        self.states[name] = "missing"
        self._opener(SETTINGS_URLS[name])
        return {"name": name, "status": "missing", "settings_opened": True,
                "settings_url": SETTINGS_URLS[name],
                "message": GUIDANCE[name]}

    def refresh_permission_states(self, states: dict) -> dict:
        self.states.update({k: v for k, v in states.items() if k in self.states})
        return self.ui_state()

    # -- provider store --------------------------------------------------
    def _load_store(self) -> dict | None:
        try:
            return json.loads(self.store_path.read_text())
        except (OSError, ValueError):
            return None

    def _save_store(self, provider: dict) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(json.dumps(provider))
        os.chmod(self.store_path, 0o600)
        self.provider = provider

    # -- provider modes --------------------------------------------------
    def codex_status(self) -> dict:
        binary = self._which("codex")
        if not binary:
            return {"installed": False, "logged_in": False,
                    "message": "Install the Codex CLI, then click Refresh."}
        code, output = self._runner([binary, "login", "status"])
        logged_in = code == 0 and "not logged in" not in output.lower()
        return {"installed": True, "logged_in": logged_in,
                "message": ("" if logged_in else
                            "Run `codex login` in a terminal, then click Refresh.")}

    def connect_chatgpt_plan(self) -> dict:
        status = self.codex_status()
        if not status["installed"]:
            raise OnboardingError("codex_not_installed", status["message"])
        if not status["logged_in"]:
            raise OnboardingError("codex_not_logged_in", status["message"])
        # Reuse existing Codex CLI login; no API key is stored.
        self._save_store({"mode": "chatgpt_plan", "provider": "chatgpt:"})
        return self.probe()

    def connect_api_key(self, provider: str, api_key: str,
                        model: str = "") -> dict:
        if provider not in API_PROVIDERS:
            raise OnboardingError("unknown_provider", provider)
        if not api_key.strip():
            raise OnboardingError("api_key_missing", API_PROVIDERS[provider])
        self._save_store({"mode": "api_key", "provider": provider,
                          "env_var": API_PROVIDERS[provider],
                          "api_key": api_key.strip(), "model": model})
        return self.probe()

    def fetch_local_models(self, base_url: str = DEFAULT_LOCAL_URL) -> list[str]:
        try:
            data = self._http(base_url.rstrip("/") + "/api/tags")
        except Exception as exc:
            raise OnboardingError("local_server_unreachable", str(exc)) from exc
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]

    def connect_local(self, base_url: str = DEFAULT_LOCAL_URL,
                      model: str = "") -> dict:
        models = self.fetch_local_models(base_url)
        chosen = model or (models[0] if models else "")
        if not chosen:
            raise OnboardingError("local_model_missing",
                                  "No models returned by the local server")
        self._save_store({"mode": "local", "provider": "ollama:",
                          "base_url": base_url.rstrip("/"), "model": chosen})
        return self.probe()

    # -- probe -------------------------------------------------------------
    def probe(self) -> dict:
        """Single non-destructive request confirming the provider responds."""
        if not self.provider:
            raise OnboardingError("provider_not_configured")
        mode = self.provider["mode"]
        try:
            if mode == "chatgpt_plan":
                if not self.codex_status()["logged_in"]:
                    raise OnboardingError("codex_not_logged_in")
            elif mode == "local":
                self.fetch_local_models(self.provider["base_url"])
            elif mode == "api_key":
                urls = {"openai": "https://api.openai.com/v1/models",
                        "openrouter": "https://openrouter.ai/api/v1/models",
                        "anthropic": "https://api.anthropic.com/v1/models",
                        "gemini": "https://generativelanguage.googleapis.com/v1beta/models"}
                self._http(urls[self.provider["provider"]],
                           {"Authorization": "Bearer " + self.provider["api_key"]})
        except OnboardingError:
            self.connected = False
            raise
        except Exception as exc:
            self.connected = False
            raise OnboardingError("provider_probe_failed", str(exc)) from exc
        self.connected = True
        return {"connected": True, "provider": self.provider["provider"],
                "session_available": self.session_available()}
