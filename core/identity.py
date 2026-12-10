"""Assistant display identity and compatibility migration helpers."""
from __future__ import annotations

DEFAULT_ASSISTANT_NAME = "Adesuwa"
_LEGACY_DEFAULTS = {"jarvis", "j.a.r.v.i.s", "j.a.r.v.i.s."}


def normalize_assistant_name(value: object = None) -> str:
    """Return a safe display name, migrating the former built-in name.

    Explicit custom names remain untouched. Empty values and the old built-in
    default migrate to Adesuwa so existing installs follow the rename without
    overwriting a user's genuinely custom name.
    """
    name = str(value or "").strip()
    if not name or name.casefold() in _LEGACY_DEFAULTS:
        return DEFAULT_ASSISTANT_NAME
    return name[:48]
