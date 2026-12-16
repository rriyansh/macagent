"""Device-local UI preferences, never permissions or task authorization."""
from __future__ import annotations

import json
import os
import secrets
import stat
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from types import MappingProxyType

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
    def _read_at(cls, directory_fd: int) -> bytes:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(_FILENAME, flags, dir_fd=directory_fd)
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
                # Do not overwrite a suspicious existing file, even though rename is safe.
                try:
                    self._read_at(directory_fd)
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
                    os.replace(name, _FILENAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
                    os.fsync(directory_fd)
                finally:
                    try:
                        os.unlink(name, dir_fd=directory_fd)
                    except FileNotFoundError:
                        pass
        except OSError:
            raise PreferencesError("preferences_write_failed") from None

    def clear_custom_instructions(self) -> None:
        self.save(replace(self.load(), custom_instructions=""))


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
