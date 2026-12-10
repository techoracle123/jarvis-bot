"""Speech playback queue and provider-transmission state.

The assistant's voice is a queue of synthesized chunks. Interruption drops the
queued assistant audio immediately (see :mod:`jarvis_bot.core.audio_output`)
and tells the sink to stop. The sink is a tiny protocol so tests can use a
null sink and real deployments can wrap an audio device.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterable, Protocol

from .audio_output import InterruptionPolicy, OutputQueue


class ProviderTransmission(Enum):
    IDLE = "idle"
    SENDING = "sending"
    RECEIVING = "receiving"
    BLOCKED = "blocked"

    @property
    def label(self) -> str:
        return {
            ProviderTransmission.IDLE: "idle",
            ProviderTransmission.SENDING: "sending to provider",
            ProviderTransmission.RECEIVING: "receiving from provider",
            ProviderTransmission.BLOCKED: "provider blocked (listen-only)",
        }[self]


class SpeechSink(Protocol):
    def write(self, pcm: bytes) -> bool: ...
    def stop(self) -> None: ...
    def is_active(self) -> bool: ...


class NullSink:
    def __init__(self):
        self.chunks: list[bytes] = []
        self.stopped = 0

    def write(self, pcm: bytes) -> bool:
        self.chunks.append(pcm)
        return True

    def stop(self) -> None:
        self.stopped += 1

    def is_active(self) -> bool:
        return bool(self.chunks) and self.stopped == 0


class Synthesizer(Protocol):
    def synthesize(self, text: str) -> Iterable[bytes]: ...


class ChunkedSynthesizer:
    """Deterministic offline synthesizer: one chunk per sentence.

    This is not real audio; it exists so the queue/interruption logic is
    testable and so the app has a visible, debuggable output path. A real TTS
    provider implements the same protocol.
    """

    name = "chunked-offline"

    def synthesize(self, text: str) -> Iterable[bytes]:
        for sentence in _split_sentences(text):
            payload = sentence.encode("utf-8")
            yield payload + b"\x00" * (len(payload) % 2)


class RepeatedSynthesizer:
    """Test synthesizer yielding a fixed number of chunks."""

    def __init__(self, chunk: bytes = b"\x01\x00", count: int = 5):
        self.chunk = chunk
        self.count = count

    def synthesize(self, text: str) -> Iterable[bytes]:
        for _ in range(self.count):
            yield self.chunk


def _split_sentences(text: str) -> list[str]:
    import re

    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p] or [text]


@dataclass
class SpeechEvent:
    kind: str  # started | chunk | done | interrupted
    text: str = ""
    chunks: int = 0
    timestamp: float = 0.0


class SpeechPlayer:
    """Queues synthesized speech and drains it to a sink.

    ``drain`` is called by the playback worker. Interruption is immediate:
    ``interrupt`` drops queued assistant chunks and stops the sink, so whatever
    is currently ringing finishes only as far as the sink's own buffer allows.
    """

    def __init__(
        self,
        synthesizer: Synthesizer | None = None,
        sink: SpeechSink | None = None,
        policy: InterruptionPolicy | None = None,
        on_event: Callable[[SpeechEvent], None] | None = None,
        clock=time.monotonic,
    ) -> None:
        self.synthesizer = synthesizer or ChunkedSynthesizer()
        self.sink = sink or NullSink()
        self.queue = OutputQueue(policy=policy or InterruptionPolicy.from_sensitivity("fast"))
        self.policy = policy or InterruptionPolicy.from_sensitivity("fast")
        self._on_event = on_event
        self._clock = clock
        self._speaking_text = ""
        self._played_chunks = 0

    def set_policy(self, policy: InterruptionPolicy) -> None:
        self.policy = policy
        self.queue.set_policy(policy)

    def set_event_callback(self, callback: Callable[[SpeechEvent], None] | None) -> None:
        self._on_event = callback

    def speak(self, text: str) -> int:
        chunks = list(self.synthesizer.synthesize(text))
        self._speaking_text = text
        for chunk in chunks:
            self.queue.enqueue(chunk, kind="tts")
        self._emit("started", text, len(chunks))
        return len(chunks)

    def drain(self, max_chunks: int | None = None) -> int:
        """Write queued chunks to the sink. Returns chunks written."""
        written = 0
        while True:
            if max_chunks is not None and written >= max_chunks:
                break
            chunk = self.queue.pop()
            if chunk is None:
                break
            if chunk.kind not in ("tts", "assistant"):
                continue
            self.sink.write(chunk.data)
            written += 1
            self._played_chunks += 1
            self._emit("chunk", self._speaking_text, written)
        if written and len(self.queue) == 0:
            self._emit("done", self._speaking_text, self._played_chunks)
            self._played_chunks = 0
        return written

    def interrupt(self) -> int:
        dropped = self.queue.interrupt()
        self.sink.stop()
        self._emit("interrupted", self._speaking_text, dropped)
        return dropped

    def is_speaking(self) -> bool:
        return any(c.kind in ("tts", "assistant") for c in self._all_chunks())

    def _all_chunks(self):
        return list(self.queue._chunks)  # noqa: SLF001 - same module family

    def _emit(self, kind: str, text: str, chunks: int) -> None:
        if self._on_event is not None:
            self._on_event(SpeechEvent(kind, text, chunks, self._clock()))


class STTEngine(Protocol):
    def stream(self, on_partial: Callable[[str], None], on_final: Callable[[str], None]) -> None: ...


class FrameSTTEngine(Protocol):
    """Consumes PCM frames and returns ``(partial, final)`` text."""

    def accept(self, pcm: bytes) -> tuple[str | None, str | None]: ...
    def reset(self) -> None: ...


class NullSTT:
    """No-op STT used when no recognition provider is installed."""

    def accept(self, pcm: bytes) -> tuple[str | None, str | None]:
        return (None, None)

    def reset(self) -> None:
        pass


class StaticFrameSTT:
    """Deterministic scripted STT for demos and tests.

    Emits a partial every few frames and a fixed final utterance after
    ``frames`` frames. It is not real recognition.
    """

    def __init__(self, final: str = "switch to trading mode", frames: int = 20, partial: str = "listening"):
        self.final = final
        self.frames = max(1, int(frames))
        self.partial = partial
        self._n = 0

    def accept(self, pcm: bytes) -> tuple[str | None, str | None]:
        self._n += 1
        if self._n >= self.frames:
            self._n = 0
            return (None, self.final)
        if self._n % 5 == 0:
            return (self.partial, None)
        return (None, None)

    def reset(self) -> None:
        self._n = 0


class VoskFrameSTT:
    """Offline Vosk recognizer, imported lazily.

    Vosk is optional. If it is not installed, :meth:`accept` raises with a
    clear message; the caller can fall back to :class:`NullSTT`.
    """

    def __init__(self, model_path: str | None = None, sample_rate: int = 16000):
        self.model_path = model_path
        self.sample_rate = sample_rate
        self._model = None
        self._recognizer = None
        self._error: str | None = None

    @property
    def error(self) -> str | None:
        return self._error

    def _ensure(self) -> None:
        if self._recognizer is not None:
            return
        try:
            from vosk import KaldiRecognizer, Model  # type: ignore
        except Exception as exc:  # noqa: BLE001
            self._error = f"vosk unavailable: {exc}"
            raise RuntimeError(self._error) from exc
        model = Model(self.model_path) if self.model_path else Model(model_name="vosk-model-small-en-us-0.15")
        self._model = model
        self._recognizer = KaldiRecognizer(model, self.sample_rate)

    def accept(self, pcm: bytes) -> tuple[str | None, str | None]:
        import json

        self._ensure()
        assert self._recognizer is not None
        if self._recognizer.AcceptWaveform(pcm):
            raw = self._recognizer.Result()
            text = (json.loads(raw).get("text") or "").strip()
            self._recognizer.Reset()
            return (None, text or None)
        raw = self._recognizer.PartialResult()
        partial = (json.loads(raw).get("partial") or "").strip()
        return (partial or None, None)

    def reset(self) -> None:
        if self._recognizer is not None:
            self._recognizer.Reset()


class TranscriptBuffer:
    """Collects partial/final transcripts for the UI."""

    def __init__(self, on_partial: Callable[[str], None] | None = None, on_final: Callable[[str], None] | None = None):
        self.on_partial = on_partial
        self.on_final = on_final
        self.partials: list[str] = []
        self.finals: list[str] = []

    def partial(self, text: str) -> None:
        self.partials.append(text)
        if self.on_partial:
            self.on_partial(text)

    def final(self, text: str) -> None:
        self.finals.append(text)
        if self.on_final:
            self.on_final(text)
