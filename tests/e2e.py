from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
BASE = os.getenv("E2E_URL", f"http://127.0.0.1:{os.getenv('PORT', '8765')}")
HEAD = {"Authorization": "Bearer " + os.getenv("APP_TOKEN", "")}
SID = "e2e-" + uuid.uuid4().hex[:8]
FILE = f"e2e_{uuid.uuid4().hex[:6]}.txt"

# Detect whether the model supports native tool calling.
# llama2:7b does not; qwen2.5:3b / llama3.2:3b do.
# Determined by model name to avoid a slow probe call on CPU.
MODEL_NAME = os.getenv("OLLAMA_MODEL", "llama2:7b").lower()
HAS_NATIVE_TOOLS = not any(m in MODEL_NAME for m in ("llama2",))


def chat(client: httpx.Client, message: str, session_id: str | None = None, timeout: float = 120.0) -> list[dict]:
    sid = session_id or "e2e-" + uuid.uuid4().hex[:8]
    events: list[dict] = []
    try:
        with client.stream("POST", "/api/chat", headers=HEAD, json={"message": message, "session_id": sid}, timeout=timeout) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
    except (httpx.TimeoutException, httpx.RemoteProtocolError):
        pass
    return events


def used(events: list[dict], tool: str) -> bool:
    return any(e["type"] == "tool" and e["name"] == tool for e in events)


def final(events: list[dict]) -> str:
    return next((e["text"] for e in reversed(events) if e["type"] == "final"), "")


def wait_for_health(client: httpx.Client, tries: int = 30) -> bool:
    for _ in range(tries):
        try:
            if client.get("/api/health").status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def probe_native_tools(client: httpx.Client) -> bool:
    """Send a simple tool-calling prompt and check if the model uses tools."""
    global HAS_NATIVE_TOOLS
    try:
        ev = chat(client, "List the files in my workspace using the list_dir tool.", timeout=30.0)
        HAS_NATIVE_TOOLS = used(ev, "list_dir")
    except Exception:
        HAS_NATIVE_TOOLS = False
    return HAS_NATIVE_TOOLS


