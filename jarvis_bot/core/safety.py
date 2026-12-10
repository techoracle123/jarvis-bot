"""Safer desktop actions.

Classifies proposed shell/file actions and decides whether they may run
without approval. The project builder uses this to require explicit approval
for anything consequential; the assistant never auto-runs destructive
commands.

This is a conservative pattern matcher, not a sandbox. It reduces accidental
damage, it does not guarantee safety against a determined or adversarial
command.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class RiskLevel(Enum):
    SAFE_READ = "safe_read"
    SAFE_WRITE = "safe_write"
    CONSEQUENTIAL = "consequential"
    DESTRUCTIVE = "destructIVE"
    UNKNOWN = "unknown"


@dataclass
class Decision:
    level: RiskLevel
    allowed: bool
    needs_approval: bool
    reason: str
    action: str


# Read-only commands that are safe to run unattended.
_READ_PATTERNS = (
    re.compile(r"^\s*(ls|dir|pwd|cat|head|tail|grep|rg|find|wc|file|stat|du|df|tree)\b"),
    re.compile(r"^\s*git\s+(status|log|diff|show|branch|remote|blame|rev-parse|describe)\b"),
    re.compile(r"^\s*(python3?|pytest|unittest)\s+.*(-m\s+)?(compileall|pytest|unittest|pip\s+(list|show)|-V|--version)\b"),
    re.compile(r"^\s*(pytest|unittest)(\s|$)"),
    re.compile(r"^\s*(echo|printf|date|whoami|uname|hostname|which|command)\b"),
    re.compile(r"^\s*(jq|python3?)\s+-?\s*$"),
)

_WRITE_PATTERNS = (
    re.compile(r"^\s*(mkdir|touch|cp|mv|install)\b"),
    re.compile(r"^\s*git\s+(add|commit|checkout|switch|restore|stash|clean|apply)\b"),
    re.compile(r"^\s*(pip|python3?)\s+.*\b(install|uninstall)\b"),
    re.compile(r"^\s*(sed|awk|tee|chmod|chown|ln)\b"),
)

_CONSEQUENTIAL_PATTERNS = (
    re.compile(r"\b(rm|rmdir|unlink|shred)\b"),
    re.compile(r"\b(mkfs|fdisk|dd)\b"),
    re.compile(r"\b(systemctl|service|launchctl|kill|pkill|killall)\b"),
    re.compile(r"\b(shutdown|reboot|halt|poweroff)\b"),
    re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sh|bash|zsh|python)"),
    re.compile(r"\b(sudo|doas|su)\b"),
    re.compile(r"\b(git\s+(push|reset\s+--hard|clean\s+-[a-z]*f|branch\s+-D))"),
    re.compile(r"\b(docker|kubectl|terraform|ansible|helm)\b"),
    re.compile(r"\b(npm|yarn|pnpm)\s+(publish|install)\b"),
    re.compile(r"\b(sqlite3|psql|mysql|redis-cli)\b"),
)

_SECRET_PATTERNS = (
    re.compile(r"\b(password|passwd|secret|token|api[_-]?key)\b", re.I),
)


def classify_action(action: str) -> RiskLevel:
    text = action.strip()
    if not text:
        return RiskLevel.UNKNOWN
    for pattern in _CONSEQUENTIAL_PATTERNS:
        if pattern.search(text):
            return RiskLevel.DESTRUCTIVE
    for pattern in _WRITE_PATTERNS:
        if pattern.search(text):
            return RiskLevel.SAFE_WRITE
    for pattern in _READ_PATTERNS:
        if pattern.search(text):
            return RiskLevel.SAFE_READ
    if text.startswith("python") or text.startswith("python3"):
        # Unknown python invocation: consequential until proven otherwise.
        return RiskLevel.CONSEQUENTIAL
    return RiskLevel.UNKNOWN


def contains_secret_reference(action: str) -> bool:
    return any(p.search(action) for p in _SECRET_PATTERNS)


class ActionPolicy:
    """Decides whether an action may run, and whether approval is required."""

    def __init__(
        self,
        auto_allow: Iterable[RiskLevel] = (RiskLevel.SAFE_READ,),
        max_output_bytes: int = 200_000,
        command_timeout_s: float = 120.0,
    ) -> None:
        self.auto_allow = set(auto_allow)
        self.max_output_bytes = max_output_bytes
        self.command_timeout_s = command_timeout_s
        self._approvals: dict[str, Decision] = {}

    def check(self, action: str) -> Decision:
        level = classify_action(action)
        allowed = level in self.auto_allow
        needs_approval = not allowed
        reason = f"classified {level.value}"
        if contains_secret_reference(action):
            needs_approval = True
            allowed = False
            reason = "references credentials/secrets"
        decision = Decision(level, allowed, needs_approval, reason, action)
        return decision

    def approve(self, action: str, token: str | None = None) -> Decision:
        """Record an explicit user approval for this exact action text."""
        decision = self.check(action)
        decision.allowed = True
        decision.needs_approval = False
        decision.reason = "explicitly approved by user"
        self._approvals[action] = decision
        return decision

    def is_approved(self, action: str) -> bool:
        return action in self._approvals

    def revoke(self, action: str) -> bool:
        return self._approvals.pop(action, None) is not None

    @property
    def approvals(self) -> list[str]:
        return sorted(self._approvals)
