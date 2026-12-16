"""Real pinned Python brain/executor, mocked OS in a subprocess (never injects)."""
import asyncio
import ctypes
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

root, source, temp = (Path(value).resolve() for value in sys.argv[1:])
sys.path[:0] = [str(root), str(source)]
from app import audit
from app.engine import drive_worker
from openskydive.act import interrupt
import openskydive.cli
from openskydive.safety import KillSwitch

posted = []
front = NS(bundleIdentifier=lambda: "com.apple.TextEdit", processIdentifier=lambda: 42)
sys.modules["AppKit"] = NS(NSWorkspace=NS(sharedWorkspace=lambda: NS(frontmostApplication=lambda: front)))
sys.modules["ApplicationServices"] = NS(
    AXUIElementCreateApplication=lambda pid: pid,
    AXUIElementCopyAttributeValue=lambda _, key, _out: (0, {
        "AXFocusedUIElement": "fixture", "AXRole": "AXTextArea", "AXSubrole": None,
    }[key]),
)
sys.modules["Quartz"] = NS(
    kCGEventSourceStateHIDSystemState=0, kCGEventSourceUserData=0,
    CGEventSourceCreate=lambda _: object(), CGEventSourceSetLocalEventsSuppressionInterval=lambda *_: None,
    CGEventCreateKeyboardEvent=lambda _, _key, down: {"down": down},
    CGEventKeyboardSetUnicodeString=lambda e, _length, value: e.update(text=value),
    CGEventSetFlags=lambda e, flags: e.update(flags=flags),
    CGEventSetIntegerValueField=lambda *_: None,
    CGEventPostToPid=lambda pid, e: posted.append((pid, e)),
)
# No actual monitoring thread on Linux, but exercise the exact upstream Escape path.
kill = KillSwitch()
tap = interrupt.UserInputMonitor(kill)
tap.handle("key_down", interrupt.ESC_KEYCODE, False, now=1.0)
assert not kill.stopped
tap.handle("key_down", interrupt.ESC_KEYCODE, False, now=1.1)
assert kill.stopped
interrupt.UserInputMonitor.start = lambda self: self
interrupt.UserInputMonitor.stop = lambda _: None
openskydive.cli._perm_checks_macos = lambda: [
    (name, "ok", "") for name in ("Screen Recording", "Accessibility", "Input Monitoring", "Post events")
]

def secure():
    return False

original_cdll = ctypes.CDLL
ctypes.CDLL = lambda name, *a, **kw: (NS(IsSecureEventInputEnabled=secure)
    if name.endswith("/Carbon") else original_cdll(name, *a, **kw))
result = asyncio.run(drive_worker.practice(source))
assert [(row["line"], row["verdict"]) for row in result["commands"]] == [("type", "allow"), ("done", "allow")]
assert all(row["elapsed_ms"] >= 0 for row in result["commands"])
assert posted == [(42, {"down": True, "text": "Skydive practice", "flags": 0}),
                  (42, {"down": False, "text": "Skydive practice", "flags": 0})]
records = [json.loads(s) for s in (temp / ".macagent/audit.jsonl").read_text().splitlines()]
assert [row["tool"] for row in records] == ["skydive.type", "skydive.done"]
assert all(set(row) == {"tool", "ts", "risk_level", "result_ok", "duration_ms",
                        "args_hash", "source", "run_id"} for row in records)
assert "Skydive practice" not in json.dumps(records)
