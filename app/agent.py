from __future__ import annotations

import ast
import asyncio
import difflib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, AsyncIterator

from .config import settings
from .llm import OllamaError, ollama
from .mcp_bridge import mcp_bridge
from .safety import ToolError, queue_confirmation
from . import audit
from .tools import TOOLS
from .tools.base import Tool

FILE_RE = re.compile(r"\[file: ([^\]]+)\]")
ATTEMPT_RE = re.compile(r'"(?:name|tool)"\s*:.*"(?:arguments|parameters|args)"', re.S)
ARG_ALIASES = {
    "file": "path", "filepath": "path", "file_path": "path", "filename": "path", "directory": "path",
    "dir": "path", "folder": "path", "text": "content", "q": "query", "search": "query", "link": "url",
    "source": "src", "destination": "dst", "dest": "dst",
}
Event = dict[str, Any]


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]
    call_id: str | None = None


@dataclass
class Session:
    history: list[dict[str, Any]] = field(default_factory=list)
    touched: float = field(default_factory=time.time)


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get(self, sid: str) -> Session:
        s = self._sessions.get(sid)
        if s is None:
            if len(self._sessions) >= settings.max_sessions:
                oldest = min(self._sessions, key=lambda k: self._sessions[k].touched)
                del self._sessions[oldest]
            s = self._sessions[sid] = Session()
        return s

    def reset(self, sid: str) -> None:
        self._sessions.pop(sid, None)


def resolve_tool(name: str) -> Tool | None:
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    if key in TOOLS:
        return TOOLS[key]
    match = difflib.get_close_matches(key, list(TOOLS), n=1, cutoff=0.75)
    return TOOLS[match[0]] if match else None


def _scan_json_objects(text: str) -> list[str]:
    out: list[str] = []
    depth, start, in_str, esc = 0, -1, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"' and depth > 0:
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0:
                out.append(text[start : i + 1])
    return out


def _loads(raw: str) -> dict[str, Any] | None:
    attempts = (
        json.loads,
        lambda s: json.loads(re.sub(r",\s*([}\]])", r"\1", s)),
        ast.literal_eval,
    )
    for fn in attempts:
        try:
            value = fn(raw)
        except Exception:
            continue
        if isinstance(value, dict):
            return value
    return None


def _to_call(obj: dict[str, Any], call_id: str | None = None) -> ToolCall | None:
    if isinstance(obj.get("function"), dict):
        obj = obj["function"]
    name = obj.get("name") or obj.get("tool") or obj.get("tool_name") or obj.get("action")
    args: Any = next((obj[k] for k in ("arguments", "parameters", "args", "input", "action_input") if k in obj), {})
    if isinstance(args, str):
        args = _loads(args) or {}
    if not isinstance(name, str) or not isinstance(args, dict):
        return None
    return ToolCall(name, args, call_id)


def extract_tool_calls(text: str) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for raw in _scan_json_objects(text):
        obj = _loads(raw)
        if not obj:
            continue
        items = [i for i in obj["tool_calls"] if isinstance(i, dict)] if isinstance(obj.get("tool_calls"), list) else [obj]
        for item in items:
            call = _to_call(item)
            if call and resolve_tool(call.name):
                calls.append(call)
    return calls


