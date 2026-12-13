"""Ephemeral metadata from successful, opted-in MacAgent phone app actions only."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import threading
import time

from starlette.responses import JSONResponse, StreamingResponse

MAX_EVENTS = 24
EVENT_TTL = 300
STREAM_LIMIT = 4
STREAM_SECONDS = 25
POLL_SECONDS = 1
HEARTBEAT_SECONDS = 10
_LABELS = {"opened": "Opened by MacAgent", "action": "MacAgent action completed"}
_slots = threading.BoundedSemaphore(STREAM_LIMIT)
_lock = threading.Lock()


@dataclass(frozen=True)
class _Notice:
    epoch: bytes
    bundle: str
    label: str
    ts: str
    added: float


_events: deque[_Notice] = deque(maxlen=MAX_EVENTS)


def allowed_apps(approved: set[str]) -> set[str]:
    opted_in = {item.strip() for item in os.getenv("NOTIFY_APPS", "").split(",")}
    return approved & opted_in


def epoch(authorization: str) -> bytes:
    # Scope transient events to the pairing token active when they happened.
    return hashlib.sha256(authorization.encode()).digest()


def _prune(now: float) -> None:
    while _events and now - _events[0].added >= EVENT_TTL:
        _events.popleft()


def record(bundle: str, kind: str, auth_epoch: bytes, approved: set[str]) -> None:
    label = _LABELS.get(kind)
    if not label or not 3 <= len(bundle) <= 140 or bundle not in allowed_apps(approved):
        return
    with _lock:
        now = time.monotonic()
        _prune(now)
        when = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        _events.append(_Notice(auth_epoch, bundle, label, when, now))


def recent(auth_epoch: bytes, approved: set[str]) -> list[dict[str, str]]:
    allowed = allowed_apps(approved)
    with _lock:
        _prune(time.monotonic())
        return [{"app": entry.bundle, "timestamp": entry.ts, "label": entry.label}
                for entry in _events if entry.bundle in allowed and hmac.compare_digest(entry.epoch, auth_epoch)]


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


class NotificationResponse(StreamingResponse):
    """Lease slots at ASGI entry, including cancellation before the first frame."""
    async def __call__(self, scope, receive, send):
        if not _slots.acquire(blocking=False):
            await JSONResponse({"detail": "Too many notification streams. Close another drawer."},
                               status_code=429, headers={"Cache-Control": "no-store"})(scope, receive, send)
            return
        try:
            await super().__call__(scope, receive, send)
        finally:
            _slots.release()


async def stream(auth_epoch: bytes, apps, authorized):
    deadline = time.monotonic() + STREAM_SECONDS
    heartbeat = time.monotonic() + HEARTBEAT_SECONDS
    if not authorized():
        return
    enabled = bool(allowed_apps(apps()))
    yield _event("state", {"enabled": enabled})
    if not enabled:
        return
    sent: set[tuple[str, str, str]] = set()
    while time.monotonic() < deadline:
        if not authorized():
            return
        approved = apps()
        if not allowed_apps(approved):
            yield _event("state", {"enabled": False})
            return
        rows = recent(auth_epoch, approved)
        current = {(row["app"], row["timestamp"], row["label"]) for row in rows}
        sent.intersection_update(current)
        for row in rows:
            if not authorized():
                return
            if row["app"] not in allowed_apps(apps()):
                continue
            key = (row["app"], row["timestamp"], row["label"])
            if key not in sent:
                sent.add(key)
                yield _event("notification", row)
        now = time.monotonic()
        if now >= heartbeat:
            yield ": keep-alive\n\n"
            heartbeat = now + HEARTBEAT_SECONDS
        await asyncio.sleep(POLL_SECONDS)
