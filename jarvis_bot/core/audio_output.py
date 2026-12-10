"""Output queue with speech-priority interruption.

The assistant can have audio queued from two sources:

* ``tts`` / ``assistant`` -- synthesized replies the assistant is speaking.
* ``mic`` / ``loopback`` -- audio captured from the microphone (for example a
  local echo/loopback tap) that is only useful while the assistant is quiet.

When the user starts speaking, any stale microphone/loopback audio that was
queued *before* the onset must not be treated as the next user turn, otherwise
the assistant hears its own backlog. :func:`prioritize_new_speech` drops those
chunks while preserving assistant audio. The same policy decides how quickly
synthesized speech is stopped.

Everything here is Qt-free and deterministic so the interruption path can be
unit-tested without hardware.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Iterable, Sequence

PROTECTED_KINDS = frozenset({"tts", "assistant", "system"})
DROP_KINDS = frozenset({"mic", "loopback", "capture"})


@dataclass
class AudioChunk:
    data: bytes
    timestamp: float
    kind: str = "tts"
    sequence: int = 0

    @property
    def protected(self) -> bool:
        return self.kind in PROTECTED_KINDS


@dataclass
class InterruptionPolicy:
    """Maps a sensitivity setting to concrete interruption behaviour.

    ``stop_latency_ms`` is how quickly assistant speech is halted once user
    speech is detected; ``stale_age_ms`` is how old a mic chunk may be before
    it is considered stale; ``resume_delay_ms`` delays resuming a reply after
    the user stops so a follow-up isn't cut off.
    """

    name: str
    stop_latency_ms: int
    stale_age_ms: int
    resume_delay_ms: int
    duck_db: float

    @classmethod
    def from_sensitivity(cls, name: str) -> "InterruptionPolicy":
        table = {
            "fast": cls("fast", 40, 60, 120, 0.0),
            "normal": cls("normal", 90, 140, 250, 3.0),
            "slow": cls("slow", 180, 300, 500, 6.0),
        }
        return table.get(name, table["fast"])


@dataclass
class PrioritizeResult:
    kept: list[AudioChunk] = field(default_factory=list)
    dropped_mic: int = 0
    dropped_stale_tts: int = 0


def prioritize_new_speech(
    chunks: Iterable[AudioChunk],
    speech_started_at: float,
    now: float | None = None,
    policy: InterruptionPolicy | None = None,
    protect_kinds: frozenset[str] = PROTECTED_KINDS,
) -> PrioritizeResult:
    """Drop mic/loopback audio queued before the user started speaking.

    Assistant audio is preserved (it may already be ringing in the user's ears
    and is stopped separately by :class:`InterruptionController`). Chunks newer
    than the onset are kept -- they are the live user turn.
    """
    policy = policy or InterruptionPolicy.from_sensitivity("fast")
    now = time.monotonic() if now is None else now
    result = PrioritizeResult()
    stale_cutoff = speech_started_at
    max_age = policy.stale_age_ms / 1000.0

    for chunk in chunks:
        is_mic = chunk.kind not in protect_kinds
        if is_mic:
            age = now - chunk.timestamp
            if chunk.timestamp < stale_cutoff or age > max_age:
                result.dropped_mic += 1
                continue
        result.kept.append(chunk)
    return result


class OutputQueue:
    """A bounded, kind-aware audio queue.

    The queue is intentionally tiny: it holds only the not-yet-played tail of
    the assistant reply plus any recent mic frames used for echo handling.
    """

    def __init__(self, max_chunks: int = 256, policy: InterruptionPolicy | None = None):
        self._chunks: list[AudioChunk] = []
        self._max = max_chunks
        self.policy = policy or InterruptionPolicy.from_sensitivity("fast")
        self._seq = 0
        self.interrupted_at: float | None = None

    def set_policy(self, policy: InterruptionPolicy) -> None:
        self.policy = policy

    def enqueue(self, data: bytes, kind: str = "tts", timestamp: float | None = None) -> AudioChunk:
        self._seq += 1
        chunk = AudioChunk(
            data=data,
            timestamp=time.monotonic() if timestamp is None else timestamp,
            kind=kind,
            sequence=self._seq,
        )
        self._chunks.append(chunk)
        if len(self._chunks) > self._max:
            # Drop oldest unprotected chunks first, then oldest overall.
            self._trim()
        return chunk

    def _trim(self) -> None:
        while len(self._chunks) > self._max:
            for i, c in enumerate(self._chunks):
                if c.kind not in PROTECTED_KINDS:
                    del self._chunks[i]
                    break
            else:
                self._chunks.pop(0)

    def peek(self) -> AudioChunk | None:
        return self._chunks[0] if self._chunks else None

    def pop(self) -> AudioChunk | None:
        return self._chunks.pop(0) if self._chunks else None

    def clear(self, kinds: Sequence[str] | None = None) -> int:
        if kinds is None:
            n = len(self._chunks)
            self._chunks.clear()
            return n
        drop = set(kinds)
        kept = [c for c in self._chunks if c.kind not in drop]
        n = len(self._chunks) - len(kept)
        self._chunks = kept
        return n

    def drop_stale(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        max_age = self.policy.stale_age_ms / 1000.0
        kept = [c for c in self._chunks if now - c.timestamp <= max_age]
        n = len(self._chunks) - len(kept)
        self._chunks = kept
        return n

    def interrupt(self, now: float | None = None) -> int:
        """Stop assistant playback: drop queued TTS/assistant audio.

        Returns the number of chunks discarded. Mic/loopback audio is left
        alone because it is not being played back to the user.
        """
        now = time.monotonic() if now is None else now
        self.interrupted_at = now
        return self.clear(("tts", "assistant"))

    def prioritize(self, speech_started_at: float, now: float | None = None) -> PrioritizeResult:
        result = prioritize_new_speech(
            self._chunks, speech_started_at, now=now, policy=self.policy
        )
        self._chunks = result.kept
        return result

    def __len__(self) -> int:
        return len(self._chunks)

    def kinds(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self._chunks:
            out[c.kind] = out.get(c.kind, 0) + 1
        return out
