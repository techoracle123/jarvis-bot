"""Mode switches: the transitions, owned in one place.

The complaint behind this module: a mode control could *announce* a change
without moving any state, and the only way to tell was to read `main.py`. The
transitions for teaching mode, quiet listening and sleep now live here as pure
functions over a state dict, so a test can apply an action and assert the state
actually moved.

Two rules the transitions encode, both of which were bugs once:

* **Sleep keeps listening.** Sleep is quiet listening with a different light,
  not a microphone mute — muting would make "wake up" impossible to hear.
* **Teaching mode is a filter, not a personality.** It changes which speech is
  answered, and it persists across restarts. It does not silently record the
  classroom.

`trading` is deliberately absent: turning it on starts a market monitor and
turning it off stops one, which is a side effect rather than a flag transition.
The UI still publishes it alongside these.
"""
from __future__ import annotations

from dataclasses import dataclass

MODE_KEYS = ("teaching", "listen_only", "sleeping")

# Actions this module owns. Anything else is left to the caller.
TEACHING_ON = "teaching_mode_on"
TEACHING_OFF = "teaching_mode_off"
LISTEN_ONLY_ON = "listen_only_on"
RESUME_OUTPUT = "resume_output"
SLEEP = "sleep"
WAKE_UP = "wake_up"


def new_state(**overrides) -> dict:
    """A fresh mode state. `overrides` exists for the persisted teaching flag."""
    state = {key: False for key in MODE_KEYS}
    for key, value in overrides.items():
        if key in state:
            state[key] = bool(value)
    return state


@dataclass(frozen=True)
class Transition:
    """What applying an action did, and what the caller should do about it."""

    changed: bool
    note: str
    #: Text queued into the model context. None means nothing is queued.
    control_text: str | None = None
    #: Stop any audio that is currently playing.
    silence: bool = False
    #: Suppress the reply to the turn this action arrived in.
    quiet_turn: bool = False


def _teaching_text(enabled: bool, assistant_name: str) -> str:
    if enabled:
        return (
            "[APPLICATION MODE UPDATE — NOT A QUESTION] Teaching mode is now ON. "
            "The user is teaching a class. They will talk to the students, not to you: "
            "lecture, rhetorical questions, instructions to the room. NONE of that is a "
            "request for you and you must not answer it. Only when they address you by "
            f"name ({assistant_name}) or explicitly ask for your view should you respond. "
            "When you do answer: " + _reply_guidance() +
            " Do not acknowledge this control message."
        )
    return (
        "[APPLICATION MODE UPDATE — NOT A QUESTION] Teaching mode is now OFF. "
        "Return to the normal personal-assistant style. Do not acknowledge this control message."
    )


def _reply_guidance() -> str:
    """Imported lazily so this module stays importable without the assistant.

    `core.teaching` imports nothing but `re`, and `teaching_reply_guidance()`
    is a constant string, so the only realistic failure is the import itself.
    """
    try:
        from core.teaching import teaching_reply_guidance
        return teaching_reply_guidance()
    except ImportError:
        return "answer plainly and briefly."


def apply(state: dict, action: str, *, assistant_name: str = "adesuwa") -> Transition:
    """Apply one mode action to `state` in place and describe the result.

    Unknown actions are a no-op with `changed=False`, so the caller can route
    them elsewhere without a dispatch table of its own.
    """
    if action == TEACHING_ON:
        changed = not bool(state.get("teaching"))
        state["teaching"] = True
        return Transition(
            changed=changed,
            note=("Teaching mode is on. Adesuwa stays quiet unless you address her "
                  "by name or ask for her view."),
            control_text=_teaching_text(True, assistant_name),
        )
    if action == TEACHING_OFF:
        changed = bool(state.get("teaching"))
        state["teaching"] = False
        return Transition(
            changed=changed,
            note="Teaching mode is off.",
            control_text=_teaching_text(False, assistant_name),
        )
    if action == LISTEN_ONLY_ON:
        changed = not bool(state.get("listen_only"))
        state["listen_only"] = True
        return Transition(
            changed=changed,
            note=("Listen-only mode active. Speech is still processed by the configured "
                  "assistant provider so it can recognize the resume phrase; spoken replies "
                  "and tool actions are suppressed. Say ‘Adesuwa, what's up’ or ‘you can "
                  "talk now’ to resume."),
            silence=True,
            quiet_turn=True,
        )
    if action == RESUME_OUTPUT:
        was_listening = bool(state.get("listen_only"))
        state["listen_only"] = False
        return Transition(
            changed=was_listening,
            note=("Listen-only mode ended; normal replies resumed." if was_listening
                  else "Audio replies resumed."),
        )
    if action == SLEEP:
        changed = not bool(state.get("sleeping"))
        # Sleep is quiet listening, not a mute: the microphone stays live so the
        # wake phrase can be heard.
        state["sleeping"] = True
        state["listen_only"] = True
        return Transition(
            changed=changed,
            note="Asleep — still listening. Say ‘wake up’ to resume replies.",
            silence=True,
            quiet_turn=True,
        )
    if action == WAKE_UP:
        changed = bool(state.get("sleeping"))
        state["sleeping"] = False
        state["listen_only"] = False
        return Transition(
            changed=changed,
            note="Awake — normal replies resumed.",
        )
    return Transition(changed=False, note="")


def describe(state: dict) -> list[str]:
    """The STATUS panel's spoken diagnostics, in a fixed order."""
    return [
        f"Teaching mode is {'on' if state.get('teaching') else 'off'}",
        f"quiet listening is {'on' if state.get('listen_only') else 'off'}",
        f"I am {'asleep' if state.get('sleeping') else 'awake'}",
    ]
