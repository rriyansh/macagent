import asyncio
import json

from app import agent, safety


def test_click_is_approval_gated_and_audited(mock_native, tmp_path):
    call = agent.ToolCall("ax_click", {"app": "Finder", "ref": "e1"}, "call-id")
    result = asyncio.run(agent._execute_parallel([call], agent.NATIVE_TOOLS, set()))
    _, approval, _ = result[0][2].split(":", 2)
    path = tmp_path / ".macagent" / "audit.jsonl"
    assert not path.exists()
    assert json.loads(asyncio.run(safety.resolve_confirmation(approval, True)))["ok"]
    row = json.loads(path.read_text())
    assert row["backend"] == "mock" and row["app"] == "com.apple.finder"
    assert "e1" not in json.dumps({key: value for key, value in row.items() if key not in {"ref_hash","args_hash"}})
