import asyncio
import json

from app.native import tools


def test_snapshot_ref_count_and_no_values(mock_native):
    result = json.loads(asyncio.run(tools._run("ax_snapshot", {"app": "Finder"})))
    assert len(result["elements"]) == 12
    assert result["elements"][0]["ref"] == "e1"
    assert all("value" not in item and item["value_hash"] is None for item in result["elements"])
