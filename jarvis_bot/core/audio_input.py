"""Microphone capture and the interruption path.

Live capture is optional and backend-agnostic. Importing this module never
touches hardware; backends are imported lazily inside the source classes. A
:class:`SyntheticMicSource` lets the interruption logic be tested without a
microphone.

The interruption path is:

    mic frame -> SpeechGate -> onset? -> InterruptionController.interrupt()
                                         -> OutputQueue.interrupt() (drop TTS)
                                         -> callback on Qt thread (stop player)
                                         -> new mic frames become the user turn

An :class:`OutputEchoMonitor` provides a *best-effort* guard against the
assistant hearing its own speaker output. It is a timing heuristic, not
acoustic echo cancellation; the diagnostics report says so.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol, Sequence

from .audio_output import InterruptionPolicy, OutputQueue
from .vad import SpeechGate, VadResult


@dataclass
class AudioFrame:
    pcm: bytes
    timestamp: float
    sample_rate: int = 16000
    channels: int = 1


class MicSource(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def read_frame(self, frame_ms: int) -> AudioFrame | None: ...
    def is_open(self) -> bool: ...


class SyntheticMicSource:
    """Deterministic mic source used in tests and offline demos.

    ``script`` is a list of ``(duration_s, kind, level)`` tuples where ``kind``
    is ``"silence"``, ``"tone"`` or ``"noise"`` and ``level`` is a 0..1 scale.
    """

    def __init__(self, script: Sequence[tuple[float, str, float]], sample_rate: int = 16000):
        self.script = list(script)
        self.sample_rate = sample_rate
        self._open = False
        self._cursor = 0.0
        self._frame_count = 0

    def start(self) -> None:
        self._open = True
        self._cursor = 0.0
        self._frame_count = 0

    def stop(self) -> None:
        self._open = False

    def is_open(self) -> bool:
        return self._open

    def _frame_samples(self, frame_ms: int) -> bytes:
        import array
        import random

        n = max(1, int(self.sample_rate * frame_ms / 1000))
        samples = array.array("h", [0] * n)
        elapsed = self._frame_count * frame_ms / 1000.0
        kind, level = self._current(elapsed)
        if kind == "tone":
            freq = 220.0
            for i in range(n):
                val = int(level * 0.5 * 32767 * math.sin(2 * math.pi * freq * (elapsed + i / self.sample_rate)))
                samples[i] = max(-32768, min(32767, val))
        elif kind == "noise":
            rng = random.Random(1234 + self._frame_count)
            for i in range(n):
                samples[i] = int((rng.random() * 2 - 1) * level * 0.4 * 32767)
        return samples.tobytes()

    def _current(self, elapsed: float) -> tuple[str, float]:
        acc = 0.0
        for dur, kind, level in self.script:
            if elapsed < acc + dur:
                return kind, level
            acc += dur
        return "silence", 0.0

    def read_frame(self, frame_ms: int) -> AudioFrame | None:
        if not self._open:
            return None
        total = sum(d for d, _, _ in self.script)
        if self._cursor >= total:
            return None
        pcm = self._frame_samples(frame_ms)
        frame = AudioFrame(pcm=pcm, timestamp=time.monotonic(), sample_rate=self.sample_rate)
        self._cursor += frame_ms / 1000.0
        self._frame_count += 1
        return frame


class SoundDeviceSource:
    """``sounddevice`` backend, imported lazily."""

    def __init__(self, sample_rate: int = 16000, frame_ms: int = 30, device: str | None = None):
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.device = device
        self._stream = None
        self._sd = None
        self._error: str | None = None

    @property
    def error(self) -> str | None:
        return self._error

    def start(self) -> None:
        try:
            import sounddevice as sd  # type: ignore
        except Exception as exc:  # pragma: no cover - depends on hardware
            self._error = f"sounddevice unavailable: {exc}"
            raise RuntimeError(self._error) from exc
        self._sd = sd
        block = int(self.sample_rate * self.frame_ms / 1000)

        def callback(indata, frames, time_info, status):  # pragma: no cover
            if status:
                self._error = str(status)

        self._stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=block,
            dtype="int16",
            channels=1,
            callback=callback,
            device=self.device,
        )
        self._stream.start()

    def read_frame(self, frame_ms: int) -> AudioFrame | None:
        if self._stream is None:
            return None
        import numpy as np  # type: ignore

        block = int(self.sample_rate * frame_ms / 1000)
        try:
            data, _ = self._stream.read(block)
        except Exception as exc:  # pragma: no cover
            self._error = str(exc)
            return None
        return AudioFrame(
            pcm=np.asarray(data, dtype=np.int16).tobytes(),
            timestamp=time.monotonic(),
            sample_rate=self.sample_rate,
        )

    def stop(self) -> None:
        if self._stream is not None:  # pragma: no cover
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def is_open(self) -> bool:
        return self._stream is not None


class PyAudioSource:
    """``pyaudio`` backend, imported lazily."""

    def __init__(self, sample_rate: int = 16000, frame_ms: int = 30, device: str | None = None):
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.device = device
        self._pa = None
        self._stream = None
        self._error: str | None = None

    @property
    def error(self) -> str | None:
        return self._error

    def start(self) -> None:
        try:
            import pyaudio  # type: ignore
        except Exception as exc:  # pragma: no cover
            self._error = f"pyaudio unavailable: {exc}"
            raise RuntimeError(self._error) from exc
        self._pa = pyaudio.PyAudio()
        self._stream = self._pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=self.sample_rate,
            input=True,
            frames_per_buffer=int(self.sample_rate * self.frame_ms / 1000),
            input_device_index=self._resolve_index(),
        )

    def _resolve_index(self) -> int | None:
        if self.device is None:
            return None
        try:
            return int(self.device)
        except (TypeError, ValueError):
            return None

    def read_frame(self, frame_ms: int) -> AudioFrame | None:
        if self._stream is None:
            return None
        try:
            data = self._stream.read(
                int(self.sample_rate * frame_ms / 1000), exception_on_overflow=False
            )
        except Exception as exc:  # pragma: no cover
            self._error = str(exc)
            return None
        return AudioFrame(data, time.monotonic(), self.sample_rate)

    def stop(self) -> None:
        if self._stream is not None:  # pragma: no cover
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                pass
            self._pa = None

    def is_open(self) -> bool:
        return self._stream is not None


def list_input_devices() -> list[dict]:
    """Return available input devices, or an empty list if no backend exists."""
    try:
        import sounddevice as sd  # type: ignore

        return [
            {"index": int(i), "name": str(d.get("name")), "channels": int(d.get("max_input_channels", 0))}
            for i, d in enumerate(sd.query_devices())
            if int(d.get("max_input_channels", 0)) > 0
        ]
    except Exception:
        return []


class OutputEchoMonitor:
    """Best-effort guard against the assistant hearing its own speakers.

    It records the timestamps at which assistant audio is sent to the output
    device. A capture frame that arrives within ``window_ms`` of output activity
    *and* matches a known output segment is treated as probable echo and
    ignored by the gate. This is a timing heuristic; it cannot suppress echo
    picked up after the output buffer drains, so the diagnostics report labels
    it as best-effort rather than true AEC.
    """

    def __init__(self, window_ms: float = 120.0) -> None:
        self.window_ms = window_ms
        self._output_events: list[tuple[float, float]] = []

    def note_output(self, start: float, duration_s: float) -> None:
        self._output_events.append((start, start + duration_s))
        cutoff = start - 5.0
        self._output_events = [e for e in self._output_events if e[1] >= cutoff]

    def is_probable_echo(self, capture_ts: float) -> bool:
        w = self.window_ms / 1000.0
        for start, end in self._output_events:
            if start - w <= capture_ts <= end + w:
                return True
        return False


@dataclass
class InterruptionStats:
    frames: int = 0
    speech_frames: int = 0
    interruptions: int = 0
    echo_suppressed: int = 0
    last_onset: float | None = None


class InterruptionController:
    """Ties VAD, output queue and echo guard together.

    ``on_interrupt`` is called on speech onset with the onset timestamp. The
    controller never touches Qt objects; the worker layer forwards the callback
    to the Qt thread.
    """

    def __init__(
        self,
        gate: SpeechGate | None = None,
        queue: OutputQueue | None = None,
        policy: InterruptionPolicy | None = None,
        echo: OutputEchoMonitor | None = None,
        on_interrupt: Callable[[float], None] | None = None,
        frame_ms: float = 30.0,
    ) -> None:
        self.gate = gate or SpeechGate()
        self.queue = queue or OutputQueue(policy=policy or InterruptionPolicy.from_sensitivity("fast"))
        self.policy = policy or InterruptionPolicy.from_sensitivity("fast")
        self.echo = echo or OutputEchoMonitor()
        self.on_interrupt = on_interrupt
        self.frame_ms = frame_ms
        self.stats = InterruptionStats()
        self._prev_in_speech = False

    def set_policy(self, policy: InterruptionPolicy) -> None:
        self.policy = policy
        self.queue.set_policy(policy)

    def process_frame(self, pcm: bytes, timestamp: float | None = None) -> VadResult:
        ts = time.monotonic() if timestamp is None else timestamp
        self.stats.frames += 1
        if self.echo.is_probable_echo(ts):
            self.stats.echo_suppressed += 1
            # Still feed the gate so timing state stays consistent, but do not
            # allow echo to trigger an interruption.
            result = self.gate.feed(pcm, timestamp=ts, frame_ms=self.frame_ms)
            return VadResult(False, result.energy, result.rms, ts)

        result = self.gate.feed(pcm, timestamp=ts, frame_ms=self.frame_ms)
        if result.is_speech:
            self.stats.speech_frames += 1

        onset = self.gate.speech_started_at
        if result.is_speech and not self._prev_in_speech and onset is not None:
            self.stats.interruptions += 1
            self.stats.last_onset = onset
            self.queue.interrupt(now=ts)
            self.queue.prioritize(onset, now=ts)
            if self.on_interrupt is not None:
                self.on_interrupt(onset)
        self._prev_in_speech = result.is_speech
        return result

    def reset(self) -> None:
        self.gate.reset()
        self._prev_in_speech = False
        self.stats = InterruptionStats()


@dataclass
class AudioPathReport:
    backend: str
    devices: list[dict] = field(default_factory=list)
    selected_device: str | None = None
    sample_rate: int = 16000
    frame_ms: int = 30
    echo_guard: str = "best-effort timing heuristic (not acoustic echo cancellation)"
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "backend": self.backend,
            "devices": self.devices,
            "selected_device": self.selected_device,
            "sample_rate": self.sample_rate,
            "frame_ms": self.frame_ms,
            "echo_guard": self.echo_guard,
            "notes": self.notes,
        }


def diagnose_audio_path(settings) -> AudioPathReport:
    """Probe available capture backends without opening a stream."""
    devices = list_input_devices()
    backend = "sounddevice" if devices else "unavailable"
    notes: list[str] = []
    if not devices:
        notes.append("No input devices reported; live microphone capture is unavailable on this machine.")
        notes.append("Interruption logic remains testable with SyntheticMicSource.")
    else:
        notes.append(f"{len(devices)} input device(s) reported by sounddevice.")
    return AudioPathReport(
        backend=backend,
        devices=devices,
        selected_device=settings.mic_device if settings else None,
        sample_rate=getattr(settings, "sample_rate", 16000),
        frame_ms=getattr(settings, "frame_ms", 30),
        notes=notes,
    )
