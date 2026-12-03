
from __future__ import annotations

import asyncio
import os
import re
import signal
from typing import Any

from ..config import settings
from ..safety import ToolError
from .base import Tool, prop

BLOCKED_WORDS = frozenset({
    "rm", "rmdir", "shred", "unlink", "sudo", "su", "doas", "mkfs", "dd", "diskutil", "fdisk", "newfs",
    "shutdown", "reboot", "halt", "launchctl", "kill", "killall", "pkill", "osascript", "open",
    "python", "python3", "perl", "ruby", "node", "bash", "sh", "zsh", "eval", "exec", "xargs",
    "chown", "chmod", "passwd", "security", "tmutil", "crontab",
})
BASE_FRAGMENTS = (
    "/system", "/library", "/private", "/etc/", "/usr/", "/bin", "/sbin", "/volumes",
    ".ssh", ".gnupg", ".aws", ".env", "keychain", "-delete",
)
PIPE_TO_SHELL = re.compile(r"\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b")
REDIRECT_OUT = re.compile(r">\s*(?:/|~|\$)")
WORD = re.compile(r"[A-Za-z0-9_]+")
Args = dict[str, Any]


def check_command(cmd: str) -> str | None:
    low = cmd.lower()
    if not cmd.strip():
        return "empty command"
    if len(cmd) > 1000:
        return "command too long"
    hit = BLOCKED_WORDS.intersection(WORD.findall(low))
    if hit:
        return f"blocked command: {sorted(hit)[0]} (use the dedicated file tools)"
    for frag in (*BASE_FRAGMENTS, settings.brave_profile.name.lower()):
        if frag in low:
            return f"blocked: references protected location '{frag}'"
    if PIPE_TO_SHELL.search(low):
        return "blocked: piping into a shell"
    if REDIRECT_OUT.search(cmd):
        return "blocked: redirect outside the workspace"
    return None


def _clip(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace").strip()
    limit = settings.shell_output_chars
    return text if len(text) <= limit else text[:limit] + f"\n...[truncated {len(text) - limit} chars]"


async def run_command(a: Args) -> str:
    cmd = str(a["command"]).strip()
    reason = check_command(cmd)
    if reason:
        raise ToolError(reason)
    timeout = max(1, min(int(a.get("timeout") or 30), settings.shell_timeout))
    env = {k: v for k, v in os.environ.items() if k != "APP_TOKEN"}
    proc = await asyncio.create_subprocess_exec(
        "nice", "-n", "10", "/bin/zsh", "-c", cmd,
        cwd=str(settings.workspace), env=env, start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()
        raise ToolError(f"command timed out after {timeout}s")
    parts = [f"exit code {proc.returncode}"]
    if out:
        parts.append("stdout:\n" + _clip(out))
    if err:
        parts.append("stderr:\n" + _clip(err))
    return "\n".join(parts)


TOOLS = [
    Tool("run_command", "USE when user asks to run a shell/terminal command. Requires 'command' argument. Optional 'timeout' (seconds, max 60). Runs in workspace with nice -n 10. DESTRUCTIVE COMMANDS ARE BLOCKED (rm -rf, sudo, shutdown, diskutil, launchctl, chown, chmod, passwd, pipe-to-shell, redirects outside workspace). HIGH RISK — requires iPhone approval. DO NOT use for file operations (use fs tools) or app control (use macapps tools).", {"command": prop("string", "shell command"), "timeout": prop("integer", "seconds, max 60")}, ("command",), "running command", run_command, risk_level="high", timeout_s=60),
]
