import asyncio
import json

from app.native import tools
from app.native.backend import APPS, NativeError


def test_secure_ui_has_no_refs_and_never_produces_a_frame(mock_native):
    mock_native.secure = True
    result = json.loads(asyncio.run(tools._run("ax_snapshot", {"app": "Finder"})))
    assert result == {"elements": [], "paused": True}
    target = mock_native.windows(APPS["finder"])[0]
    try:
        mock_native.capture_window(target)
    except NativeError as exc:
        assert exc.code == "native_paused"
    else:
        raise AssertionError("secure window was captured")
    assert mock_native.captures == 0
