"""core/announce.py — ask before saying anything nobody asked for.

THE COMPLAINT
    The assistant "just starts spewing" notifications: a check-in after fifteen
    quiet minutes, a news watch every half hour, a monitor alert, a briefing at
    startup, a reminder set last week. None of it was asked for at the moment it
    was said.

WHY NOT A MUTE SWITCH
    A mute switch is one more setting to find, and it throws away the useful
    half along with the noise. The fix is a gate: an announcement is OFFERED
    first — one short spoken question and a yes/no banner — and the content is
    only ever said after a yes. A no costs nothing and is forgotten (ask again
    next time, the user's choice), so a routine that is sometimes welcome is
    never permanently silenced.

WHAT IS GATED
    Everything the assistant decides to say on its own, by default — including a
    reminder the user set earlier, which is what was asked for. `policy()` can
    return "always" or "never" per source for anyone who wants the old behaviour
    back, and one switch turns the whole gate off.

THE TWO ANSWER PATHS
    Voice — `core/voice_commands` routes a bare yes/no here while an offer is
    pending, so "yes" is never mistaken for an ordinary turn.
    Screen — the banner's YES runs the same delivery.
    Delivery is idempotent per offer, so saying yes AND clicking cannot say it
    twice.

This module has no Qt and no session dependency: the interface binds `show` /
`ask` / `log` once, exactly as `core/confirm.py` does. That keeps the policy
testable without a window.
"""
from __future__ import annotations

import threading
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Optional

# How long an offer waits for an answer. Long enough to cross the room, short
# enough that a banner does not sit on the HUD all afternoon.
OFFER_TIMEOUT = 90.0

# The sources that can be gated. Anything not listed still asks — the default
# is the strict one, and an unlisted source is a new feature somebody forgot to
# register, which should fail towards asking rather than towards talking.
KNOWN_SOURCES = ("briefing", "checkin", "news_watch", "monitor", "weather",
                 "reminder", "routine", "plugin")

# The user's standing choice: everything asks, including reminders.
DEFAULT_POLICY = "ask"

_ASK = "ask"
_ALWAYS = "always"
_NEVER = "never"
_MODES = (_ASK, _ALWAYS, _NEVER)


@dataclass
class Offer:
    key: str
    source: str
    title: str
    body: str = ""
    deliver: Callable[[], None] = field(default=lambda: None)
    at: float = 0.0
    expires: float = 0.0
    delivered: bool = False

    def describe(self) -> str:
        return self.body or self.title


_offer: Optional[Offer] = None
_lock = threading.Lock()

_show_cb: Optional[Callable[[str, str], None]] = None   # (title, detail) -> banner
_hide_cb: Optional[Callable[[], None]] = None
_ask_cb:  Optional[Callable[[str], None]] = None        # spoken question
_log_cb:  Optional[Callable[[str], None]] = None


def bind(show=None, hide=None, ask=None, log=None) -> None:
    """Wire this module to the HUD. Called once from main.py at startup."""
    global _show_cb, _hide_cb, _ask_cb, _log_cb
    if show is not None:
        _show_cb = show
    if hide is not None:
        _hide_cb = hide
    if ask is not None:
        _ask_cb = ask
    if log is not None:
        _log_cb = log


def _now() -> float:
    """The monotonic clock, in one place so a test can move it."""
    return time.monotonic()


def _log(msg: str) -> None:
    if _log_cb:
        try:
            _log_cb(msg)
        except Exception:
            pass


# ── policy ───────────────────────────────────────────────────────────────────
def policy(source: str) -> str:
    """'ask' | 'always' | 'never' for one source. Default: ask."""
    try:
        from memory.config_manager import get_announce_policy
        table = get_announce_policy() or {}
    except Exception:
        table = {}
    value = str(table.get(str(source or ""), DEFAULT_POLICY)).strip().casefold()
    return value if value in _MODES else DEFAULT_POLICY


