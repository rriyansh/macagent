from __future__ import annotations

import ast
import asyncio
import difflib
import json
import re
import time
from uuid import uuid4
from dataclasses import dataclass, field
from datetime import date
from typing import Any, AsyncIterator

from .config import settings
from .llm import OllamaError, ollama
from .mcp_bridge import NATIVE_PREFIX, mcp_bridge
from .ollama_readiness import local_model_status
from .safety import ToolError, queue_confirmation
from . import audit
from .tools import TOOLS
from .tools.base import Tool

MAX_TOOL_STEPS = 15
MAX_TOOL_CALLS = 10
PARALLEL_TOOL_CALLS = 5
CALL_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
TOOL_UNSUPPORTED = re.compile(r"does not support tools|doesn't support tools|tool calling (?:is )?not supported", re.I)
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
        args = _loads(args)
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


def _is_observation(message: dict[str, Any]) -> bool:
    return message["role"] == "tool" or (
        message["role"] == "user" and str(message.get("content", "")).startswith("TOOL_RESULT ")
    )


def fit(messages: list[dict[str, Any]], limit: int, current_user: dict[str, Any] | None = None) -> None:
    for m in messages[1:]:
        if m is not current_user and _is_observation(m) and len(m["content"]) > 400:
            if m["role"] == "tool":
                m["content"] = m["content"][:400] + " ...[pruned]"
            else:
                try:
                    result = json.loads(m["content"].removeprefix("TOOL_RESULT "))
                except ValueError:
                    continue
                if isinstance(result, dict) and isinstance(result.get("content"), str):
                    result["content"] = result["content"][:300] + " ...[pruned]"
                    m["content"] = "TOOL_RESULT " + json.dumps(result)
    while est_tokens(messages) > limit and len(messages) > 3:
        start = 2 if messages[1] is current_user else 1
        end = start + 1
        if messages[start]["role"] == "user" and not _is_observation(messages[start]):
            # Prune prior history as a user/assistant pair; keep this turn's user message.
            if end < len(messages) and messages[end]["role"] == "assistant":
                end += 1
        # Never keep half of a tool exchange in an Ollama follow-up.
        while end < len(messages) and _is_observation(messages[end]):
            end += 1
        if end >= len(messages) or any(item is current_user for item in messages[start:end]):
            break
        del messages[start:end]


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
        "2. Group only independent tool calls; wait for results before dependent calls.\n"
        "3. Use the provided tool schema. If none is provided, use valid JSON only: "
        "{\"name\": \"tool_name\", \"arguments\": {...}}\n"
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
    supplied_id = raw.get("id")
    call_id = supplied_id if isinstance(supplied_id, str) and CALL_ID.fullmatch(supplied_id) else None
    args = fn.get("arguments", {})
    if isinstance(args, str):
        args = _loads(args)
    return ToolCall(fn["name"], args, call_id) if isinstance(args, dict) else None


def _identify_calls(calls: list[ToolCall], seen: set[str], limit: int) -> list[ToolCall]:
    selected: list[ToolCall] = []
    this_exchange: set[str] = set()
    for call in calls:
        if len(selected) >= limit:
            break
        # Repeated explicit provider IDs are retransmissions/ambiguity, not new actions.
        provided = call.call_id
        if provided is not None and provided in this_exchange:
            continue
        if provided is not None:
            this_exchange.add(provided)
        call_id = provided if provided and provided not in seen else f"call_{uuid4().hex}"
        seen.add(call_id)
        selected.append(ToolCall(call.name, call.arguments, call_id))
    return selected


def _assistant_call(call: ToolCall, index: int) -> dict[str, Any]:
    return {"id": call.call_id, "type": "function", "function": {
        "index": index, "name": call.name, "arguments": call.arguments,
    }}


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


async def _execute_parallel(
    tool_calls: list[ToolCall], tools_map: dict[str, Tool], allowed_mcp: set[str],
) -> list[tuple[str, str, str, dict[str, Any]]]:
    """Execute multiple tool calls in parallel. Returns list of (call_id, name, observation, args)."""
    async def run_one(call: ToolCall) -> tuple[str, str, str, dict[str, Any]]:
        # MCP tool calls route to mcp_bridge
        if call.name.startswith("mcp_"):
            if call.name not in allowed_mcp:
                return call.call_id or "", call.name, "ERROR: MCP tool was not advertised for this request.", {}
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

    async def isolated(call: ToolCall) -> tuple[str, str, str, dict[str, Any]]:
        try:
            return await run_one(call)
        except Exception:
            # Preserve the model's correlation ID without exposing an exception's
            # potentially private payload. Cancellation still propagates.
            return call.call_id or call.name, call.name, "ERROR: tool execution failed.", {}

    results = []
    for offset in range(0, len(tool_calls), PARALLEL_TOOL_CALLS):
        batch = tool_calls[offset:offset + PARALLEL_TOOL_CALLS]
        results.extend(await asyncio.gather(*(isolated(call) for call in batch)))
    return results


