"""Teaching mode: a classroom is not a conversation.

The problem this solves
-----------------------
In a classroom the assistant hears *everything* — the teacher working through a
problem, the students talking, the teacher asking the class a rhetorical
question. An ordinary assistant treats all of it as a request and answers, which
is exactly wrong: the teacher did not ask *it* anything.

So teaching mode inverts the default. Speech is heard and transcribed as usual,
but it only becomes a turn when the speaker is plainly talking **to Adesuwa**.
Everything else is listened to and dropped: no spoken reply, no log line, no
memory write.

What counts as "to Adesuwa"
---------------------------
Two things, either of which is enough:

1. **The name.** "Adesuwa, what does this mean?" — the unambiguous signal, and
   the one the teacher naturally uses while writing on the board. A name match is
   a whole-word match, so "Adesuwa" inside another word does not count.
2. **An explicit request for its view.** "what do you think", "your thoughts on
   this", "can you explain that". These are phrased at the assistant rather than
   at the class.

Deliberately *not* triggers: "what does this mean?", "can you explain?",
"any questions?" — a teacher says those to a room full of students constantly,
and answering them is the behaviour being removed.

The reply itself is handled by the prompt injected in `main.py`; this module only
decides whether to speak at all.
"""

from __future__ import annotations

import re

# Phrased at the assistant, not at the class. Kept short on purpose: every
# phrase here is a chance to answer a rhetorical question the teacher aimed at
# the students, so only unambiguous ones belong.
REQUEST_PHRASES = (
    "what do you think",
    "what's your take",
    "what is your take",
    "your thoughts on this",
    "your thoughts on that",
    "your input on this",
    "your input on that",
    "do you agree",
    "don't you agree",
    "can you explain this",
    "can you explain that",
    "could you explain this",
    "could you explain that",
    "help me explain this",
    "help me explain that",
    "say something",
    "chime in",
    "weigh in",
    "what would you say",
    "what can you add",
    "do you have anything to add",
    "is that right",
    "is this right",
    "am i right",
)

# Words that are not the assistant's name but contain it. Guards against a
# substring match calling a different word an address.
_NAME_CACHE: dict[str, re.Pattern] = {}


def _name_pattern(name: str) -> re.Pattern:
    """A whole-word matcher for one name, cached.

    Names arrive often (every transcribed block in teaching mode), so the
    compiled pattern is kept rather than rebuilt each time.
    """
    key = name.casefold()
    pat = _NAME_CACHE.get(key)
    if pat is None:
        pat = re.compile(r"(?<![\w])" + re.escape(key) + r"(?![\w])")
        _NAME_CACHE[key] = pat
    return pat


def normalize(text: str) -> str:
    """Lower-case, curly apostrophes straightened, runs of space collapsed."""
    value = str(text or "").casefold().replace("’", "'")
    return " ".join(value.split())


def is_addressed_to_assistant(text: str, name: str = "adesuwa") -> bool:
    """True when `text` is plainly directed at the assistant.

    >>> is_addressed_to_assistant("Adesuwa, what does this mean?")
    True
    >>> is_addressed_to_assistant("Now class, what does this mean?")
    False
    >>> is_addressed_to_assistant("what do you think about this?")
    True
    """
    value = normalize(text)
    if not value:
        return False

    clean = str(name or "").strip().casefold()
    if clean and _name_pattern(clean).search(value):
        return True

    return any(phrase in value for phrase in REQUEST_PHRASES)


def teaching_reply_guidance() -> str:
    """The instruction sent with a teaching reply, so answers stay classroom-ready."""
    return (
        "[TEACHING MODE — CLASSROOM ANSWER] Answer the teacher's question directly "
        "and concisely. Define the term or idea first, then one short example or "
        "analogy. Plain language, no marketing tone, no follow-on questions unless "
        "they help. Two to four sentences."
    )
