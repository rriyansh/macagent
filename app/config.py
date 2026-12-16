from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ModuleNotFoundError:  # minimal test environments install no dotenv
    def load_dotenv(*_args: object, **_kwargs: object) -> bool:
        """No-op fallback: real environment variables still apply."""
        return False

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name, default).strip().strip('"')


def _integer_env(name: str, default: str) -> int:
    try:
        return int(_env(name, default))
    except ValueError:
        raise ValueError(f"{name} must be an integer.") from None


def _finite_float_env(name: str, default: str) -> float:
    try:
        number = float(_env(name, default))
    except ValueError:
        raise ValueError(f"{name} must be a finite number.") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number.")
    return number


def _skydive_flag(name: str) -> bool:
    """Parity flags are exact opt-in: only "on" enables, as in every
    engine/native module. Accepting true/1/yes here alone meant e.g.
    SKYDIVE_VOICE=true opened /api/voice while native voice stayed off."""
    return _env(name, "off") == "on"


def _path(value: str) -> Path:
    return Path(os.path.expanduser(value.strip().strip('"'))).resolve()


@dataclass(frozen=True)
class Settings:
    token: str
    bind_host: str
    port: int
    ollama_url: str
    model: str
    num_ctx: int
    num_thread: int
    num_predict: int
    keep_alive: str
    max_steps: int
    workspace: Path
    read_roots: tuple[Path, ...]
    brave_path: Path
    brave_profile: Path
    brave_headless: bool
    tool_timeout: int = 120
    shell_timeout: int = 60
    tool_output_chars: int = 2500
    shell_output_chars: int = 2000
    max_download_mb: int = 150
    max_sessions: int = 16
    app_control: bool = True
    ollama_model: str = "qwen3:4b"
    ollama_fast_model: str = "qwen3:4b"
    ollama_reasoning_model: str = "qwen3:4b"
    ollama_fallback_model: str = "llama3.2:3b"
    ollama_temperature: float = 0.0
    ollama_keep_alive: str = "-1"
    ollama_base_url: str = "http://localhost:11434"
    max_history_turns: int = 8
    enable_mcp: bool = False
    ollama_num_batch: int = 1024
    ollama_flash_attn: bool = True
    ollama_num_keep: int = 512
    ollama_warmup: bool = True
    ollama_warm_reasoning: bool = False
    agent_max_tool_calls: int = 30
    agent_max_tokens: int = 50_000
    agent_max_wall_seconds: int = 300
    skydive_live_capture: bool = False
    skydive_preview: bool = False
    skydive_voice: bool = False
    skydive_input: bool = False
    skydive_takeover: bool = False
    skydive_overlay: bool = False
    skydive_usage_meter: bool = False

    @property
    def downloads(self) -> Path:
        return self.workspace / "downloads"

    @property
    def screenshots(self) -> Path:
        return self.workspace / "screenshots"

    @property
    def prompt_budget(self) -> int:
        return max(1024, self.num_ctx - self.num_predict - 900)

    @property
    def history_budget(self) -> int:
        return self.prompt_budget // 2


def load() -> Settings:
    workspace = _path(_env("WORKSPACE", "~/AgentWorkspace"))
    workspace.mkdir(parents=True, exist_ok=True)
    roots = tuple(
        _path(r) for r in _env("READ_ROOTS", "~/Documents,~/Desktop,~/Downloads").split(",") if r.strip()
    )
    max_steps_key = "AGENT_MAX_TURNS" if "AGENT_MAX_TURNS" in os.environ else "MAX_STEPS"
    return Settings(
        token=_env("APP_TOKEN", ""),
        bind_host=_env("BIND_HOST", "127.0.0.1"),
        port=_integer_env("PORT", "8765"),
        ollama_url=_env("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        model=_env("OLLAMA_MODEL", "qwen3:4b"),
        num_ctx=_integer_env("NUM_CTX", "4096"),
        num_thread=_integer_env("NUM_THREAD", "4"),
        num_predict=_integer_env("NUM_PREDICT", "768"),
        keep_alive=_env("KEEP_ALIVE", "30m"),
        max_steps=max(1, min(15, _integer_env(max_steps_key, "15"))),
        workspace=workspace,
        read_roots=roots,
        brave_path=_path(_env("BRAVE_PATH", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")),
        brave_profile=_path(_env("BRAVE_PROFILE", "~/.macagent-brave-profile")),
        brave_headless=_env("BRAVE_HEADLESS", "true").lower() in {"1", "true", "yes"},
        app_control=_env("APP_CONTROL", "true").lower() in {"1", "true", "yes"},
        ollama_model=_env("OLLAMA_MODEL", "qwen3:4b"),
        ollama_fast_model=_env("OLLAMA_FAST_MODEL", "qwen3:4b"),
        ollama_reasoning_model=_env("OLLAMA_REASONING_MODEL", "qwen3:4b"),
        ollama_fallback_model=_env("OLLAMA_FALLBACK_MODEL", "llama3.2:3b"),
        ollama_temperature=_finite_float_env("OLLAMA_TEMPERATURE", "0"),
        ollama_keep_alive=_env("OLLAMA_KEEP_ALIVE", "-1"),
        ollama_base_url=_env("OLLAMA_BASE_URL", "http://localhost:11434"),
        max_history_turns=_integer_env("MAX_HISTORY_TURNS", "8"),
        enable_mcp=_env("ENABLE_MCP", "false").lower() in {"1", "true", "yes"},
        ollama_num_batch=_integer_env("OLLAMA_NUM_BATCH", "1024"),
        ollama_flash_attn=_env("OLLAMA_FLASH_ATTN", "true").lower() in {"1", "true", "yes"},
        ollama_num_keep=_integer_env("OLLAMA_NUM_KEEP", "512"),
        agent_max_tool_calls=max(1, min(30, _integer_env("AGENT_MAX_TOOL_CALLS", "30"))),
        agent_max_tokens=max(1, min(50_000, _integer_env("AGENT_MAX_TOKENS", "50000"))),
        agent_max_wall_seconds=max(1, min(300, _integer_env("AGENT_MAX_WALL_SECONDS", "300"))),
        ollama_warm_reasoning=_env("OLLAMA_WARM_REASONING", "false").lower() in {"1", "true", "yes"},
        ollama_warmup=_env("OLLAMA_WARMUP", "true").lower() in {"1", "true", "yes"},
        skydive_live_capture=_skydive_flag("SKYDIVE_LIVE_CAPTURE"),
        skydive_preview=_skydive_flag("SKYDIVE_PREVIEW"),
        skydive_voice=_skydive_flag("SKYDIVE_VOICE"),
        skydive_input=_skydive_flag("SKYDIVE_INPUT"),
        skydive_takeover=_skydive_flag("SKYDIVE_TAKEOVER"),
        skydive_overlay=_skydive_flag("SKYDIVE_OVERLAY"),
        skydive_usage_meter=_skydive_flag("SKYDIVE_USAGE_METER"),
    )


settings = load()
