import asyncio
import json
import sys

from app import mcp_bridge as bridge


SERVER = """
import json, sys
for line in sys.stdin:
    req = json.loads(line)
    method = req["method"]
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05"}
    elif method == "tools/list":
        result = {"tools": [{"name": "get_value"}, {"name": "hidden_action"}]}
    elif method == "tools/call":
        result = {"label": sys.argv[1], "name": req["params"]["name"]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": result}), flush=True)
"""


def test_real_two_subprocess_routes_filter_and_survive_failure(tmp_path, monkeypatch, caplog):
    runner = tmp_path / "fixture.py"
    runner.write_text(SERVER)
    config = {"mcpServers": {
        "fixture_one": {"command": sys.executable, "args": [str(runner), "one"], "tools": ["get_value"]},
        "fixture-two": {"command": sys.executable, "args": [str(runner), "two"], "tools": ["get_value"]},
        "missing": {"command": str(tmp_path / "missing_executable")},
    }}
    monkeypatch.setattr(bridge, "_load_config", lambda: config)
    monkeypatch.setattr(bridge, "ENABLE_MCP", True)

    async def run():
        try:
            schemas = await bridge.get_tools()
            names = [entry["function"]["name"] for entry in schemas]
            assert names == ["mcp_fixture_one_get_value", "mcp_fixture-two_get_value"]
            result = await asyncio.gather(*(bridge.call_tool(name, {}) for name in [*names, names[0]]))
            assert [json.loads(row)["label"] for row in result] == ["one", "two", "one"]
            assert "not allowlisted" in await bridge.call_tool("mcp_fixture_one_hidden_action", {})
        finally:
            await bridge.shutdown()
        config["mcpServers"].pop("fixture-two")
        try:
            assert len(await bridge.get_tools()) == 1
        finally:
            await bridge.shutdown()

    asyncio.run(run())
    assert "MCP: 2 servers, 2 tools loaded" in caplog.text
    assert "MCP server missing unavailable" in caplog.text
