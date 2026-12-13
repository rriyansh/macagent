"""Short-lived, aggregate host health samples for the paired phone view."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic
from typing import Any, Callable

import httpx

INTERVAL_SECONDS = 2
MAX_SAMPLES = 60
_COMMAND_TIMEOUT = 1.8
_MAX_OUTPUT = 256 * 1024
_SAMPLE_MAX_AGE = 1.0
_MI = 2 ** 20


def _read_native(*args: str) -> str:
    try:
        result = subprocess.run(args, capture_output=True, timeout=_COMMAND_TIMEOUT,
                                check=True, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin:/usr/sbin"})
        if len(result.stdout) <= _MAX_OUTPUT:
            return result.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def parse_cpu(text: str) -> float | None:
    # First top sample is cumulative; the second is the one-second interval.
    samples = re.findall(r"^CPU usage: .*?([\d.]+)% idle", text, re.MULTILINE)
    if len(samples) < 2:
        return None
    try:
        idle = float(samples[-1])
    except ValueError:
        return None
    return round(100 - idle, 1) if 0 <= idle <= 100 else None


def parse_memory(text: str, physical: str) -> dict[str, int] | None:
    header = re.search(r"page size of (\d{1,8}) bytes", text)
    raw = physical.strip()
    if not header or not re.fullmatch(r"\d{1,18}", raw):
        return None
    counters = dict(re.findall(r"^(Pages active|Pages wired down|Pages occupied by compressor):\s+(\d{1,17})\.",
                               text, re.MULTILINE))
    if len(counters) != 3:
        return None
    total = int(raw)
    page = int(header[1])
    active = sum(int(value) for value in counters.values()) * page
    if not (0 < page and 0 < total and 0 <= active <= total):
        return None
    return {"active_mib": active // _MI, "total_mib": total // _MI}


def parse_battery(text: str) -> dict[str, object] | None:
    source = re.search(r"Now drawing from '(AC Power|Battery Power)'", text)
    # Desktop Macs may report AC but have no internal battery.
    battery = re.search(r"^\s*-InternalBattery[^\n]*?\b(\d{1,3})%;\s*([^;\n]+)",
                        text, re.MULTILINE)
    if not battery or not 0 <= int(battery[1]) <= 100:
        return None
    label = battery[2].strip().casefold()
    state = label if label in {"charging", "discharging", "charged", "not charging",
                               "finishing charge"} else "unknown"
    return {"percent": int(battery[1]), "state": state,
            "source": {"AC Power": "ac", "Battery Power": "battery"}.get(source[1]) if source else None}


def parse_network(text: str) -> dict[str, int] | None:
    # Only link-layer rows, so IPv4/IPv6 address rows never duplicate counters.
    # Exclude loopback and virtual interfaces; publish no addresses or names.
    lines = text.splitlines()
    if not lines:
        return None
    header = lines[0].split()
    if not {"Name", "Network", "Ibytes", "Obytes"}.issubset(header):
        return None
    name_idx, net_idx, in_idx, out_idx = (header.index(k) for k in ("Name", "Network", "Ibytes", "Obytes"))
    seen: set[str] = set()
    received = sent = 0
    for line in lines[1:]:
        parts = line.split()
        if len(parts) != len(header):
            continue
        name = parts[name_idx].rstrip("*")
        if name in seen or not re.fullmatch(r"en\d{1,4}", name) or not parts[net_idx].startswith("<Link#"):
            continue
        # An empty MAC/address field can shift columns in some rows. Only take
        # numeric byte fields at the positions derived from the canonical header.
        inbound, outbound = parts[in_idx], parts[out_idx]
        if not all(re.fullmatch(r"\d{1,20}", data) for data in (inbound, outbound)):
            continue
        received += int(inbound)
        sent += int(outbound)
        seen.add(name)
    if not seen:
        return None
    # Use MiB to keep a safely representable integer in browser JS.
    return {"received_mib": received // _MI, "sent_mib": sent // _MI}


def _cpu() -> float | None:
    return parse_cpu(_read_native("/usr/bin/top", "-l", "2", "-s", "1", "-n", "0"))


def _memory() -> dict[str, int] | None:
    return parse_memory(_read_native("/usr/bin/vm_stat"), _read_native("/usr/sbin/sysctl", "-n", "hw.memsize"))


def _disk() -> dict[str, int] | None:
    try:
        data = Path("/System/Volumes/Data")
        usage = shutil.disk_usage(data if data.is_dir() else "/")
        return {"used_mib": usage.used // _MI, "total_mib": usage.total // _MI}
    except OSError:
        return None


def _battery() -> dict[str, object] | None:
    return parse_battery(_read_native("/usr/bin/pmset", "-g", "batt"))


def _network() -> dict[str, int] | None:
    return parse_network(_read_native("/usr/sbin/netstat", "-ibn"))


_PROBES: dict[str, Callable[[], object]] = {
    "cpu_percent": _cpu, "memory": _memory, "disk": _disk, "battery": _battery, "network": _network,
}


async def _ollama(origin: str, provider: str) -> dict[str, object]:
    if provider != "ollama":
        return {"state": "not_selected"}
    try:
        async with asyncio.timeout(1.5), httpx.AsyncClient(
            timeout=1.2, trust_env=False, follow_redirects=False, headers={"Accept-Encoding": "identity"},
        ) as client:
            async with client.stream("GET", f"{origin}/api/ps") as response:
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    if len(data) + len(chunk) > _MAX_OUTPUT:
                        raise ValueError("Local status exceeded its limit")
                    data.extend(chunk)
                payload = json.loads(data)
        models = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(models, list) or not all(
            isinstance(item, dict) and isinstance(item.get("name") or item.get("model"), str) for item in models
        ):
            return {"state": "unknown"}
        count = sum(
            not item.get("remote_host") and not item.get("remote_model")
            and not (item.get("name") or item["model"]).casefold().endswith(("-cloud", ":cloud"))
            for item in models
        )
        return {"state": "loaded" if count else "idle", "local_models_loaded": count}
    except (httpx.ConnectError, httpx.TimeoutException, TimeoutError):
        return {"state": "unreachable"}
    except (httpx.HTTPError, ValueError):
        return {"state": "unknown"}


async def _snapshot(origin: str, provider: str) -> dict[str, Any]:
    ollama_task = asyncio.create_task(_ollama(origin, provider))
    metrics = dict.fromkeys(_PROBES)
    if sys.platform == "darwin":
        # One shared bounded sampling job, regardless of the number of streams.
        results = await asyncio.gather(*(asyncio.to_thread(probe) for probe in _PROBES.values()))
        metrics.update(zip(_PROBES, results))
    return {"platform": "macos" if sys.platform == "darwin" else "unsupported", **metrics,
            "ollama": await ollama_task}


class HealthSampler:
    def __init__(self) -> None:
        self._task: asyncio.Task[dict[str, Any]] | None = None
        self._cache: tuple[float, tuple[str, str], dict[str, Any]] | None = None

    async def get(self, origin: str, provider: str) -> dict[str, Any]:
        key = (origin, provider)
        if self._cache and self._cache[1] == key and monotonic() - self._cache[0] < _SAMPLE_MAX_AGE:
            return self._cache[2]
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._update(*key))
        snapshot = await asyncio.shield(self._task)
        if self._cache and self._cache[1] != key:
            return await self.get(*key)
        return snapshot

    async def _update(self, origin: str, provider: str) -> dict[str, Any]:
        result = await _snapshot(origin, provider)
        self._cache = (monotonic(), (origin, provider), result)
        return result
