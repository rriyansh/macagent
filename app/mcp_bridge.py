from __future__ import annotations

import json
import os
import asyncio
from pathlib import Path
from typing import Any

from .config import ROOT, settings

MCP_CONFIG_PATH = ROOT / "mcp-config.json"
ENABLE_MCP = os.getenv("ENABLE_MCP", "false").lower() in {"1", "true", "yes"}

_mcp_servers: dict[str, Any] = {}
_mcp_tools: list[dict[str, Any]] = []
_mcp_initialized = False


def _load_config() -> dict[str, Any]:
    """Load MCP server configuration from mcp-config.json."""
    if not MCP_CONFIG_PATH.is_file():
        return {}
    try:
        return json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


async def _start_server(name: str, cfg: dict[str, Any]) -> tuple[asyncio.subprocess.Process, asyncio.streams.StreamReader, asyncio.streams.StreamWriter]:
    """Start an MCP server subprocess and return process + stdio streams."""
    cmd = cfg.get("command", "")
    args = cfg.get("args", [])
    env = dict(os.environ)
    env.update(cfg.get("env", {}))
    proc = await asyncio.create_subprocess_exec(
        cmd, *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    return proc, proc.stdout, proc.stdin


async def _mcp_request(writer: asyncio.streams.StreamWriter, reader: asyncio.streams.StreamReader, request: dict[str, Any]) -> dict[str, Any]:
    """Send a JSON-RPC request to an MCP server and read the response."""
    line = json.dumps(request) + "\n"
    writer.write(line.encode())
    await writer.drain()
    resp_line = await reader.readline()
    if not resp_line:
        return {"error": "no response from MCP server"}
    try:
        return json.loads(resp_line.decode())
    except json.JSONDecodeError:
        return {"error": f"invalid JSON response: {resp_line.decode()[:200]}"}


async def initialize() -> None:
    """Initialize MCP servers and collect their tools. Feature-flagged via ENABLE_MCP."""
    global _mcp_servers, _mcp_tools, _mcp_initialized
    if _mcp_initialized:
        return
    _mcp_initialized = True
    if not ENABLE_MCP:
        return

    config = _load_config()
    servers = config.get("servers", {})
    for name, cfg in servers.items():
        try:
            proc, reader, writer = await _start_server(name, cfg)
            # Initialize MCP session
            init_req = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "macagent", "version": "2.0"},
                },
            }
            resp = await _mcp_request(writer, reader, init_req)
            if "error" in resp:
                proc.kill()
                continue

            # List tools
            list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
            list_resp = await _mcp_request(writer, reader, list_req)
            tools = []
            if "result" in list_resp and "tools" in list_resp["result"]:
                for t in list_resp["result"]["tools"]:
                    tools.append({
                        "type": "function",
                        "function": {
                            "name": f"mcp_{name}_{t['name']}",
                            "description": t.get("description", f"MCP tool from {name} server"),
                            "parameters": t.get("inputSchema", {"type": "object", "properties": {}}),
                        },
                    })
            _mcp_servers[name] = {"proc": proc, "reader": reader, "writer": writer}
            _mcp_tools.extend(tools)
        except Exception:
            pass


async def get_tools() -> list[dict[str, Any]]:
    """Return MCP tool schemas for injection into Ollama requests."""
    if not ENABLE_MCP:
        return []
    await initialize()
    return _mcp_tools


async def call_tool(tool_name: str, arguments: dict[str, Any]) -> str:
    """Execute an MCP tool call. Tool name format: mcp_<server>_<tool>."""
    if not ENABLE_MCP:
        return "ERROR: MCP bridge is disabled (set ENABLE_MCP=true)"
    await initialize()
    # Parse server and tool name from mcp_<server>_<tool>
    parts = tool_name.split("_", 2)
    if len(parts) < 3:
        return "ERROR: invalid MCP tool name"
    server_name, tool_short_name = parts[1], parts[2]
    server_info = _mcp_servers.get(server_name)
    if not server_info:
        return f"ERROR: MCP server '{server_name}' not available"
    writer = server_info["writer"]
    reader = server_info["reader"]
    req = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": tool_short_name, "arguments": arguments},
    }
    resp = await _mcp_request(writer, reader, req)
    if "error" in resp:
        return f"ERROR: MCP tool call failed: {resp['error']}"
    result = resp.get("result", {})
    return json.dumps(result) if result else "MCP tool executed successfully"


async def shutdown() -> None:
    """Shutdown all MCP server subprocesses."""
    for name, info in _mcp_servers.items():
        try:
            info["proc"].kill()
        except Exception:
            pass
    _mcp_servers.clear()
    _mcp_tools.clear()


mcp_bridge = type("MCPBridge", (), {
    "initialize": staticmethod(initialize),
    "get_tools": staticmethod(get_tools),
    "call_tool": staticmethod(call_tool),
    "shutdown": staticmethod(shutdown),
    "enabled": staticmethod(lambda: ENABLE_MCP),
})()
