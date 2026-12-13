import asyncio
import json

from app.native import tools


def test_five_calls_are_audited_without_raw_ref_or_text(mock_native, tmp_path):
    for i in range(5):
        asyncio.run(tools._run("ax_type", {"app":"TextEdit", "ref":"private-ref-fixture",
                                        "text":"private-field-fixture"}, "a" * 32))
    log = (tmp_path / ".macagent" / "audit.jsonl").read_text()
    assert "private-ref-fixture" not in log and "private-field-fixture" not in log
    rows = [json.loads(line) for line in log.splitlines()]
    assert len(rows) == 5 and all(row["run_id"] == "a" * 32 for row in rows)
    assert all(len(row["args_hash"]) == len(row["ref_hash"]) == 64 for row in rows)
    assert all(row["layer"] == "ax" and row["backend"] == "mock" for row in rows)
