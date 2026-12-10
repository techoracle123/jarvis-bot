"""Voice-activity detection primitives.

Pure Python, no Qt and no audio hardware. The gate is deliberately simple and
testable: an energy-based detector with hysteresis so a single loud frame does
not toggle speech, and a short hold so a brief dip mid-sentence does not split
an utterance.

The detector consumes 16-bit signed little-endian PCM frames and emits a small
:class:`VadResult` per frame. A separate :class:`SpeechGate` tracks the
 speech/not-speech state machine used by the interruption path.
"""

from __future__ import annotations

import array
import math
import time
from dataclasses import dataclass
from typing import Iterable, Sequence


def bytes_to_samples(pcm: bytes) -> array.array:
    """Convert 16-bit signed little-endian PCM bytes to an ``array('h')``."""
    if len(pcm) % 2:
        pcm = pcm[:-1]
    samples = array.array("h")
    samples.frombytes(pcm)
    # Respect host byte order; WAV/PCM on all supported targets is little-endian.
    if array.array("h", [1]).tobytes() != b"\x01\x00":
        samples.byteswap()
    return samples


def frame_energy(pcm: bytes) -> float:
    """Return mean-square energy of a PCM frame (0.0 for silence)."""
    samples = bytes_to_samples(pcm)
    if not samples:
        return 0.0
    total = 0.0
    for s in samples:
        total += float(s) * float(s)
    return total / len(samples)


def frame_rms(pcm: bytes) -> float:
    return math.sqrt(frame_energy(pcm))


def estimate_noise_floor(frames: Iterable[bytes]) -> float:
    """Estimate a noise floor as the 20th percentile of frame energies.

    Using a low percentile rather than the mean makes the estimate robust to
    speech mixed into the calibration window.
    """
    energies = sorted(frame_energy(f) for f in frames if f)
    if not energies:
        return 0.0
    idx = max(0, int(len(energies) * 0.20) - 1)
    return energies[idx]


@dataclass
class VadResult:
    is_speech: bool
    energy: float
    rms: float
    timestamp: float


@dataclass
class SpeechGateConfig:
    """Thresholds are expressed as multipliers of the estimated noise floor."""

    enter_multiplier: float = 6.0
    exit_multiplier: float = 3.0
    min_speech_frames: int = 2
    min_silence_frames: int = 6
    min_speech_ms: int = 120
    absolute_floor: float = 200.0  # avoids triggering on digital silence hiss
    hold_speech_ms: int = 350


class SpeechGate:
    """Hysteretic energy gate with hold time, used for interruption.

    ``feed`` returns a :class:`VadResult`. ``speech_started_at`` exposes the
    timestamp of the most recent speech onset, which the audio-output
    prioritizer uses to discard stale queued microphone audio.
    """

    def __init__(
        self, config: SpeechGateConfig | None = None, noise_floor: float | None = None
    ) -> None:
        self.config = config or SpeechGateConfig()
        self.noise_floor = noise_floor
        self._speech_run = 0
        self._silence_run = 0
        self._in_speech = False
        self._held_until = 0.0
        self.speech_started_at: float | None = None
        self.speech_ended_at: float | None = None
        self._cumulative_speech_ms = 0.0
        self._frame_ms = 30.0

    def set_noise_floor(self, floor: float) -> None:
        self.noise_floor = max(0.0, float(floor))

    def calibrate(self, frames: Sequence[bytes]) -> float:
        self.noise_floor = estimate_noise_floor(frames)
        return self.noise_floor

    def _threshold(self, multiplier: float) -> float:
        floor = self.noise_floor or 0.0
        return max(floor * multiplier, self.config.absolute_floor)

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def feed(self, pcm: bytes, timestamp: float | None = None, frame_ms: float | None = None) -> VadResult:
        if frame_ms is not None:
            self._frame_ms = float(frame_ms)
        ts = time.monotonic() if timestamp is None else float(timestamp)
        energy = frame_energy(pcm)
        rms = math.sqrt(energy)
        enter = self._threshold(self.config.enter_multiplier)
        exit_ = self._threshold(self.config.exit_multiplier)

        if not self._in_speech:
            if energy >= enter:
                self._speech_run += 1
                self._silence_run = 0
                self._cumulative_speech_ms += self._frame_ms
                if (
                    self._speech_run >= self.config.min_speech_frames
                    and self._cumulative_speech_ms >= self.config.min_speech_ms
                ):
                    self._in_speech = True
                    self.speech_started_at = ts
            else:
                self._speech_run = 0
                self._cumulative_speech_ms = 0.0
        else:
            if energy >= exit_:
                self._silence_run = 0
                self._cumulative_speech_ms += self._frame_ms
                self._held_until = ts + self.config.hold_speech_ms / 1000.0
            else:
                self._silence_run += 1
                if self._silence_run >= self.config.min_silence_frames and ts >= self._held_until:
                    self._in_speech = False
                    self._speech_run = 0
                    self._silence_run = 0
                    self._cumulative_speech_ms = 0.0
                    self.speech_ended_at = ts

        return VadResult(
            is_speech=self._in_speech,
            energy=energy,
            rms=rms,
            timestamp=ts,
        )

    def reset(self) -> None:
        self._speech_run = 0
        self._silence_run = 0
        self._in_speech = False
        self._held_until = 0.0
        self._cumulative_speech_ms = 0.0
        self.speech_started_at = None
        self.speech_ended_at = None