class Agent:
    def __init__(self) -> None:
        self.native = True

    async def run(self, session: Session, user_text: str) -> AsyncIterator[Event]:
        session.touched = time.time()
        current_user = {"role": "user", "content": user_text}
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt()},
            *session.history,
            current_user,
        ]
        files: list[str] = []
        final, last_obs = "", ""
        tool_counts = {"succeeded": 0, "failed": 0, "awaiting approval": 0}
        empty_retries = bad_format = 0
        tools_map = {t.name: t for t in TOOLS.values()}
        native = self.native
        seen_ids: set[str] = set()
        remaining = MAX_TOOL_CALLS
        try:
            for _ in range(min(settings.max_steps, MAX_TOOL_STEPS)):
                fit(messages, settings.prompt_budget, current_user)
                yield {"type": "status", "text": "thinking..."}
                content, native_raw, streamed = "", [], 0
                try:
                    schemas = [t.schema() for t in TOOLS.values()] if native else None
                    allowed_mcp: set[str] = set()
                    if schemas is not None and settings.enable_mcp:
                        mcp_tools = await mcp_bridge.get_tools()
                        if any(tool["function"]["name"].startswith(NATIVE_PREFIX) for tool in mcp_tools):
                            local, models = await local_model_status()
                            if not local or not all(models.values()):
                                mcp_tools = [tool for tool in mcp_tools
                                             if not tool["function"]["name"].startswith(NATIVE_PREFIX)]
                        allowed_mcp = {tool["function"]["name"] for tool in mcp_tools}
                        schemas += mcp_tools
                    async for chunk in ollama.route_and_stream(messages, user_text, schemas):
                        msg = chunk.get("message") or {}
                        batch = msg.get("tool_calls")
                        if isinstance(batch, list) and len(native_raw) < MAX_TOOL_CALLS:
                            for raw in batch[:MAX_TOOL_CALLS]:
                                call = _native_call(raw)
                                if call is not None:
                                    native_raw.append(call)
                                    if len(native_raw) == MAX_TOOL_CALLS:
                                        break
                        piece = msg.get("content") or ""
                        if piece:
                            content += piece
                            if not native_raw and _looks_like_text(content):
                                yield {"type": "token", "text": content[streamed:]}
                                streamed = len(content)
                except OllamaError as exc:
                    if schemas and not seen_ids and TOOL_UNSUPPORTED.search(str(exc)):
                        native = False
                        continue
                    raise

                candidates = native_raw or extract_tool_calls(content)
                if candidates and not remaining:
                    final = f"I hit the tool-call limit. Last result:\n{last_obs[:600]}"
                    break
                calls = _identify_calls(candidates, seen_ids, remaining)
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

                remaining -= len(calls)
                assistant: dict[str, Any] = {"role": "assistant", "content": content}
                if native:
                    if not native_raw:
                        assistant["content"] = ""
                    assistant["tool_calls"] = [_assistant_call(call, i) for i, call in enumerate(calls)]
                messages.append(assistant)

                results = await _execute_parallel(calls, tools_map, allowed_mcp)

                for call_id, name, obs, args in results:
                    tool = tools_map.get(name)
                    yield {"type": "tool", "name": name, "label": tool.label if tool else name, "args": _brief(args)}
                    outcome = ("awaiting approval" if obs.startswith("CONFIRMATION_REQUIRED:") else
                               "failed" if obs.startswith("ERROR") else "succeeded")
                    tool_counts[outcome] += 1
                    if obs.startswith("CONFIRMATION_REQUIRED:"):
                        _, cid, desc = obs.split(":", 2)
                        yield {"type": "confirm", "id": cid, "text": desc}
                        obs = "Waiting for the user to approve this on their phone. Do not retry. Tell the user to tap Approve."
                    files.extend(FILE_RE.findall(obs))
                    obs = obs[: settings.tool_output_chars]
                    last_obs = obs
                    yield {"type": "result", "name": name, "ok": not obs.startswith("ERROR"), "text": obs[:300]}
                    result_message = {"tool_call_id": call_id, "tool_name": name, "content": obs}
                    if native:
                        messages.append({"role": "tool", **result_message})
                    else:
                        messages.append({"role": "user", "content": "TOOL_RESULT " + json.dumps(result_message)})

            else:
                summary = ", ".join(f"{count} {state}" for state, count in tool_counts.items())
                final = f"Reached turn limit. Tool results: {summary}."

            session.history += [{"role": "user", "content": user_text}, {"role": "assistant", "content": final}]
            prune_history(session.history, settings.history_budget, settings.max_history_turns)
            yield {"type": "final", "text": final, "files": list(dict.fromkeys(files))}
        except OllamaError as exc:
            yield {"type": "error", "text": str(exc)}
        except Exception as exc:
            yield {"type": "error", "text": f"{type(exc).__name__}: {exc}"}