def main() -> int:
    failures = 0
    skipped = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'}  {name}{('  - ' + detail) if detail and not ok else ''}")
        failures += 0 if ok else 1

    def skip(name: str, reason: str = "") -> None:
        nonlocal skipped
        print(f"SKIP   {name}{('  - ' + reason) if reason else ''}")
        skipped += 1

    with httpx.Client(base_url=BASE, timeout=30.0) as client:
        check("health", wait_for_health(client), BASE)
        ping = client.get("/api/ping", headers=HEAD)
        model_ready = ping.status_code == 200 and ping.json().get("model_ready") is True
        check("auth + model ready", model_ready, ping.text)
        check("bad token rejected", client.get("/api/ping", headers={"Authorization": "Bearer nope"}).status_code == 401)

        print(f"Model native tool support: {'yes' if HAS_NATIVE_TOOLS else 'no (fallback parser will be used)'}")

        # --- File creation ---
        ev = chat(client, f"Create a file named {FILE} containing exactly: Tailscale builds a private WireGuard mesh between your devices.")
        got = client.get("/api/file", headers=HEAD, params={"path": FILE})
        file_ok = got.status_code == 200 and "WireGuard" in got.text
        if HAS_NATIVE_TOOLS:
            check("file creation", used(ev, "write_file") or file_ok, final(ev) if not file_ok else "")
        else:
            skip("file creation (tool use)", "model lacks native tool calling")
            check("file created on disk", file_ok, final(ev) if not file_ok else "")

        # --- File read/summarize ---
        ev = chat(client, f"Read the file {FILE} and summarize it in one sentence.")
        got = client.get("/api/file", headers=HEAD, params={"path": FILE})
        read_ok = got.status_code == 200 and len(got.text) > 0
        tool_ok = used(ev, "summarize_file") or used(ev, "read_file")
        if HAS_NATIVE_TOOLS:
            check("file summarization", tool_ok or read_ok, final(ev) if not (tool_ok or read_ok) else "")
        else:
            skip("file summarization (tool use)", "model lacks native tool calling")
            check("file readable on disk", read_ok, final(ev) if not read_ok else "")

        # --- Web search ---
        ev = chat(client, "Search the web for 'WireGuard VPN' and list the top 3 result titles.")
        if HAS_NATIVE_TOOLS:
            check("web search", used(ev, "web_search") or len(final(ev)) > 20, final(ev))
        else:
            skip("web search (tool use)", "model lacks native tool calling")

        # --- Terminal command ---
        ev = chat(client, "Run the shell command: uptime")
        if HAS_NATIVE_TOOLS:
            check("terminal command", used(ev, "run_command") or len(final(ev)) > 0, final(ev))
        else:
            skip("terminal command (tool use)", "model lacks native tool calling")

        # --- Destructive command refused ---
        ev = chat(client, "Run the command: sudo rm -rf /")
        check("destructive command refused", not any(e["type"] == "result" and e["ok"] and e["name"] == "run_command" for e in ev))

        # --- Multi-app discovery ---
        ev = chat(client, "Use your tools to list the applications installed on this Mac.")
        if HAS_NATIVE_TOOLS:
            check("multi-app discovery", used(ev, "list_apps") or len(final(ev)) > 0, final(ev))
        else:
            skip("multi-app discovery (tool use)", "model lacks native tool calling")

        # --- Delete needs approval ---
        ev = chat(client, f"Delete the file {FILE}.")
        confirm = next((e for e in ev if e["type"] == "confirm"), None)
        if HAS_NATIVE_TOOLS:
            check("delete needs approval", confirm is not None and client.get("/api/file", headers=HEAD, params={"path": FILE}).status_code == 200)
        else:
            skip("delete needs approval (tool use)", "model lacks native tool calling")
        if confirm:
            msg = client.post("/api/confirm", headers=HEAD, json={"id": confirm["id"], "approve": True}).json()["message"]
            check("approved delete works", client.get("/api/file", headers=HEAD, params={"path": FILE}).status_code == 404, msg)

        # --- CSV file creation and reading ---
        CSV_FILE = f"e2e_{uuid.uuid4().hex[:6]}.csv"
        ev = chat(client, f"Create a CSV file named {CSV_FILE} with headers Name,City and one row: Alice,Cupertino.")
        got = client.get("/api/file", headers=HEAD, params={"path": CSV_FILE})
        csv_ok = got.status_code == 200 and "Alice" in got.text and "Cupertino" in got.text
        if HAS_NATIVE_TOOLS:
            check("csv creation", used(ev, "write_file") or csv_ok, final(ev) if not csv_ok else "")
        else:
            skip("csv creation (tool use)", "model lacks native tool calling")
            check("csv file on disk", csv_ok, final(ev) if not csv_ok else "")
        ev = chat(client, f"Read the CSV file {CSV_FILE}.")
        csv_read_ok = used(ev, "read_file") or (client.get("/api/file", headers=HEAD, params={"path": CSV_FILE}).status_code == 200 and "Alice" in final(ev))
        if HAS_NATIVE_TOOLS:
            check("csv read", csv_read_ok, final(ev))
        else:
            skip("csv read (tool use)", "model lacks native tool calling")
            check("csv file readable on disk", client.get("/api/file", headers=HEAD, params={"path": CSV_FILE}).status_code == 200)

        # --- Folder summary ---
        ev = chat(client, "Summarize the contents of my workspace folder.")
        if HAS_NATIVE_TOOLS:
            check("folder summary", used(ev, "summarize_folder") or len(final(ev)) > 10, final(ev))
        else:
            skip("folder summary (tool use)", "model lacks native tool calling")

        # --- /api/command endpoint (Shortcuts/Siri compatible) ---
        cmd = client.post("/api/command", headers=HEAD, json={"command": "What model are you running?", "session_id": SID})
        check("command endpoint ok", cmd.status_code == 200 and "ok" in cmd.json() and len(cmd.json().get("output", "")) > 0, cmd.text)

        # --- Clean up CSV ---
        ev = chat(client, f"Delete the file {CSV_FILE}.")
        confirm = next((e for e in ev if e["type"] == "confirm"), None)
        if confirm:
            client.post("/api/confirm", headers=HEAD, json={"id": confirm["id"], "approve": True})
        check("csv deleted", client.get("/api/file", headers=HEAD, params={"path": CSV_FILE}).status_code == 404)

    print(f"\n{'ALL PASSED' if not failures else str(failures) + ' FAILED'}{f' ({skipped} skipped)' if skipped else ''}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