def set_policy(source: str, mode: str) -> str:
    """Set one source's policy. Returns the value stored."""
    mode = str(mode or "").strip().casefold()
    if mode not in _MODES:
        raise ValueError("policy must be ask, always or never")
    from memory.config_manager import get_announce_policy, save_announce_policy
    table = dict(get_announce_policy() or {})
    table[str(source or "")] = mode
    save_announce_policy(table)
    return mode


def gate_enabled() -> bool:
    """The one switch that turns the whole gate off."""
    try:
        from memory.config_manager import get_announce_gate_enabled
        return bool(get_announce_gate_enabled())
    except Exception:
        return True


def set_gate_enabled(enabled: bool) -> None:
    from memory.config_manager import save_announce_gate_enabled
    save_announce_gate_enabled(bool(enabled))


def gated(source: str) -> bool:
    return gate_enabled() and policy(source) == _ASK


# ── the pending offer ────────────────────────────────────────────────────────
def pending() -> Optional[Offer]:
    return _offer


def is_pending(source: str = "") -> bool:
    """True while an offer awaits an answer. `source` filters to one source."""
    with _lock:
        if _offer is None:
            return False
        if source and _offer.source != source:
            return False
        return _offer.expires >= _now()


def clear() -> None:
    """Drop the pending offer without delivering. Used at shutdown."""
    global _offer
    with _lock:
        _offer = None
    _call(_hide_cb)


def _call(fn, *args) -> None:
    if fn is None:
        return
    try:
        fn(*args)
    except Exception as e:
        _log(f"[Announce] callback failed: {type(e).__name__}: {e}")


def _withdraw() -> None:
    _call(_hide_cb)


def offer(*, source: str, title: str, body: str = "",
          deliver: Callable[[], None] | None = None,
          timeout: float = OFFER_TIMEOUT) -> str:
    """Offer something to say. Returns 'offered' | 'delivered' | 'suppressed'.

    'delivered' means the source is not gated, so the content was said at once
    and nothing is waiting. 'suppressed' means the source is muted.
    """
    global _offer
    if not gate_enabled():
        _run(deliver)
        return "delivered"
    mode = policy(source)
    if mode == _ALWAYS:
        _run(deliver)
        return "delivered"
    if mode == _NEVER:
        _log(f"[Announce] '{title}' suppressed by policy (source: {source})")
        return "suppressed"

    with _lock:
        # One offer at a time. Replacing the old one is not a second
        # interruption: the newest thing is the one worth asking about, and a
        # stale check-in from before it is not.
        if _offer is not None:
            _log(f"[Announce] '{_offer.title}' replaced by '{title}' unanswered")
        _offer = Offer(key=f"a{int(time.time() * 1000)}", source=str(source or ""),
                       title=str(title or ""), body=str(body or ""),
                       deliver=deliver or (lambda: None),
                       at=_now(),
                       expires=_now() + max(5.0, float(timeout)))

    _call(_show_cb, str(title), str(body or title))
    # The spoken question is a question, not the content. The assistant must not
    # read the payload out here: that is the whole point of the gate.
    _call(_ask_cb, _question(str(title), str(body or ""), source))
    _log(f"[Announce] Offered '{title}' — waiting for a yes")
    return "offered"


def _question(title: str, body: str, source: str) -> str:
    """The instruction the assistant gets. It asks; it does not tell."""
    what = f" {body}" if body and body != title else ""
    return (
        f"[OFFER — nobody asked for this just now] You are holding something to say: "
        f"{title}.{what}\n"
        "Do NOT say it yet. Ask the user ONE short question in their own language: "
        "do they want to hear it?\n"
        "If they say yes, it will be delivered for you — do not read it out yourself. "
        "If they say no, say nothing more about it and let it go. "
        "There is also a yes/no banner on screen."
    )


def _run(deliver: Callable[[], None] | None) -> None:
    if deliver is None:
        return
    try:
        deliver()
    except Exception as e:
        _log(f"[Announce] delivery failed: {type(e).__name__}: {e}")


