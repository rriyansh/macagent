"""Device-local UI preferences, never permissions or task authorization."""
from __future__ import annotations

import json
import os
import secrets
import stat
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace
from enum import Enum
from pathlib import Path
from types import MappingProxyType

from .live_capture import CaptureMetrics

_MAX_BYTES = 8192
_FILENAME = "live-preferences.json"


class PreferencesError(ValueError):
    """The configuration could not be safely read or written."""


class ActionPace(str, Enum):
    DELIBERATE = "deliberate"
    BALANCED = "balanced"
    FAST = "fast"


class ProviderSpeed(str, Enum):
    DEFAULT = "default"
    FASTEST = "fastest"


@dataclass(frozen=True)
class ProviderBudget:
    timeout_seconds: int
    max_output_tokens: int


# Delay only after normal action validation; never override a stop or approval.
ACTION_DELAY_SECONDS = MappingProxyType({
    ActionPace.DELIBERATE: 0.8, ActionPace.BALANCED: 0.35, ActionPace.FAST: 0.1,
})
PROVIDER_BUDGETS = MappingProxyType({
    ProviderSpeed.DEFAULT: ProviderBudget(12, 384),
    ProviderSpeed.FASTEST: ProviderBudget(8, 256),
})


def sanitize_instructions(value: str) -> str:
    """Keep short plain text; remove nonprinting controls, including bidi overrides."""
    if not isinstance(value, str):
        raise PreferencesError("invalid_custom_instructions")
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))
    value = "".join(ch for ch in value if ch == "\n" or not unicodedata.category(ch).startswith("C"))
    value = value.strip()
    if len(value) > 1000:
        raise PreferencesError("custom_instructions_too_long")
    return value


@dataclass(frozen=True)
class LivePreferences:
    action_pace: ActionPace = ActionPace.BALANCED
    provider_speed: ProviderSpeed = ProviderSpeed.DEFAULT
    custom_instructions: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.action_pace, ActionPace) or not isinstance(self.provider_speed, ProviderSpeed):
            raise PreferencesError("invalid_profile")
        object.__setattr__(self, "custom_instructions", sanitize_instructions(self.custom_instructions))

    def provider_context(self, *, configured_provider: str | None,
                         approved_provider: str | None) -> str | None:
        """Return optional user-level text, not system instructions or permission."""
        if configured_provider and configured_provider == approved_provider:
            return self.custom_instructions or None
        return None


def default_preferences_directory() -> Path:
    """A private per-user, per-device directory (not a project directory)."""
    return Path.home() / ".mac-agent-live"


