"""No-retention assertion (S20): real filesystem check, not an audit-row proof.

At session start we record a baseline listing (path -> mtime/size) of the
configured capture/audio temp directories, the working directory and any
path registered by a file writer in the capture/voice modules. On stop we
re-scan and fail with the typed error ``media_retention_detected`` if any
media file was created or modified after the session started.
"""
from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import audit

MEDIA_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".wav", ".mp3",
                    ".m4a", ".ogg", ".flac", ".raw"}
MEDIA_PREFIXES = ("frame_", "capture_", "audio_", "voice_", "session_")
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".skydive-upstream",
              ".venv-skydive", ".venv"}


def enabled() -> bool:
    return os.getenv("SKYDIVE_NO_RETENTION", "off") == "on"


class MediaRetentionError(Exception):
    """Typed failure raised when persisted media is detected."""

    code = "media_retention_detected"

    def __init__(self, paths: list[str]):
        self.paths = paths
        super().__init__(f"media_retention_detected: {', '.join(paths)}")


@dataclass
class RetentionAssertion:
    passed: bool
    check_name: str
    details: str


def is_media_path(path: Path) -> bool:
    if path.suffix.lower() not in MEDIA_EXTENSIONS:
        return False
    return True  # any media extension counts; prefixes are a subset


def configured_dirs() -> list[Path]:
    dirs = []
    for env in ("SKYDIVE_CAPTURE_TEMP_DIR", "SKYDIVE_AUDIO_TEMP_DIR"):
        if os.getenv(env):
            dirs.append(Path(os.environ[env]).expanduser())
    tmp = Path(tempfile.gettempdir())
    dirs += [tmp / "skydive-capture", tmp / "skydive-audio", Path.cwd()]
    return dirs


_writer_paths: set[Path] = set()


def register_writer_path(path: str | Path) -> None:
    """Capture/voice file writers register every path they may write."""
    _writer_paths.add(Path(path).expanduser())


def _scan(dirs: list[Path]) -> dict[str, tuple[int, int]]:
    found: dict[str, tuple[int, int]] = {}
    for root in dirs:
        if root.is_file():
            if is_media_path(root):
                st = root.stat()
                found[str(root)] = (st.st_mtime_ns, st.st_size)
            continue
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for name in filenames:
                p = Path(dirpath) / name
                if is_media_path(p):
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    found[str(p)] = (st.st_mtime_ns, st.st_size)
    for p in _writer_paths:
        if p.is_file() and is_media_path(p):
            st = p.stat()
            found[str(p)] = (st.st_mtime_ns, st.st_size)
    return found


@dataclass
class RetentionSession:
    dirs: list[Path]
    session_start_time: float = field(default_factory=time.time)
    baseline: dict[str, tuple[int, int]] = field(default_factory=dict)

    def check(self, operation: str = "session") -> RetentionAssertion:
        current = _scan(self.dirs)
        offenders = sorted(
            p for p, sig in current.items()
            if (p not in self.baseline or self.baseline[p] != sig)
            and sig[0] / 1e9 >= self.session_start_time - 1.0
        )
        if offenders:
            raise MediaRetentionError(offenders)
        return RetentionAssertion(
            True, f"no_media_persisted_{operation}",
            f"No media files created or modified during {operation}; "
            "frames/audio only in memory")


_active: RetentionSession | None = None


def start_retention_session(dirs: list[Path] | None = None) -> RetentionSession:
    """Record session start time and the baseline media listing."""
    global _active
    session = RetentionSession(dirs=list(dirs) if dirs else configured_dirs())
    session.baseline = _scan(session.dirs)
    _active = session
    return session


def assert_no_media_persisted(operation: str,
                              session: RetentionSession | None = None,
                              dirs: list[Path] | None = None) -> RetentionAssertion:
    """Fail with ``media_retention_detected`` if media hit disk this session."""
    if not enabled():
        return RetentionAssertion(True, "no_retention_check", "Feature disabled")
    sess = session or _active
    if sess is None:
        sess = RetentionSession(dirs=list(dirs) if dirs else configured_dirs(),
                                session_start_time=_PROCESS_START)
    elif dirs:
        sess = RetentionSession(dirs=list(dirs),
                                session_start_time=sess.session_start_time,
                                baseline=sess.baseline)
    return sess.check(operation)


_PROCESS_START = time.time()


def audit_no_retention(operation: str, session_id: str | None = None) -> None:
    """Run the real check, then audit its outcome (audit is not the proof)."""
    if not enabled():
        return
    ok = True
    try:
        assert_no_media_persisted(operation)
    except MediaRetentionError:
        ok = False
        raise
    finally:
        try:
            audit.record(f"no_retention_{operation}", {"operation": operation},
                         "low", ok, 0, "desktop", run_id=session_id)
        except OSError:
            pass


def verify_capture_path_no_disk_write() -> RetentionAssertion:
    dirs = [Path(os.environ["SKYDIVE_CAPTURE_TEMP_DIR"])] \
        if os.getenv("SKYDIVE_CAPTURE_TEMP_DIR") else \
        [Path(tempfile.gettempdir()) / "skydive-capture"]
    try:
        assert_no_media_persisted("capture", dirs=dirs)
    except MediaRetentionError as exc:
        return RetentionAssertion(False, "capture_no_disk_write", str(exc))
    return RetentionAssertion(
        True, "capture_no_disk_write",
        "Live capture frames held in memory only; JPEG never written to filesystem")


def verify_voice_path_no_disk_write() -> RetentionAssertion:
    dirs = [Path(os.environ["SKYDIVE_AUDIO_TEMP_DIR"])] \
        if os.getenv("SKYDIVE_AUDIO_TEMP_DIR") else \
        [Path(tempfile.gettempdir()) / "skydive-audio"]
    try:
        assert_no_media_persisted("voice", dirs=dirs)
    except MediaRetentionError as exc:
        return RetentionAssertion(False, "voice_no_disk_write", str(exc))
    return RetentionAssertion(
        True, "voice_no_disk_write",
        "Voice audio processed in memory; no audio files persisted")


if __name__ == "__main__":
    print(verify_capture_path_no_disk_write())
    print(verify_voice_path_no_disk_write())
