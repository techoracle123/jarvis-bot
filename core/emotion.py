"""Conservative mood cues for the avatar, never for deciding what to say."""
from __future__ import annotations

import re

# Phrase-level cues avoid reacting to incidental single words in factual speech.
_CUES = (
    ("amused", (
        "that's funny", "that is funny", "that's hilarious", "that is hilarious",
        "that made me laugh", "haha", "ha, that's",
    )),
    ("skeptical", (
        "i'm not convinced", "i am not convinced", "that seems unlikely",
        "i doubt that", "are you sure about that",
    )),
    ("sad", (
        "sorry for your loss", "my condolences", "sorry to hear that",
        "sorry you're going through", "sorry you are going through",
        "that's heartbreaking", "that is heartbreaking", "that sounds painful",
    )),
    ("happy", (
        "congratulations", "great news", "that's wonderful", "that is wonderful",
        "well done", "you did it", "glad to hear", "happy for you",
    )),
    ("surprised", (
        "that's unexpected", "that is unexpected", "i didn't expect", "i did not expect",
        "what a surprise", "surprisingly",
    )),
    ("anxious", (
        "i'm anxious", "i am anxious", "i'm worried", "i am worried",
        "this is frightening", "i'm afraid",
    )),
    ("concerned", (
        "security alert", "immediate danger", "serious risk", "critical warning",
        "urgent warning", "this is unsafe", "high-risk situation",
    )),
    ("curious", (
        "i'm curious", "i am curious", "interesting question", "i wonder",
        "let's explore", "lets explore",
    )),
)


def infer_emotion(text: str) -> str:
    """Return one small facial cue from explicit wording, else neutral.

    The avatar does not infer the user's feelings and this result never changes
    response content, safety decisions, memory, or tool routing.
    """
    normalized = " ".join(str(text or "").casefold().replace("’", "'").replace("‘", "'").split())
    if not normalized:
        return "neutral"
    for emotion, cues in _CUES:
        if any(cue in normalized for cue in cues):
            return emotion
    # Standalone alarming terms are intentional, conservative cue overrides.
    if re.search(r"\b(danger|urgent|critical|unsafe|emergency)\b", normalized):
        return "concerned"
    return "neutral"
