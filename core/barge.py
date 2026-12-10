"""Deciding when the user's voice should cut Adesuwa off.

This is the one job interruption has: look at the microphone while Adesuwa is
speaking and say "that is the user, stop talking". Everything here is a pure
function of numbers so it can be tested without a microphone — the audio thread
in `main.py` only feeds it.

Two independent ways to be right
-------------------------------
1. **Content** (`EchoGuard.is_user_speech`). The mic block is compared against
   what we are playing and as much of our own sound as fits is subtracted. What
   survives is a second voice. This is the accurate path and the default.

2. **Energy** (the fallback here). Content subtraction needs our own output to
   be known and the room to be learnable. When it is not — headphones with a bad
   mic position, a room the guard calls unreliable, a first sentence before any
   calibration — a person talking over the assistant is still *much* louder at
   the microphone than our echo is. Requiring a wide margin, sustained for a few
   blocks, catches those cases without firing on a cough.

Why a separate module
---------------------
`core/echo.py` is about acoustics and knows nothing about counting blocks or
about what the assistant is doing. Keeping the decision here means the whole
policy — how many blocks, how loud is loud enough, which reason won — is one
short file that can be reasoned about and unit-tested.
"""

from __future__ import annotations

from dataclasses import dataclass

# Energy fallback: a mic level this high is speech by any measure, even with no
# idea what the echo looks like. Kept well above the guard's own _MIN_LEVEL
# (0.06) and above typical room tone.
ENERGY_MIN = 0.30

# ...and it must exceed the level we are playing at by this factor. A 2.5x
# margin means the microphone is hearing something substantially louder than our
# own speakers, which echo alone does not do.
ENERGY_RATIO = 2.5

# How many consecutive blocks the energy margin must hold. At the 64 ms block
# the microphone callback uses, three is about 190 ms — long enough that a single
# transient cannot cut the assistant off, short enough to feel immediate.
ENERGY_BLOCKS = 3

# Below this mic level nothing is decided at all.
LEVEL_FLOOR = 0.02


@dataclass(frozen=True)
class BargeDecision:
    """The outcome of one block, with the reason attached.

    `reason` is not decoration: it is what the diagnostics panel shows, so when
    interruption does not happen the user can see *why* rather than guess.
    """

    fire: bool
    reason: str
    blocks: int = 0
    required: int = 0
    level: float = 0.0
    echo_level: float = 0.0
    residual: float = 0.0
    calibrated: bool = False
    reliable: bool = True

    def as_dict(self) -> dict:
        return {
            "fire": self.fire,
            "reason": self.reason,
            "blocks": self.blocks,
            "required": self.required,
            "level": round(float(self.level), 4),
            "echo_level": round(float(self.echo_level), 4),
            "residual": round(float(self.residual), 4),
            "calibrated": bool(self.calibrated),
            "reliable": bool(self.reliable),
        }


def energy_breakout(level: float, echo_level: float,
                    blocks: int = 1) -> bool:
    """True when the microphone is far louder than our own output, sustained.

    Deliberately a wide margin: this path exists to rescue setups the content
    check cannot handle, and a false positive here stops the assistant for no
    reason, which is worse than waiting one more block.
    """
    if level < ENERGY_MIN or level < LEVEL_FLOOR:
        return False
    if blocks < ENERGY_BLOCKS:
        return False
    return level >= max(ENERGY_MIN, float(echo_level) * ENERGY_RATIO)


class BargeInGate:
    """Require sustained evidence before cutting playback.

    `feed()` is called once per microphone block while Adesuwa is speaking and
    returns the confirmed audio once the threshold is met, or `None`. Returning
    the frames is what lets the caller send the user's actual words to the model
    as the next turn instead of throwing them away.

    Two counters are kept, one per path, and either can fire: the content path
    needs `required_blocks` consecutive non-echo blocks; the energy path needs
    `ENERGY_BLOCKS` consecutive loud ones. A block that satisfies neither resets
    both, so a stray loud noise does not accumulate toward an interruption.
    """

    def __init__(self) -> None:
        self._frames: list[bytes] = []
        self._energy_frames: list[bytes] = []
        self._last = BargeDecision(False, "listening")

    def reset(self) -> None:
        self._frames.clear()
        self._energy_frames.clear()

    @property
    def last_decision(self) -> BargeDecision:
        return self._last

    def feed(self, is_user_speech: bool, frame: bytes, required_blocks: int,
             level: float = 0.0, echo_level: float = 0.0,
             residual: float = 0.0, calibrated: bool = False,
             reliable: bool = True) -> list[bytes] | None:
        raw = bytes(frame)
        required = max(1, int(required_blocks))

        # ── content path ────────────────────────────────────────────────────
        if is_user_speech:
            self._frames.append(raw)
            self._energy_frames.clear()
        else:
            self._frames.clear()

        if self._frames and len(self._frames) >= required:
            result = self._frames[-required:]
            self.reset()
            self._last = BargeDecision(
                True, "voice", blocks=required, required=required,
                level=level, echo_level=echo_level, residual=residual,
                calibrated=calibrated, reliable=reliable)
            return result

        # ── energy path ─────────────────────────────────────────────────────
        loud = level >= ENERGY_MIN
        if loud:
            self._energy_frames.append(raw)
        else:
            self._energy_frames.clear()

        if energy_breakout(level, echo_level, len(self._energy_frames)):
            result = self._energy_frames[-ENERGY_BLOCKS:]
            self.reset()
            self._last = BargeDecision(
                True, "energy", blocks=len(result), required=ENERGY_BLOCKS,
                level=level, echo_level=echo_level, residual=residual,
                calibrated=calibrated, reliable=reliable)
            return result

        if not is_user_speech and not loud:
            self._energy_frames.clear()

        self._last = BargeDecision(
            False, "echo" if not is_user_speech else "gathering",
            blocks=max(len(self._frames), len(self._energy_frames)),
            required=required, level=level, echo_level=echo_level,
            residual=residual, calibrated=calibrated, reliable=reliable)
        return None