class PreferenceStore:
    def __init__(self, directory: Path | None = None) -> None:
        self.directory = Path(os.path.abspath(directory or default_preferences_directory()))

    @contextmanager
    def _open_directory(self, *, create: bool):
        # No fallback through pathname-based checks on unsupported systems.
        if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "geteuid"):
            raise PreferencesError("private_preferences_storage_unavailable")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = None
        try:
            fd = os.open(self.directory.anchor, flags)
            for index, part in enumerate(self.directory.parts[1:]):
                final = index == len(self.directory.parts) - 2
                if create and final:
                    try:
                        os.mkdir(part, 0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                next_fd = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            if self.directory == Path(self.directory.anchor):
                raise PreferencesError("unsafe_preferences_directory")
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise PreferencesError("unsafe_preferences_directory")
            yield fd
        finally:
            if fd is not None:
                os.close(fd)

    @staticmethod
    def _validate_file(info: os.stat_result) -> None:
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or info.st_size > _MAX_BYTES):
            raise PreferencesError("unsafe_preferences_file")

    @classmethod
    def _read_at(cls, directory_fd: int, name: str = _FILENAME) -> bytes:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(name, flags, dir_fd=directory_fd)
        with os.fdopen(fd, "rb") as stream:
            cls._validate_file(os.fstat(stream.fileno()))
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise PreferencesError("unsafe_preferences_file")
        return raw

    def load(self) -> LivePreferences:
        try:
            with self._open_directory(create=False) as directory_fd:
                raw = self._read_at(directory_fd)
        except FileNotFoundError:
            return LivePreferences()
        except OSError:
            raise PreferencesError("preferences_read_failed") from None
        try:
            def unique_fields(pairs):
                fields = {}
                for key, val in pairs:
                    if key in fields:
                        raise ValueError
                    fields[key] = val
                return fields

            values = json.loads(raw, object_pairs_hook=unique_fields)
            if set(values) != {"version", "action_pace", "provider_speed", "custom_instructions"}:
                raise ValueError
            if type(values["version"]) is not int or values["version"] != 1:
                raise ValueError
            return LivePreferences(ActionPace(values["action_pace"]), ProviderSpeed(values["provider_speed"]),
                                   values["custom_instructions"])
        except (TypeError, ValueError, UnicodeError):
            raise PreferencesError("invalid_preferences_file") from None

    def save(self, preferences: LivePreferences) -> None:
        if type(preferences) is not LivePreferences:
            raise PreferencesError("invalid_preferences")
        content = json.dumps({
            "version": 1,
            "action_pace": preferences.action_pace.value,
            "provider_speed": preferences.provider_speed.value,
            "custom_instructions": preferences.custom_instructions,
        }, ensure_ascii=False).encode("utf-8")
        try:
            with self._open_directory(create=True) as directory_fd:
                self._replace_at(directory_fd, _FILENAME, content)
        except OSError:
            raise PreferencesError("preferences_write_failed") from None

    @classmethod
    def _replace_at(cls, directory_fd: int, filename: str, content: bytes) -> None:
        if len(content) > _MAX_BYTES:
            raise PreferencesError("unsafe_preferences_file")
        # Do not overwrite suspicious files, even though rename would be safe.
        try:
            cls._read_at(directory_fd, filename)
        except FileNotFoundError:
            pass
        name = f".preferences-{secrets.token_hex(16)}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(name, flags, 0o600, dir_fd=directory_fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, filename, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            os.fsync(directory_fd)
        finally:
            try:
                os.unlink(name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass

    def clear_custom_instructions(self) -> None:
        self.save(replace(self.load(), custom_instructions=""))


_METRICS_FILE = "capture-metrics.json"
_METRIC_FIELDS = tuple(field.name for field in fields(CaptureMetrics))
_NULLABLE_METRICS = frozenset(("first_frame_ms", "first_action_after_frame_ms",
                               "action_to_next_frame_ms"))


class CaptureMetricsStore(PreferenceStore):
    """Local opt-in history of up to 100 numeric snapshots, never task/media data."""

    @staticmethod
    def _checked(values: list) -> CaptureMetrics:
        if type(values) is not list or len(values) != len(_METRIC_FIELDS):
            raise PreferencesError("invalid_capture_metrics")
        for name, value in zip(_METRIC_FIELDS, values):
            if value is None and name in _NULLABLE_METRICS:
                continue
            maximum = 5 if name == "fps_budget" else 1_000_000_000
            minimum = 1 if name == "fps_budget" else 0
            if type(value) is not int or not minimum <= value <= maximum:
                raise PreferencesError("invalid_capture_metrics")
        return CaptureMetrics(*values)

    def _metrics_at(self, directory_fd: int) -> list[CaptureMetrics]:
        try:
            raw = self._read_at(directory_fd, _METRICS_FILE)
        except FileNotFoundError:
            return []
        try:
            data = json.loads(raw)
            if type(data) is not list or len(data) != 2 or type(data[0]) is not int or data[0] != 1:
                raise ValueError
            rows = data[1]
            if type(rows) is not list or len(rows) > 100:
                raise ValueError
            return [self._checked(row) for row in rows]
        except (TypeError, ValueError, UnicodeError, RecursionError):
            raise PreferencesError("invalid_capture_metrics") from None

    def read_metrics(self) -> tuple[CaptureMetrics, ...]:
        try:
            with self._open_directory(create=False) as directory_fd:
                return tuple(self._metrics_at(directory_fd))
        except FileNotFoundError:
            return ()
        except OSError:
            raise PreferencesError("capture_metrics_read_failed") from None

    def record_metrics(self, sample: CaptureMetrics) -> None:
        if type(sample) is not CaptureMetrics:
            raise PreferencesError("invalid_capture_metrics")
        self._checked([getattr(sample, name) for name in _METRIC_FIELDS])
        try:
            from fcntl import LOCK_EX, flock
            with self._open_directory(create=True) as directory_fd:
                flock(directory_fd, LOCK_EX)
                rows = (self._metrics_at(directory_fd) + [sample])[-100:]
                payload = [[getattr(row, name) for name in _METRIC_FIELDS] for row in rows]
                content = json.dumps([1, payload], separators=(",", ":")).encode("ascii")
                self._replace_at(directory_fd, _METRICS_FILE, content)
        except (OSError, ImportError):
            raise PreferencesError("capture_metrics_write_failed") from None


@dataclass(frozen=True)
class SessionHint:
    message: str
    next_step: str


_SESSION_HINTS = MappingProxyType({
    "session_busy": SessionHint("Another task is running.", "Wait for it to finish or stop it."),
    "provider_share_not_approved": SessionHint(
        "Waiting for provider sharing approval.", "Review what the selected provider will receive.",
    ),
    "fixture_input_not_approved": SessionHint(
        "Waiting for fixture input approval.", "Review input access for this session.",
    ),
    "fixture_macos_dependencies_required": SessionHint(
        "Native capture dependencies are unavailable.", "Check the macOS setup before trying again.",
    ),
    "frame_capture_blocked": SessionHint(
        "The approved frame is unavailable.", "Check the selected window and Screen Recording permission.",
    ),
    "window_or_frame_changed": SessionHint(
        "The approved window or its contents changed.", "Review the selected window before starting again.",
    ),
    "provider_rate_limited": SessionHint(
        "The provider is rate limiting requests.", "Try again later or review the provider's quota.",
    ),
})


def session_hint(code: str) -> SessionHint | None:
    """Map known status codes without showing arbitrary exception or provider text."""
    return _SESSION_HINTS.get(code)
