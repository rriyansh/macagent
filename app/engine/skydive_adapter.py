"""Phase 1 only: pinned Open Skydive through a synthetic local worker."""
from __future__ import annotations

import argparse
import base64
import binascii
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Literal

from .mock_backend import DEMO_REQUEST


PIN = "e6b7af6dabd70ba81b14d096725f147a3d99dc8f"
ROOT = Path(__file__).resolve().parents[2]
NATIVE = "unverified — requires macOS and Screen Recording, Accessibility, and Input Monitoring"
Mode = Literal["dry_run", "live", "background", "guide"]


class SkydiveError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class CommandVerdict:
    line: str
    verdict: str


@dataclass(frozen=True)
class TaskResult:
    request: str
    commands: tuple[CommandVerdict, ...]
    status: str
    elapsed_ms: int
    backend_used: Literal["mock"]
    input_events_sent: int
    gate_calls: int
    mapped_events: int


class SkydiveAdapter:
    """Explicit opt-in; device permissions never silently select a live engine."""

    def __init__(self, engine: str | None = None, *, python: Path | None = None, upstream: Path | None = None):
        self.engine = engine if engine is not None else os.getenv("SKYDIVE_ENGINE", "off")
        if self.engine not in {"off", "dry_run", "live"}:
            raise SkydiveError("skydive_invalid_engine")
        self.python = (python or Path(os.getenv("SKYDIVE_PYTHON", ROOT / ".venv-skydive/bin/python"))).expanduser().absolute()
        self.upstream = (upstream or Path(os.getenv("SKYDIVE_UPSTREAM_DIR", ROOT / ".skydive-upstream"))).expanduser().absolute()

    def _require_dry_run(self, mode: str = "dry_run") -> None:
        if self.engine == "off":
            raise SkydiveError("skydive_engine_off")
        if self.engine == "live" or mode in {"live", "background"}:
            code = "skydive_requires_macos_with_permissions" if sys.platform != "darwin" else "skydive_phase1_dry_run_only"
            raise SkydiveError(code)
        if mode != "dry_run":
            raise SkydiveError("skydive_phase1_dry_run_only")
        if os.getenv("OPENSKYDIVE_PROVIDER", "fake:") not in {"fake:", "fake:demo"}:
            raise SkydiveError("skydive_phase1_fake_provider_required")

    def health(self) -> dict:
        return {
            "engine": self.engine,
            "backend_used": "mock" if self.engine == "dry_run" else None,
            "upstream_commit": PIN,
            "native": NATIVE,
            "live_supported": False,
        }

    def _worker(self, operation: str) -> dict:
        self._require_dry_run()
        if not self.python.is_file() or not (self.upstream / "src/openskydive/__init__.py").is_file():
            raise SkydiveError("skydive_pinned_venv_required")
        git_env = {"PATH": os.defpath, "HOME": str(self.upstream), "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_NOSYSTEM": "1"}
        try:
            head = subprocess.check_output(
                ["git", "-C", str(self.upstream), "rev-parse", "HEAD"],
                env=git_env, stderr=subprocess.DEVNULL, text=True, timeout=5,
            ).strip()
            dirty = subprocess.check_output(
                ["git", "-C", str(self.upstream), "status", "--porcelain", "--untracked-files=all"],
                env=git_env, stderr=subprocess.DEVNULL, text=True, timeout=5,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SkydiveError("skydive_upstream_checkout_invalid") from exc
        if head != PIN or dirty:
            raise SkydiveError("skydive_upstream_pin_mismatch")
        try:
            result = subprocess.run(
                [str(self.python), "-I", str(Path(__file__).with_name("upstream_worker.py")),
                 operation, str(self.upstream / "src")],
                cwd=self.upstream, env={"PATH": os.defpath, "HOME": str(self.upstream)},
                capture_output=True, text=True, check=True, timeout=15,
            )
            data = json.loads(result.stdout)
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise SkydiveError("skydive_dry_run_worker_failed") from exc

    def run_task(self, request: str, mode: Mode = "dry_run") -> TaskResult:
        self._require_dry_run(mode)
        # Synthetic fixture only. Never send or log user-supplied request text in Phase 1.
        if request.strip().casefold() != DEMO_REQUEST.casefold():
            raise SkydiveError("skydive_phase1_demo_request_only")
        data = self._worker("task")
        try:
            commands = tuple(CommandVerdict(**entry) for entry in data["commands"])
            if not commands or data["input_events_sent"] != 0 or data["gate_calls"] != len(commands):
                raise ValueError()
            return TaskResult(DEMO_REQUEST, commands, data["status"], data["elapsed_ms"], "mock",
                              0, data["gate_calls"], data["mapped_events"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SkydiveError("skydive_invalid_worker_result") from exc

    def capture_frame(self) -> bytes | None:
        if self.engine == "off":
            return None
        try:
            return base64.b64decode(self._worker("frame")["jpeg"], validate=True)
        except (KeyError, TypeError, binascii.Error) as exc:
            raise SkydiveError("skydive_invalid_worker_result") from exc

    def list_commands(self) -> list[str]:
        values = self._worker("commands").get("commands")
        if not isinstance(values, list) or not all(isinstance(word, str) for word in values):
            raise SkydiveError("skydive_invalid_worker_result")
        return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--health", action="store_true")
    args = parser.parse_args()
    try:
        adapter = SkydiveAdapter()
        if args.health:
            payload = adapter.health()
        else:
            payload = asdict(adapter.run_task(DEMO_REQUEST))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if args.health or payload["status"] == "done" else 1
    except SkydiveError as exc:
        print(json.dumps({"error": exc.code}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
