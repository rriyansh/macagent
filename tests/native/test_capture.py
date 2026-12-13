import asyncio
import base64
import json

from app.native import stream
from app.native.backend import APPS


def test_capture_gives_two_distinct_sse_frames(mock_native):
    target = mock_native.windows(APPS["finder"])[0]
    async def run():
        async def connected():
            return True
        output = [part async for part in stream.frames(
            mock_native, lambda: target, connected, duration=0.55, interval=0.1)]
        jpeg = [base64.b64decode(json.loads(row.split("data: ", 1)[1])["data"])
                for row in output if row.startswith("event: frame")]
        assert len(jpeg) >= 2 and len(set(jpeg)) >= 2
        assert all(frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9") for frame in jpeg)
    asyncio.run(run())
