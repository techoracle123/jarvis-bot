"""Small, explicit local voice controls independent of the language model."""
from __future__ import annotations

from dataclasses import dataclass
import re

# The interruption gate lives in core/barge.py with the rest of the barge-in
# policy. Re-exported here so existing callers and tests keep working.
from core.barge import BargeDecision, BargeInGate, energy_breakout  # noqa: F401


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

    # A bare yes/no while an announcement is waiting is the ANSWER to that
    # question, not a turn of conversation. Nothing downstream may interpret it
    # as an ordinary request — "yes" must not become a half-answered turn.
    # With nothing pending this returns None and the text is parsed normally.
    try:
        from core import announce
        answered = announce.answer(value)
    except Exception:
        answered = None
    if answered == "yes":
        return VoiceCommand("announce_yes")
    if answered == "no":
        return VoiceCommand("announce_no")

    # The announcement gate's own controls. These exist because a gate you
    # cannot switch off is the next complaint.
    if re.match(
        r"^(?:stop asking|stop asking me|don't ask|do not ask|dont ask|just tell me|"
        r"tell me directly|no need to ask|skip the asking|don't ask permission|"
        r"do not ask permission|talk freely|speak freely)\b", value):
        return VoiceCommand("announce_off")

    if re.match(
        r"^(?:ask before you speak|ask before you say|ask me first|always ask first|"
        r"ask before telling me|start asking again|ask permission again)\b", value):
        return VoiceCommand("announce_on")

    if re.match(r"^(?:unmute (?:the )?(?:mic|microphone)|resume listening|start listening again|listen again)\b", value):
        return VoiceCommand("unmute_mic")

    if re.match(
        r"^(?:resume speaking|start speaking again|you can (?:talk|speak) now|stop being quiet|what's up|what is up|"
        r"resume voice|resume replies|resume answering|you can reply now|you can speak now|talk to me|speak to me|"
        r"stop listen only|stop quiet listening|exit listen only|leave listen only|end listen only|"
        r"switch out of listen(?:ing)?(?: only|-only)? mode|switch out of quiet listening|"
        r"exit quiet listening|leave quiet listening|stop listening mode|"
        r"normal mode|back to normal)\b",
        value,
    ):
        return VoiceCommand("resume_output")

    if re.match(
        r"^(?:turn off teaching mode|stop teaching mode|teaching mode off|exit teaching mode|"
        r"switch out of teaching mode|leave teaching mode|stop teaching|turn teaching off|"
        r"teach mode off|teach mode out|normal assistant mode)\b",
        value,
    ):
        return VoiceCommand("teaching_mode_off")

    if re.match(
        r"^(?:turn on teaching mode|start teaching mode|teaching mode on|teaching mode|"
        r"be my teaching assistant|switch to teacher mode|switch to teaching mode|"
        r"switch to teach mode|enter teaching mode|go into teaching mode|"
        r"activate teaching mode|teach mode(?: on)?|switch teach mode on|"
        r"i am teaching|i'm teaching|let's teach)\b",
        value,
    ):
        return VoiceCommand("teaching_mode_on")

    if re.match(
        r"^(?:wake up|wake up now|wake yourself up|you can wake up|you're awake|you are awake|"
        r"i'm awake|i am awake|resume responding|start responding|talk to me again)\b",
        value,
    ):
        return VoiceCommand("wake_up")

    if re.match(
        r"^(?:stay in listening mode|listen only|listen-only|listen quietly|quietly listen|"
        r"listen mode(?: on)?|listen only mode|listen-only mode|go listen only|enter listen(?: only|-only)? mode|"
        r"switch to listen(?:ing)?(?: only|-only)? mode|switch to quiet listening|switch to quiet listen|"
        r"enter quiet listening|go quiet|quiet mode on|quiet mode|"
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

    if re.match(r"^(?:stop listening|pause listening|don't listen|do not listen|mute (?:the )?(?:mic|microphone)|mute for|go mute)\b", value):
        return VoiceCommand("mute_mic", _duration(value, 300))

    # Sleep is NOT a microphone mute. The user wants the assistant to keep
    # listening — and to hear "wake up" — while giving no replies at all.
    if re.match(
        r"^(?:go to sleep|sleep now|sleep|you can sleep now|you can go to sleep|"
        r"go to standby|standby mode|enter sleep mode|sleep mode)\b",
        value,
    ):
        return VoiceCommand("sleep", _duration(value, 0))

    if re.match(r"^(?:be quiet|keep quiet|stop talking|stop speaking|stop your voice)\b", value):
        return VoiceCommand("quiet_output", _duration(value, 0))

    if re.match(
        r"^(?:what mode are you in|which mode are you in|what mode is this|mode status|"
        r"report modes|report your modes|diagnostics|system check|system status|"
        r"what state are you in|status report)\b",
        value,
    ):
        return VoiceCommand("diagnostics")

    return None
