"""Check the launcher's Ollama readiness probe without running the agent."""
from pathlib import Path
import subprocess


def test_launchers_tag_probe_has_connect_and_overall_limits(tmp_path):
    run = Path(__file__).resolve().parents[1] / "run.sh"
    script = run.read_text(encoding="utf-8")
    start, end = "ollama_ready() {", "\n}\n"
    assert script.count(start) == 1
    body = start + script.split(start, 1)[1].split(end, 1)[0] + "\n}\n"
    fixture = tmp_path / "probe.sh"
    fixture.write_text(
        'set -euo pipefail\n'
        'OLLAMA_URL=http://localhost:11434\n'
        'curl() { printf "%s\\n" "$@" > "$PROBE_LOG"; return "$PROBE_EXIT"; }\n'
        + body + 'ollama_ready\n', encoding="utf-8",
    )
    log = tmp_path / "curl-args.txt"
    for exit_code in (0, 28):
        result = subprocess.run(["bash", str(fixture)], env={
            "PROBE_LOG": str(log), "PROBE_EXIT": str(exit_code),
        }, check=False, capture_output=True, timeout=5)
        assert result.returncode == exit_code
        assert log.read_text(encoding="utf-8").splitlines() == [
            "--connect-timeout", "1", "--max-time", "2", "-fsS", "http://localhost:11434/api/tags",
        ]
