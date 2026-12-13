from __future__ import annotations

import json
import hashlib
import hmac
import os
import asyncio
import httpx
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .config import ROOT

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


# --- stdio transport (existing) ---

async def _start_stdio_server(name: str, cfg: dict[str, Any]) -> tuple[Any, asyncio.streams.StreamReader, asyncio.streams.StreamWriter]:
    """Start an MCP server subprocess via stdio."""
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


async def _stdio_request(writer: asyncio.streams.StreamWriter, reader: asyncio.streams.StreamReader, request: dict[str, Any]) -> dict[str, Any]:
    """Send a JSON-RPC request to an MCP stdio server."""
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


# --- HTTP streamable transport (macos-mcp) ---

class _HttpMcpClient:
    """HTTP streamable-http MCP client for macos-mcp integration."""

    def __init__(self, name: str, url: str):
        endpoint = urlsplit(url)
        # A numeric address avoids even a local DNS lookup. Never follow redirects
        # or honor environment proxies for this privileged transport.
        if (
            endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1"
            or endpoint.port is None or endpoint.netloc != f"127.0.0.1:{endpoint.port}"
            or endpoint.query or endpoint.fragment
        ):
            raise ValueError("HTTP MCP requires a literal 127.0.0.1 URL with a port")
        self.name = name
        self.url = url
        self._client: httpx.AsyncClient | None = None
        self._initialized = False
        self._tools: list[dict[str, Any]] = []
        self._session_id: str | None = None
        self._session_token_hash: bytes | None = None

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(10.0, read=60.0), trust_env=False,
                follow_redirects=False,
            )
        return self._client

    async def _post(self, request: dict[str, Any]) -> httpx.Response:
        # This is a dedicated upstream credential, never the app or phone bearer.
        token = os.getenv("MCP_HTTP_BEARER_TOKEN", "")
        if not token or not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token):
            raise ValueError("Set MCP_HTTP_BEARER_TOKEN for HTTP MCP")
        digest = hashlib.sha256(token.encode()).digest()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
        origin = os.getenv("MCP_HTTP_ORIGIN", "").strip()
        allowed = {entry.strip() for entry in os.getenv("ALLOWED_ORIGINS", "").split(",") if entry.strip()}
        if origin:
            parsed = urlsplit(origin)
            if (origin not in allowed or parsed.scheme not in {"http", "https"}
                or not parsed.hostname or parsed.username is not None
                or parsed.path or parsed.query or parsed.fragment):
                raise ValueError("MCP_HTTP_ORIGIN must be an exact origin in ALLOWED_ORIGINS")
            headers["Origin"] = origin
        if self._session_id is not None:
            if self._session_token_hash is None or not hmac.compare_digest(self._session_token_hash, digest):
                raise ValueError("MCP bearer changed; restart to establish a new session")
            headers["Mcp-Session-Id"] = self._session_id
        client = await self._ensure_client()
        response = await client.post(self.url, json=request, headers=headers)
        response.raise_for_status()
        if request.get("method") == "initialize":
            session = response.headers.get("Mcp-Session-Id")
            if session is not None:
                if not 0 < len(session) <= 256 or any(not 33 <= ord(c) <= 126 for c in session):
                    raise ValueError("Invalid session ID from MCP server")
                self._session_id, self._session_token_hash = session, digest
        return response

    async def initialize(self) -> None:
        """Initialize MCP session via HTTP."""
        if self._initialized:
            return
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
        try:
            resp = await self._post(init_req)
            resp.raise_for_status()
            data = resp.json()
            if "error" in data:
                raise Exception(f"MCP init error: {data['error']}")
        except Exception as exc:
            raise Exception(f"MCP HTTP init failed: {exc}")

        # List tools
        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        try:
            resp = await self._post(list_req)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            raise Exception(f"MCP HTTP tools/list failed: {exc}")

        if "result" in data and "tools" in data["result"]:
            for t in data["result"]["tools"]:
                self._tools.append({
                    "type": "function",
                    "function": {
                        "name": f"mcp_{self.name}_{t['name']}",
                        "description": t.get("description", f"MCP tool from {self.name} server"),
                        "parameters": t.get("inputSchema", {"type": "object", "properties": {}}),
                    },
                })
        self._initialized = True

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """Call an MCP tool via HTTP."""
        req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        try:
            resp = await self._post(req)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            return "ERROR: MCP HTTP call failed; check local MCP configuration"
        if "error" in data:
            return f"ERROR: MCP tool call failed: {data['error']}"
        result = data.get("result", {})
        return json.dumps(result) if result else "MCP tool executed successfully"

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None


_http_clients: dict[str, _HttpMcpClient] = {}


async def _start_http_server(name: str, cfg: dict[str, Any]) -> _HttpMcpClient:
    """Start/connect to an MCP server via HTTP streamable transport."""
    url = cfg.get("url", "")
    if not url:
        raise Exception("HTTP MCP server requires 'url' in config")
    client = _HttpMcpClient(name, url)
    try:
        await client.initialize()
    except BaseException:
        await client.close()
        raise
    return client


async def _http_request(client: _HttpMcpClient, request: dict[str, Any]) -> dict[str, Any]:
    """Send a JSON-RPC request via HTTP MCP client."""
    # This is handled within _HttpMcpClient methods directly
    raise NotImplementedError("Use client.call_tool() directly")


async def initialize() -> None:
    """Initialize MCP servers and collect their tools. Feature-flagged via ENABLE_MCP."""
    global _mcp_servers, _mcp_tools, _mcp_initialized, _http_clients
    if _mcp_initialized:
        return
    _mcp_initialized = True
    if not ENABLE_MCP:
        return

    config = _load_config()
    servers = config.get("servers", {})
    for name, cfg in servers.items():
        transport = cfg.get("transport", "stdio")
        try:
            if transport == "http":
                client = await _start_http_server(name, cfg)
                _http_clients[name] = client
                _mcp_tools.extend(client._tools)
            else:
                proc, reader, writer = await _start_stdio_server(name, cfg)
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
                resp = await _stdio_request(writer, reader, init_req)
                if "error" in resp:
                    proc.kill()
                    continue

                # List tools
                list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
                list_resp = await _stdio_request(writer, reader, list_req)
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
                _mcp_servers[name] = {"proc": proc, "reader": reader, "writer": writer, "transport": "stdio"}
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

    # HTTP transport
    if server_name in _http_clients:
        client = _http_clients[server_name]
        return await client.call_tool(tool_short_name, arguments)

    # stdio transport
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
    resp = await _stdio_request(writer, reader, req)
    if "error" in resp:
        return f"ERROR: MCP tool call failed: {resp['error']}"
    result = resp.get("result", {})
    return json.dumps(result) if result else "MCP tool executed successfully"


async def shutdown() -> None:
    """Shutdown all MCP server subprocesses and HTTP clients."""
    for name, info in _mcp_servers.items():
        try:
            info["proc"].kill()
        except Exception:
            pass
    for name, client in _http_clients.items():
        try:
            await client.close()
        except Exception:
            pass
    _mcp_servers.clear()
    _http_clients.clear()
    _mcp_tools.clear()


mcp_bridge = type("MCPBridge", (), {
    "initialize": staticmethod(initialize),
    "get_tools": staticmethod(get_tools),
    "call_tool": staticmethod(call_tool),
    "shutdown": staticmethod(shutdown),
    "enabled": staticmethod(lambda: ENABLE_MCP),
})()