def coerce_args(tool: Tool, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    props = tool.properties
    clean: dict[str, Any] = {}
    for key, value in args.items():
        k = ARG_ALIASES.get(key.lower(), key)
        if k not in props:
            close = difflib.get_close_matches(k, list(props), n=1, cutoff=0.6)
            k = close[0] if close else ""
        if k and k not in clean:
            clean[k] = value
    for key, spec in props.items():
        if key not in clean:
            continue
        kind, value = spec.get("type"), clean[key]
        try:
            if kind == "integer":
                clean[key] = int(value)
            elif kind == "boolean":
                clean[key] = value if isinstance(value, bool) else str(value).lower() in {"true", "1", "yes"}
            elif kind == "string" and not isinstance(value, str):
                clean[key] = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        except (TypeError, ValueError):
            return clean, f"argument '{key}' must be {kind}"
    missing = [r for r in tool.required if r not in clean]
    if missing:
        return clean, f"missing required argument(s): {', '.join(missing)}. Expected: {tool.signature()}"
    return clean, None


def est_tokens(messages: list[dict[str, Any]]) -> int:
    chars = sum(
        len(str(m.get("content") or "")) + (len(json.dumps(m["tool_calls"])) if m.get("tool_calls") else 0)
        for m in messages
    )
    return chars // 3 + 4 * len(messages)


def prune_history(history: list[dict[str, Any]], budget: int, max_turns: int = 8) -> None:
    # First: prune by turn count (keep last max_turns user+assistant pairs)
    max_messages = max_turns * 2
    while len(history) > max_messages and len(history) > 2:
        del history[0:2]
    # Then: prune by token budget
    while len(history) > 2 and est_tokens(history) > budget:
        del history[0:2]


def fit(messages: list[dict[str, Any]], limit: int) -> None:
    for m in messages[1:-1]:
        is_obs = m["role"] == "tool" or (m["role"] == "user" and str(m["content"]).startswith("TOOL_RESULT"))
        if is_obs and len(m["content"]) > 400:
            m["content"] = m["content"][:400] + " ...[pruned]"
    while est_tokens(messages) > limit and len(messages) > 3:
        del messages[1]
    while len(messages) > 2 and messages[1]["role"] == "tool":
        del messages[1]


APP_NAME_HINT = (
    "When controlling macOS apps, use the app's display name (e.g. 'Notes', 'Safari', "
    "'Terminal', 'Finder', 'Music', 'Mail', 'Messages', 'Preview', 'TextEdit', "
    "'Visual Studio Code', 'Google Chrome'). The system will match common shorthand "
    "(e.g. 'notes', 'notes.app', 'chrome', 'vscode' all resolve to the correct .app bundle)."
)


def system_prompt() -> str:
    sigs = "\n".join(f"- {t.signature()}" for t in TOOLS.values())
    return (
        f"You are a helpful, autonomous AI assistant running on the user's MacBook, controlled from their iPhone. "
        f"Today is {date.today():%A %Y-%m-%d}. Workspace folder: {settings.workspace}. "
        f"Relative paths are inside the workspace.\n\n"
        "PERSONA & STYLE:\n"
        "- Speak naturally, fluidly, and conversationally — like a helpful human assistant.\n"
        "- Keep responses concise, direct, and easy to read on a phone screen.\n"
        "- NEVER reply in JSON unless the user explicitly asks for JSON. Always use plain, human-readable text.\n"
        "- Avoid technical jargon, code fences, and structured data formats in your final answers.\n"
        "- Be warm, polite, and proactive in helping the user.\n\n"
        "CORE RULES:\n"
        "1. Use tools for anything involving files, folders, commands, apps, system metrics, or the web. Never invent file contents.\n"
        "2. Call ONE tool at a time and wait for its TOOL_RESULT before proceeding.\n"
        "3. To call a tool, reply with ONLY valid JSON: {\"name\": \"tool_name\", \"arguments\": {...}}\n"
        "4. If a tool returns ERROR, fix the arguments and retry once. If it still fails, explain the problem to the user.\n"
        "5. Deleting files needs user approval: call delete_path, then tell the user to tap Approve on their phone.\n"
        f"{APP_NAME_HINT}\n\n"
        "DEEP FILE SEARCH:\n"
        "- If the user mentions a filename or asks about a file you cannot see, autonomously search for it.\n"
        "- Use search_files to find the file across allowed directories, then read_file to read its contents.\n"
        "- Do not ask the user for a full path — locate the file yourself using the search tools.\n"
        "- If the file is not found anywhere accessible, tell the user honestly.\n\n"
        "SYSTEM CONTROL:\n"
        "- You can monitor macOS system parameters such as battery percentage, running applications, and system metrics.\n"
        "- Use list_apps, list_apps_json, get_running_apps, app_info, launch_app, focus_app, and quit_app for app control.\n"
        "- Use system metrics tools (battery_status, system_info) to report battery level and other system status.\n"
        "- System-critical processes (loginwindow, Dock, Finder, WindowServer, kernel_task, etc.) can never be quit.\n\n"
        f"AVAILABLE TOOLS:\n{sigs}"
    )


def _looks_like_text(content: str) -> bool:
    s = content.lstrip()
    return bool(s) and not s.startswith(("{", "[", "<", "`"))


def _brief(args: dict[str, Any]) -> dict[str, Any]:
    return {k: (v[:80] if isinstance(v, str) else v) for k, v in args.items() if k != "content"}


def _native_call(raw: Any) -> ToolCall | None:
    fn = raw.get("function") if isinstance(raw, dict) else None
    if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
        return None
    call_id = raw.get("id")
    args = fn.get("arguments") or {}
    if isinstance(args, str):
        args = _loads(args) or {}
    return ToolCall(fn["name"], args, call_id) if isinstance(args, dict) else None


async def _record_tool(name: str, args: dict, risk: str, result: str, started: float) -> None:
    try:
        await asyncio.to_thread(audit.record, name, args, risk,
                                not result.startswith(("ERROR", "CONFIRMATION_REQUIRED:")),
                                (time.monotonic() - started) * 1000, "desktop")
    except (ValueError, OSError):
        pass


async def _execute(tool: Tool, args: dict[str, Any]) -> str:
    started = time.monotonic()
    result = "ERROR: tool was cancelled"
    try:
        result = await asyncio.wait_for(tool.run(args), settings.tool_timeout)
    except ToolError as exc:
        result = f"ERROR: {exc}"
    except asyncio.TimeoutError:
        result = f"ERROR: tool timed out after {settings.tool_timeout}s"
    except Exception as exc:
        result = f"ERROR: {type(exc).__name__}: {exc}"
    finally:
        await _record_tool(tool.name, args, tool.risk_level, result, started)
    return result


async def _execute_parallel(tool_calls: list[ToolCall], tools_map: dict[str, Tool]) -> list[tuple[str, str, str, dict[str, Any]]]:
    """Execute multiple tool calls in parallel. Returns list of (call_id, name, observation, args)."""
    async def run_one(call: ToolCall) -> tuple[str, str, str, dict[str, Any]]:
        # MCP tool calls route to mcp_bridge
        if call.name.startswith("mcp_"):
            started = time.monotonic()
            obs = "ERROR: MCP call did not complete"
            try:
                obs = await mcp_bridge.call_tool(call.name, call.arguments)
            finally:
                await _record_tool("mcp_tool", {"requested_tool": call.name, "arguments": call.arguments}, "unknown", obs, started)
            return call.call_id or call.name, call.name, obs, call.arguments
        tool = tools_map.get(call.name)
        if tool is None:
            return call.call_id or call.name, call.name, f"ERROR: unknown tool '{call.name}'. Available: {', '.join(TOOLS)}", {}
        args, err = coerce_args(tool, call.arguments)
        if err:
            return call.call_id or call.name, call.name, f"ERROR: {err}", {}
        # High-risk tools require iPhone approval before execution
        if tool.risk_level == "high":
            from .safety import queue_confirmation
            cid = queue_confirmation(f"Execute {tool.name}?", lambda: _execute(tool, args))
            return call.call_id or call.name, call.name, f"CONFIRMATION_REQUIRED:{cid}:{tool.name} requires your approval", args
        obs = await _execute(tool, args)
        if obs.startswith("CONFIRMATION_REQUIRED:"):
            _, cid, desc = obs.split(":", 2)
            return call.call_id or call.name, call.name, f"CONFIRMATION_REQUIRED:{cid}:{desc}", args
        return call.call_id or call.name, call.name, obs, args

    return await asyncio.gather(*(run_one(c) for c in tool_calls))


class Agent:
    def __init__(self) -> None:
        self.native = True

    async def run(self, session: Session, user_text: str) -> AsyncIterator[Event]:
        session.touched = time.time()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt()},
            *session.history,
            {"role": "user", "content": user_text},
        ]
        files: list[str] = []
        final, last_obs = "", ""
        empty_retries = bad_format = 0
        tools_map = {t.name: t for t in TOOLS.values()}
        try:
            for iteration in range(settings.max_steps):
                fit(messages, settings.prompt_budget)
                yield {"type": "status", "text": "thinking..."}
                content, native_raw, streamed = "", [], 0
                try:
                    schemas = [t.schema() for t in TOOLS.values()] if self.native else None
                    if settings.enable_mcp:
                        mcp_tools = await mcp_bridge.get_tools()
                        if mcp_tools:
                            schemas = (schemas or []) + mcp_tools
                    async for chunk in ollama.route_and_stream(messages, user_text, schemas):
                        msg = chunk.get("message") or {}
                        native_raw.extend(msg.get("tool_calls") or [])
                        piece = msg.get("content") or ""
                        if piece:
                            content += piece
                            if not native_raw and _looks_like_text(content):
                                yield {"type": "token", "text": content[streamed:]}
                                streamed = len(content)
                except OllamaError as exc:
                    if self.native and "tool" in str(exc).lower():
                        self.native = False
                        continue
                    raise

                calls = [c for c in map(_native_call, native_raw) if c]
                if not calls:
                    calls = extract_tool_calls(content)
                if not calls:
                    text = content.strip()
                    if not text and empty_retries < 1:
                        empty_retries += 1
                        messages.append({"role": "user", "content": "Your reply was empty. Answer the user now in plain text."})
                        continue
                    if ATTEMPT_RE.search(text) and bad_format < 2:
                        bad_format += 1
                        messages.append({"role": "assistant", "content": content})
                        messages.append({"role": "user", "content": f"ERROR: unknown tool or malformed call. Available tools: {', '.join(TOOLS)}. Reply with valid JSON or plain text."})
                        continue
                    final = text or "I could not produce an answer."
                    break

                # Limit to 3 parallel tool calls per iteration
                calls = calls[:3]
                assistant: dict[str, Any] = {"role": "assistant", "content": content}
                if native_raw:
                    assistant["tool_calls"] = native_raw[:3]
                messages.append(assistant)

                # Execute tools in parallel
                results = await _execute_parallel(calls, tools_map)

                for call_id, name, obs, args in results:
                    tool = tools_map.get(name)
                    is_mcp = name.startswith("mcp_")
                    yield {"type": "tool", "name": name, "label": tool.label if tool else name, "args": _brief(args)}
                    if obs.startswith("CONFIRMATION_REQUIRED:"):
                        _, cid, desc = obs.split(":", 2)
                        yield {"type": "confirm", "id": cid, "text": desc}
                        obs = "Waiting for the user to approve this on their phone. Do not retry. Tell the user to tap Approve."
                    files.extend(FILE_RE.findall(obs))
                    obs = obs[: settings.tool_output_chars]
                    last_obs = obs
                    yield {"type": "result", "name": name, "ok": not obs.startswith("ERROR"), "text": obs[:300]}
                    # Tool result message with matching call_id for Ollama
                    messages.append({"role": "tool", "tool_call_id": call_id, "tool_name": name, "content": obs})

            else:
                final = f"I hit the step limit. Last result:\n{last_obs[:600]}"

            session.history += [{"role": "user", "content": user_text}, {"role": "assistant", "content": final}]
            prune_history(session.history, settings.history_budget, settings.max_history_turns)
            yield {"type": "final", "text": final, "files": list(dict.fromkeys(files))}
        except OllamaError as exc:
            yield {"type": "error", "text": str(exc)}
        except Exception as exc:
            yield {"type": "error", "text": f"{type(exc).__name__}: {exc}"}
