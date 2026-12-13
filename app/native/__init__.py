"""Opt-in native operations; mock backends are injected by tests only."""
from __future__ import annotations

import os
import sys
from functools import lru_cache

from .backend import APPS, NativeBackend, NativeError


def enabled() -> bool:
    return os.getenv("NATIVE_ENABLED", "false").strip().lower() == "true"


def allowed_bundle(app: str) -> str:
    value = APPS.get(app.strip().casefold(), app.strip())
    enabled_apps = {name.strip() for name in os.getenv("NATIVE_APPS_ALLOW", "").split(",")}
    if value not in APPS.values() or value not in enabled_apps:
        raise NativeError("native_app_not_allowed")
    return value


@lru_cache(maxsize=1)
def _real_backend() -> NativeBackend:
    from .macos_backend import MacOSBackend
    return MacOSBackend()


def get_backend() -> NativeBackend:
    if not enabled():
        raise NativeError("native_disabled")
    if os.getenv("NATIVE_BACKEND", "auto").strip().lower() not in {"auto", "macos"} or sys.platform != "darwin":
        raise NativeError("native_macos_required")
    backend = _real_backend()
    if not backend.is_available():
        raise NativeError("native_dependencies_required", "Install the optional macOS packages listed in docs/native-mac-verification.md.")
    return backend
