from __future__ import annotations

import json
import hashlib
import hmac
import logging
import re
import sys
from contextlib import suppress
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
_init_lock = asyncio.Lock()
_routes: dict[str, tuple[str, str]] = {}
_LOG = logging.getLogger(__name__)
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_SAFE_ENV = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL", "SYSTEMROOT"}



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
    args = [os.path.expanduser(arg) if arg.startswith("~/") else arg for arg in cfg.get("args", [])]
    env = {key: value for key, value in os.environ.items() if key in _SAFE_ENV}
    env.update(cfg.get("env", {}))
    proc = await asyncio.create_subprocess_exec(
        cmd, *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=256 * 1024,
        env=env,
    )
    return proc, proc.stdout, proc.stdin


async def _stdio_request(writer: asyncio.streams.StreamWriter, reader: asyncio.streams.StreamReader, request: dict[str, Any]) -> dict[str, Any]:
    """Send a JSON-RPC request to an MCP stdio server."""
    line = json.dumps(request) + "\n"
    writer.write(line.encode())
    await writer.drain()
    if "id" not in request:
        return {}
    while resp_line := await reader.readline():
        response = json.loads(resp_line)
        if isinstance(response, dict) and response.get("id") == request["id"]:
            return response
    raise ConnectionError("No response from MCP subprocess")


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

        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        # List tools
        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        try:
            resp = await self._post(list_req)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            raise Exception(f"MCP HTTP tools/list failed: {exc}")

        self._tools = data.get("result", {}).get("tools")
        if not isinstance(self._tools, list):
            raise ValueError("MCP tools/list returned no list")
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
        if "error" in data or data.get("result", {}).get("isError") is True:
            return "ERROR: MCP tool reported failure"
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


async def _stop_stdio(proc: Any) -> None:
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
    await proc.wait()


def _server_specs(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    legacy, modern = config.get("servers", {}), config.get("mcpServers", {})
    return ({**(legacy if isinstance(legacy, dict) else {}),
             **(modern if isinstance(modern, dict) else {})})


_NATIVE_TOOLS = {
    "mail": "mail_search", "calendar": "events", "reminders": "reminders",
    "notes": "notes", "contacts": "contacts", "messages": "messages_search",
    "safari": "safari_tabs", "music": "now_playing", "shortcuts": "shortcuts",
}
_NATIVE_FDA_APPS = {"mail", "reminders", "notes", "messages"}
NATIVE_PREFIX = "mcp_native-apps_"


def _native_apps() -> set[str]:
    if sys.platform != "darwin":
        return set()
    enabled = {item.strip().lower() for item in os.getenv("MACOS_APPS_ALLOW", "").split(",")}
    return enabled & _NATIVE_TOOLS.keys()


def _native_doctor_fda(reply: dict[str, Any]) -> bool:
    result = reply.get("result")
    if not isinstance(result, dict) or result.get("isError") is True:
        return False
    payload = result.get("structuredContent")
    if not isinstance(payload, dict):
        for item in result.get("content", []):
            if not isinstance(item, dict) or item.get("type") != "text":
                continue
            try:
                payload = json.loads(item.get("text", ""))
            except (ValueError, TypeError):
                continue
            if isinstance(payload, dict):
                break
    if not isinstance(payload, dict) or not isinstance(payload.get("surfaces"), list):
        return False
    return any(isinstance(row, dict) and row.get("surface") == "full_disk_access"
               and row.get("ok") is True for row in payload["surfaces"])


def _native_config() -> dict[str, Any]:
    # No arbitrary flags, send mode, alternate binary, or credentials. Install
    # the pinned executable separately; this integration never downloads one.
    return {"command": "macos-apps-mcp", "transport": "stdio",
            "env": {"MACOS_APPS_READ_ONLY": "1", "MACOS_APPS_ALLOW_SEND": ""}}


def _filter_tools(name: str, cfg: dict[str, Any], listed: Any) -> list[tuple[str, str, dict[str, Any]]]:
    allow = cfg.get("tools")
    if allow is not None and (not isinstance(allow, list) or not all(isinstance(t, str) for t in allow)):
        raise ValueError("MCP tools must be a list of exact names")
    if not isinstance(listed, list):
        raise ValueError("MCP tools/list returned no list")
    results = []
    for tool in listed:
        if not isinstance(tool, dict) or not isinstance(short := tool.get("name"), str) or not _NAME.fullmatch(short):
            continue
        if allow is not None and short not in allow:
            continue
        advertised = f"mcp_{name}_{short}"
        # Look up the historical names exactly, never parse model-provided strings.
        if not _NAME.fullmatch(advertised):
            continue
        parameters = tool.get("inputSchema", {"type": "object", "properties": {}})
        if not isinstance(parameters, dict):
            continue
        schema = {"type": "function", "function": {
            "name": advertised, "description": str(tool.get("description") or f"MCP tool from {name}")[:900],
            "parameters": parameters,
        }}
        results.append((advertised, short, schema))
    return results


async def _connect(name: str, cfg: dict[str, Any]):
    native_apps = _native_apps() if name == "native-apps" else set()
    if name == "native-apps" and not native_apps:
        return None
    if native_apps:
        cfg = _native_config()
    proc = client = None
    next_id = 3
    try:
        async with asyncio.timeout(10):
            transport = cfg.get("transport", "http" if "url" in cfg else "stdio")
            if transport == "http":
                client = await _start_http_server(name, cfg)
                tools = client._tools
            elif transport == "stdio":
                proc, reader, writer = await _start_stdio_server(name, cfg)
                init = await _stdio_request(writer, reader, {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                               "clientInfo": {"name": "macagent", "version": "2.0"}},
                })
                if "error" in init or "result" not in init:
                    raise ValueError("MCP initialization failed")
                await _stdio_request(writer, reader, {"jsonrpc": "2.0", "method": "notifications/initialized"})
                response = await _stdio_request(writer, reader, {
                    "jsonrpc": "2.0", "id": 2, "method": "tools/list",
                })
                tools = response.get("result", {}).get("tools")
                if native_apps:
                    if native_apps & _NATIVE_FDA_APPS:
                        doctor = await _stdio_request(writer, reader, {
                            "jsonrpc": "2.0", "id": next_id, "method": "tools/call",
                            "params": {"name": "doctor", "arguments": {"request": False}},
                        })
                        next_id += 1
                        if not _native_doctor_fda(doctor):
                            _LOG.warning("Native Apps MCP: Full Disk Access not confirmed; private-store tools withheld")
                            native_apps -= _NATIVE_FDA_APPS
                        else:
                            _LOG.warning("Native Apps MCP: Full Disk Access probe passed")
                    cfg["tools"] = sorted(_NATIVE_TOOLS[app] for app in native_apps)
            else:
                raise ValueError("Unsupported MCP transport")
            routes = _filter_tools(name, cfg, tools)
            if client is not None:
                _http_clients[name] = client
            if proc is not None:
                _mcp_servers[name] = {"proc": proc, "reader": reader, "writer": writer, "lock": asyncio.Lock(), "next_id": next_id}
            return routes
    except BaseException as exc:
        if proc is not None:
            await _stop_stdio(proc)
        if client is not None:
            await client.close()
        if not isinstance(exc, Exception):
            raise
        _LOG.warning("MCP server %s unavailable (%s); other servers remain usable", name, type(exc).__name__)
        return None


