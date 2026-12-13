import asyncio

import httpx
import pytest

from app.mcp_bridge import _HttpMcpClient


@pytest.mark.parametrize("url", [
    "http://localhost:8001/mcp", "http://0.0.0.0:8001/mcp",
    "http://127.0.0.1.example:8001/mcp", "http://user@127.0.0.1:8001/mcp",
])
def test_only_numeric_loopback(url):
    with pytest.raises(ValueError):
        _HttpMcpClient("local", url)


def test_session_and_origin_bound_before_dispatch(monkeypatch):
    monkeypatch.setenv("MCP_HTTP_BEARER_TOKEN", "fixture-bearer")
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://127.0.0.1:8765")
    monkeypatch.setenv("MCP_HTTP_ORIGIN", "http://127.0.0.1:8765")
    seen = []

    def handle(request):
        seen.append(request)
        assert request.url == httpx.URL("http://127.0.0.1:8001/mcp")
        assert request.headers["Authorization"] == "Bearer fixture-bearer"
        assert request.headers["Origin"] == "http://127.0.0.1:8765"
        return httpx.Response(200, headers={"Mcp-Session-Id": "fixture-id"}, json={})

    async def run():
        client = _HttpMcpClient("local", "http://127.0.0.1:8001/mcp")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client._client:
            await client._post({"method": "initialize"})
            await client._post({"method": "tools/list"})
            assert "Mcp-Session-Id" not in seen[0].headers
            assert seen[1].headers["Mcp-Session-Id"] == "fixture-id"
            with monkeypatch.context() as patch:
                patch.setenv("MCP_HTTP_ORIGIN", "https://untrusted.invalid")
                with pytest.raises(ValueError, match="exact origin"):
                    await client._post({"method": "tools/list"})
            monkeypatch.setenv("MCP_HTTP_BEARER_TOKEN", "different")
            with pytest.raises(ValueError, match="bearer changed"):
                await client._post({"method": "tools/list"})
            assert len(seen) == 2

    asyncio.run(run())
