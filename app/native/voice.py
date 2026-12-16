"""Voice streaming input with partial transcripts, barge-in, and local STT."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from .backend import NativeError


def enabled() -> bool:
    return os.getenv("SKYDIVE_VOICE", "off") == "on"


@dataclass(frozen=True)
class VoiceConfig:
    model_path: str
    language: str | None = None
    provider: Literal["whisper_cpp", "mlx_whisper", "openai"] = "whisper_cpp"
    api_key: str | None = None


@dataclass(frozen=True)
class TranscriptSegment:
    text: str
    is_final: bool
    start_ms: int
    end_ms: int
    confidence: float | None = None


class VoiceEngine(Protocol):
    async def start(self, config: VoiceConfig) -> None: ...
    async def feed(self, audio_chunk: bytes) -> None: ...
    async def transcribe_stream(self) -> AsyncIterator[TranscriptSegment]: ...
    async def stop(self) -> None: ...


class WhisperCppEngine:
    def __init__(self):
        self._process: asyncio.subprocess.Process | None = None
        self._audio_queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._output_queue: asyncio.Queue[TranscriptSegment | None] = asyncio.Queue()
        self._running = False

    async def start(self, config: VoiceConfig) -> None:
        if not Path(config.model_path).is_file():
            raise NativeError("skydive_voice_model_not_found")
        if not self._which("whisper-cli"):
            raise NativeError("skydive_voice_whisper_not_installed")

        self._running = True
        cmd = [
            "whisper-cli",
            "-m", config.model_path,
            "-t", "4",
            "--language", config.language or "auto",
            "--output-json",
            "--no-timestamps",
        ]
        self._process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        asyncio.create_task(self._reader())
        asyncio.create_task(self._writer())

    def _which(self, cmd: str) -> bool:
        try:
            subprocess.run(["which", cmd], capture_output=True, check=True)
            return True
        except subprocess.CalledProcessError:
            return False

    async def _writer(self):
        assert self._process and self._process.stdin
        try:
            while self._running:
                chunk = await self._audio_queue.get()
                if chunk is None:
                    break
                self._process.stdin.write(chunk)
                await self._process.stdin.drain()
        except Exception:
            pass
        finally:
            if self._process and self._process.stdin:
                self._process.stdin.close()

    async def _reader(self):
        assert self._process and self._process.stdout
        buffer = b""
        try:
            while self._running:
                line = await self._process.stdout.readline()
                if not line:
                    break
                buffer += line
                if line.strip() == b"}":
                    try:
                        data = json.loads(buffer.decode())
                        if "text" in data and data["text"].strip():
                            await self._output_queue.put(TranscriptSegment(
                                text=data["text"].strip(),
                                is_final=True,
                                start_ms=0,
                                end_ms=0,
                            ))
                    except json.JSONDecodeError:
                        pass
                    buffer = b""
        except Exception:
            pass
        finally:
            await self._output_queue.put(None)

    async def feed(self, audio_chunk: bytes) -> None:
        if self._running:
            await self._audio_queue.put(audio_chunk)

    async def transcribe_stream(self) -> AsyncIterator[TranscriptSegment]:
        while self._running:
            segment = await self._output_queue.get()
            if segment is None:
                break
            yield segment

    async def stop(self) -> None:
        self._running = False
        await self._audio_queue.put(None)
        if self._process:
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5)
            except asyncio.TimeoutError:
                self._process.kill()
                await self._process.wait()


class MockVoiceEngine:
    def __init__(self):
        self._output_queue: asyncio.Queue[TranscriptSegment | None] = asyncio.Queue()
        self._running = False

    async def start(self, config: VoiceConfig) -> None:
        self._running = True

    async def feed(self, audio_chunk: bytes) -> None:
        pass

    async def transcribe_stream(self) -> AsyncIterator[TranscriptSegment]:
        test_segments = [
            TranscriptSegment("Hello", False, 0, 500),
            TranscriptSegment("Hello world", False, 0, 1000),
            TranscriptSegment("Hello world this is", False, 0, 1500),
            TranscriptSegment("Hello world this is a test", True, 0, 2000),
        ]
        for seg in test_segments:
            if not self._running:
                break
            await asyncio.sleep(0.1)
            yield seg

    async def stop(self) -> None:
        self._running = False


async def create_voice_engine(provider: str = "whisper_cpp") -> VoiceEngine:
    if provider == "whisper_cpp":
        return WhisperCppEngine()
    elif provider == "mock":
        return MockVoiceEngine()
    else:
        raise NativeError("skydive_voice_provider_not_supported")


async def voice_streaming_session(
    engine: VoiceEngine,
    config: VoiceConfig,
    *,
    on_partial: Callable[[str], None] | None = None,
    on_final: Callable[[str], None] | None = None,
    barge_in_callback: Callable[[], None] | None = None,
    stop_event: asyncio.Event | None = None,
) -> AsyncIterator[TranscriptSegment]:
    if not enabled():
        return
    await engine.start(config)
    try:
        async for segment in engine.transcribe_stream():
            if stop_event and stop_event.is_set():
                break
            if segment.is_final:
                if on_final:
                    on_final(segment.text)
                if barge_in_callback:
                    barge_in_callback()
            else:
                if on_partial:
                    on_partial(segment.text)
            yield segment
    finally:
        await engine.stop()


async def record_audio_chunk(duration_ms: int = 100, sample_rate: int = 16000) -> bytes:
    if not Path("/usr/bin/osascript").exists():
        return b"\x00" * (duration_ms * sample_rate // 1000 * 2)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        temp_path = f.name
    try:
        subprocess.run([
            "ffmpeg", "-y", "-f", "avfoundation", "-i", ":0",
            "-t", f"{duration_ms/1000}", "-ar", str(sample_rate),
            "-ac", "1", "-c:a", "pcm_s16le", temp_path
        ], capture_output=True, check=True, timeout=5)
        return Path(temp_path).read_bytes()
    except Exception:
        return b"\x00" * (duration_ms * sample_rate // 1000 * 2)
    finally:
        Path(temp_path).unlink(missing_ok=True)


if __name__ == "__main__":
    import sys
    async def main():
        engine = await create_voice_engine("mock")
        config = VoiceConfig(model_path="/tmp/dummy.bin")
        stop = asyncio.Event()
        async for segment in voice_streaming_session(
            engine, config,
            on_partial=lambda t: print(f"PARTIAL: {t}"),
            on_final=lambda t: print(f"FINAL: {t}"),
            stop_event=stop,
        ):
            pass
    asyncio.run(main())