async def initialize() -> None:
    """Connect configured servers concurrently and register exact advertised routes."""
    global _mcp_initialized
    if not ENABLE_MCP:
        return
    async with _init_lock:
        if _mcp_initialized:
            return
        specs = [(name, cfg) for name, cfg in _server_specs(_load_config()).items()
                 if _NAME.fullmatch(name) and isinstance(cfg, dict)]
        results = await asyncio.gather(*(_connect(name, cfg) for name, cfg in specs))
        for (name, _), rows in zip(specs, results, strict=True):
            for advertised, short, schema in rows or []:
                if advertised in _routes:
                    _LOG.warning("Ignored colliding MCP tool name: %s", advertised)
                    continue
                _routes[advertised] = (name, short)
                _mcp_tools.append(schema)
        _mcp_initialized = True
        _LOG.warning("MCP: %d servers, %d tools loaded", sum(rows is not None for rows in results), len(_mcp_tools))


async def get_tools() -> list[dict[str, Any]]:
    if not ENABLE_MCP:
        return []
    await initialize()
    return list(_mcp_tools)


async def call_tool(tool_name: str, arguments: dict[str, Any]) -> str:
    if not ENABLE_MCP:
        return "ERROR: MCP bridge is disabled (set ENABLE_MCP=true)"
    await initialize()
    if tool_name not in _routes:
        return "ERROR: MCP tool is not allowlisted and advertised"
    server_name, tool_short_name = _routes[tool_name]
    if server_name in _http_clients:
        return await _http_clients[server_name].call_tool(tool_short_name, arguments)
    server = _mcp_servers.get(server_name)
    if not server:
        return "ERROR: MCP subprocess is unavailable"
    async with server["lock"]:
        if server["proc"].returncode is not None:
            return "ERROR: MCP subprocess is unavailable"
        request = {"jsonrpc": "2.0", "id": server["next_id"], "method": "tools/call",
                   "params": {"name": tool_short_name, "arguments": arguments}}
        server["next_id"] += 1
        try:
            async with asyncio.timeout(30):
                resp = await _stdio_request(server["writer"], server["reader"], request)
        except BaseException as exc:
            await _stop_stdio(server["proc"])
            if not isinstance(exc, Exception):
                raise
            return "ERROR: MCP subprocess failed or timed out"
    if "error" in resp or resp.get("result", {}).get("isError") is True:
        return "ERROR: MCP tool reported failure"
    result = resp.get("result", {})
    return json.dumps(result) if result else "MCP tool executed successfully"


async def shutdown() -> None:
    global _mcp_initialized
    async with _init_lock:
        await asyncio.gather(*(_stop_stdio(info["proc"]) for info in _mcp_servers.values()),
                             *(client.close() for client in _http_clients.values()), return_exceptions=True)
        _mcp_servers.clear()
        _http_clients.clear()
        _mcp_tools.clear()
        _routes.clear()
        _mcp_initialized = False


mcp_bridge = type("MCPBridge", (), {
    "initialize": staticmethod(initialize),
    "get_tools": staticmethod(get_tools),
    "call_tool": staticmethod(call_tool),
    "shutdown": staticmethod(shutdown),
    "enabled": staticmethod(lambda: ENABLE_MCP),
})()
