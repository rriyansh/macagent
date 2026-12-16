"""Run the real pinned IPC listener with a local stand-in for the Swift subprocess."""
import asyncio
import json
from pathlib import Path
import sys

src, tmp = map(Path, sys.argv[1:3])
sys.path[:0] = [str(src), sys.argv[3]]
from app.engine.native_client_policy import NativePolicy
from app.engine.native_client_worker import run

receipt = tmp / "receipt.json"
client = tmp / "client"
client.write_text("#!" + sys.executable + "\n" + f"""
import asyncio, json, sys
from pathlib import Path
from websockets.asyncio.client import connect

async def main():
    url = sys.argv[sys.argv.index("--brain") + 1]
    # Wrong session path must never get a session.
    async with connect(url + "invalid") as bad:
        try:
            await bad.recv()
        except Exception as exc:
            assert getattr(exc.rcvd, "code", None) == 1008
        else:
            raise AssertionError("admitted wrong private path")
    async with connect(url) as good:
        await good.send(json.dumps({{"type": "session.create", "data": {{
            "mode": "guide", "modes": ["guide", "dry-run"], "capture": "app",
            "target_app": "ai.openskydive.fixture", "drive_consent": False,
        }}}}))
        message = json.loads(await good.recv())
        assert message["type"] == "session.created", message
        assert message["data"]["provider"] == "ollama:qwen2.5vl:3b", message
        Path({str(receipt)!r}).write_text(json.dumps(message["data"]))
asyncio.run(main())
""")
client.chmod(0o700)
# No frame or permission prompts in mock subprocess, no model request, no task
# should be reported done merely because the handshake succeeds.
assert asyncio.run(run(str(client), NativePolicy("guide", "ai.openskydive.fixture"), "dummy", 10)) == 1
assert json.loads(receipt.read_text())["decider"] == "local"