def _finish(accept: bool, key: str = "") -> Optional[Offer]:
    """Take the offer off screen and deliver it once. Returns the offer."""
    global _offer
    with _lock:
        current = _offer
        if current is None:
            return None
        if key and current.key != key:
            return None
        if current.delivered:
            _offer = None
            return None
        current.delivered = True
        deliver = current.deliver
        _offer = None
    _withdraw()
    if accept:
        _run(deliver)
        _log(f"[Announce] '{current.title}' accepted")
    else:
        _log(f"[Announce] '{current.title}' declined — not said")
    return current


def accept(key: str = "") -> bool:
    """The user said yes, out loud or on screen."""
    return _finish(True, key) is not None


def reject(key: str = "") -> bool:
    """The user said no, out loud or on screen. Nothing is remembered."""
    return _finish(False, key) is not None


def expire() -> bool:
    """The offer waited too long. Dropped, and never repeated from memory —
    the routine that made it will simply offer again next time."""
    global _offer
    with _lock:
        if _offer is None:
            return False
        title = _offer.title
        _offer = None
    _withdraw()
    _log(f"[Announce] '{title}' was not answered in time — dropped")
    return True


# ── the spoken answer ────────────────────────────────────────────────────────
def _fold(text: str) -> str:
    """Casefold, strip diacritics, collapse space. 'Bẹẹni' and 'bẹẹni' match."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().replace("’", "'").split())


# The table is stored folded, so a user's answer and the table entry go through
# exactly the same normalisation. Folding only the input would leave "bẹẹni" in
# the table and "beeni" in the answer, and Yoruba would silently not work.
_YES = frozenset(_fold(w) for w in {
    "yes", "yeah", "yep", "yup", "ya", "sure", "ok", "okay", "alright", "fine",
    "please", "go ahead", "do it", "tell me", "say it", "i do", "i want to",
    "why not", "of course", "definitely", "absolutely", "certainly", "indeed",
    "sounds good", "go on", "continue", "yes please", "hit me",
    # Turkish / German / French / Spanish / Portuguese
    "evet", "tamam", "ja", "oui", "si", "sim", "vale", "d'accord",
    # Arabic / Yoruba / Igbo
    "نعم", "bẹẹni", "bee ni", "ẹnẹ",
})
_NO = frozenset(_fold(w) for w in {
    "no", "nope", "nah", "no way", "not now", "later", "maybe later", "leave it",
    "skip it", "skip", "cancel", "don't", "do not", "dont", "never mind",
    "nevermind", "not interested", "no thanks", "no thank you", "i don't want to",
    "not really", "pass",
    # Turkish / German / French / Spanish / Portuguese
    "hayır", "hayir", "yok", "nein", "non", "no gracias", "nao", "não",
    # Arabic / Hausa / Yoruba / Igbo
    "لا", "la", "a'a", "rara", "mba", "adighi",
})
assert not (_YES & _NO), "an answer cannot be both yes and no"


# Bare answers only. A phrase like "yes but later" is deliberately not accepted:
# the offer is one question and anything more complicated is an ordinary turn.
# The two sets must be disjoint — an answer in both is a coin toss, and "is it
# yes or no" is exactly the kind of thing that must never be guessed.
def answer(text: str) -> Optional[str]:
    """Consume a bare yes/no for the pending offer. 'yes' | 'no' | None.

    Returns None when the text is not a bare answer, so the caller treats it as
    an ordinary turn. Only acts while an offer is actually pending.
    """
    if not is_pending():
        return None
    folded = _fold(text)
    if not folded:
        return None
    if folded in _YES:
        return "yes" if _finish(True) is not None else None
    if folded in _NO:
        return "no" if _finish(False) is not None else None
    return None


def sweep() -> bool:
    """Expire an offer that has waited too long. Called from the routine
    engine's tick, so no timer thread of its own is needed."""
    with _lock:
        due = (_offer is not None and _offer.expires <= _now())
    return expire() if due else False


def describe_pending() -> str:
    """One line for the activity log / tests."""
    o = _offer
    if o is None:
        return "nothing is waiting to be heard"
    return f"waiting: {o.title} (source {o.source})"
