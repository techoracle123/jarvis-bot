"""Small, explicit local voice controls independent of the language model."""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class VoiceCommand:
    action: str
    duration_seconds: int = 0


_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "forty-five": 45, "sixty": 60,
}
_DURATION = re.compile(
    r"\bfor\s+(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"fifteen|twenty|thirty|forty(?:-five)?|sixty)\s*"
    r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b"
)


def _duration(text: str, default: int) -> int:
    match = _DURATION.search(text)
    if not match:
        return default
    raw, unit = match.groups()
    amount = int(raw) if raw.isdigit() else _NUMBERS.get(raw, 1)
    scale = 3600 if unit.startswith(("hour", "hr")) else 60 if unit.startswith(("minute", "min")) else 1
    return max(1, min(8 * 3600, amount * scale))


def parse_voice_command(text: str) -> VoiceCommand | None:
    """Recognize explicit, imperative listening/speaking controls only.

    A request to stop listening defaults to a five-minute privacy pause. A voice
    pause is temporary: while paused, no mic or wake-word frames are consumed;
    listening resumes automatically when its timer ends.
    """
    value = " ".join(str(text or "").casefold().replace("’", "'").split())
    value = re.sub(r"^(?:(?:hey|okay|ok)\s+)?adesuwa[\s,:-]*", "", value)
    value = re.sub(r"^(?:please\s+|can you\s+|could you\s+|would you\s+)?", "", value)
    if not value:
        return None

    if re.match(r"^(?:unmute (?:the )?(?:mic|microphone)|resume listening|start listening again|listen again)\b", value):
        return VoiceCommand("unmute_mic")

    if re.match(
        r"^(?:resume speaking|start speaking again|you can (?:talk|speak) now|stop being quiet|what's up|what is up|"
        r"resume voice|resume replies|resume answering|you can reply now|you can speak now|talk to me|speak to me|"
        r"stop listen only|stop quiet listening|exit listen only|leave listen only|end listen only|"
        r"normal mode|back to normal)\b",
        value,
    ):
        return VoiceCommand("resume_output")

    if re.match(r"^(?:turn off teaching mode|stop teaching mode|teaching mode off|exit teaching mode|normal assistant mode)\b", value):
        return VoiceCommand("teaching_mode_off")

    if re.match(r"^(?:turn on teaching mode|start teaching mode|teaching mode on|teaching mode|be my teaching assistant|switch to teacher mode)\b", value):
        return VoiceCommand("teaching_mode_on")

    if re.match(
        r"^(?:stay in listening mode|listen only|listen-only|listen quietly|quietly listen|"
        r"listen mode(?: on)?|listen only mode|listen-only mode|go listen only|enter listen(?: only|-only)? mode|"
        r"quiet listen|quiet listening|silent listening|just listen|only listen|listen to me|"
        r"listen without (?:talking|speaking|saying anything)|listen (?:but|and) (?:don't|do not) (?:talk|speak|say anything)|"
        r"listen and stay quiet|stay quiet and listen|stay silent while i (?:talk|speak)|"
        r"keep listening but stay quiet|don't respond until i say|do not respond until i say|"
        r"don't reply to me|don't answer me|no replies|stop replying|hold your replies|"
        r"don't speak until i say|do not speak until i say|"
        r"hear me but don't (?:answer|reply)|just listen(?: quietly)?(?: to me)?)\b",
        value,
    ):
        return VoiceCommand("listen_only_on")

    if re.match(r"^(?:stop listening|pause listening|don't listen|do not listen|mute (?:the )?(?:mic|microphone)|mute for|go mute|go to sleep|sleep now|sleep for)\b", value):
        return VoiceCommand("mute_mic", _duration(value, 300))

    if re.match(r"^(?:be quiet|keep quiet|stop talking|stop speaking|stop your voice)\b", value):
        return VoiceCommand("quiet_output", _duration(value, 0))

    return None


class BargeInGate:
    """Require consecutive non-echo speech blocks before cutting playback.

    Returns the confirmed audio blocks once the threshold is met; ordinary
    interruptions, silence, and echo reset the candidate sequence.
    """

    def __init__(self) -> None:
        self._frames: list[bytes] = []

    def reset(self) -> None:
        self._frames.clear()

    def feed(self, is_user_speech: bool, frame: bytes, required_blocks: int) -> list[bytes] | None:
        if not is_user_speech:
            self.reset()
            return None
        self._frames.append(bytes(frame))
        required = max(1, int(required_blocks))
        if len(self._frames) < required:
            return None
        result = self._frames[-required:]
        self.reset()
        return result
