"""Voice-command recognition.

A small, dependency-free phrase parser. It is intentionally transparent: every
rule is a regular expression with a confidence, so behaviour can be unit-tested
and diagnostics can report which rule fired. Cloud/STT transcripts are matched
case-insensitively after light normalisation.

The parser never acts on its own; it returns :class:`Command` objects for the
session/worker layer to apply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class CommandType(Enum):
    WAKE = "wake"
    ENTER_LISTEN_ONLY = "enter_listen_only"
    EXIT_LISTEN_ONLY = "exit_listen_only"
    RECAP = "recap"
    CLEAR_NOTES = "clear_notes"
    ENTER_TEACHING = "enter_teaching"
    EXIT_TEACHING = "exit_teaching"
    SWITCH_TRADING = "switch_trading"
    CLOSE_TRADING = "close_trading"
    OPEN_PROJECT_BUILDER = "open_project_builder"
    CLOSE_PROJECT_BUILDER = "close_project_builder"
    START_ROUTINE = "start_routine"
    STOP_ROUTINE = "stop_routine"
    SET_REMINDER = "set_reminder"
    START_FOCUS = "start_focus"
    STOP_FOCUS = "stop_focus"
    NEWS = "news"
    ENABLE_NEWS = "enable_news"
    DISABLE_NEWS = "disable_news"
    RUN_BACKTEST = "run_backtest"
    SHOW_PAPER = "show_paper"
    OPEN_PAPER_TRADE = "open_paper_trade"
    SHOW_DIAGNOSTICS = "show_diagnostics"
    SHOW_MEMORIES = "show_memories"
    DELETE_MEMORY = "delete_memory"
    TASKS = "tasks"
    HELP = "help"
    STOP = "stop"
    UNKNOWN = "unknown"


@dataclass
class Command:
    type: CommandType
    raw: str
    args: dict = field(default_factory=dict)
    confidence: float = 1.0

    @property
    def is_mode_change(self) -> bool:
        return self.type in {
            CommandType.ENTER_LISTEN_ONLY,
            CommandType.EXIT_LISTEN_ONLY,
            CommandType.ENTER_TEACHING,
            CommandType.EXIT_TEACHING,
            CommandType.SWITCH_TRADING,
            CommandType.CLOSE_TRADING,
            CommandType.OPEN_PROJECT_BUILDER,
            CommandType.CLOSE_PROJECT_BUILDER,
        }


# (type, compiled regex, confidence). Order matters: more specific first.
_RULES: list[tuple[CommandType, re.Pattern[str], float]] = [
    (CommandType.CLEAR_NOTES, re.compile(r"\b(clear|close|forget|discard)\b.?\b(notes?|transcript|that|this|what you heard)\b", re.I), 0.98),
    (CommandType.RECAP, re.compile(r"\b(what (did|have) (i|you) (say|heard|hear)|recap|repeat what you heard|what was said)\b", re.I), 0.96),
    (CommandType.EXIT_LISTEN_ONLY, re.compile(r"\b(stop listening|exit listen[- ]only|leave listen[- ]only|talk to me|resume talking|speak to me|wake up)\b", re.I), 0.95),
    (CommandType.ENTER_LISTEN_ONLY, re.compile(r"\b(listen[- ]only|go listen[- ]only|enter listen[- ]only|stop talking|be quiet|stay quiet|quiet mode)\b", re.I), 0.95),
    (CommandType.EXIT_TEACHING, re.compile(r"\b(stop teaching|exit teaching|end teaching|finish teaching|back to listening|return to listening)\b", re.I), 0.96),
    (CommandType.ENTER_TEACHING, re.compile(r"\b(teaching mode|start teaching|teach mode|begin teaching|i(?:'| a)m teaching)\b", re.I), 0.96),
    (CommandType.CLOSE_TRADING, re.compile(r"\b(close trading|exit trading|leave trading|stop trading)\b", re.I), 0.94),
    (CommandType.SWITCH_TRADING, re.compile(r"\b(switch to trading|open trading|trading mode|show trading|go to trading)\b", re.I), 0.97),
    (CommandType.CLOSE_PROJECT_BUILDER, re.compile(r"\b(close project builder|exit project builder|leave project builder)\b", re.I), 0.94),
    (CommandType.OPEN_PROJECT_BUILDER, re.compile(r"\b(project builder|open project builder|build a project|new project|start a project)\b", re.I), 0.96),
    (CommandType.STOP_ROUTINE, re.compile(r"\b(stop routine|cancel routine|end routine)\b", re.I), 0.95),
    (CommandType.START_ROUTINE, re.compile(r"\b(start|run|begin) (the )?(?P<name>[a-z0-9 \-]{2,30}?) routine\b", re.I), 0.9),
    (CommandType.STOP_FOCUS, re.compile(r"\b(stop focus|end focus|finish focus|exit focus)\b", re.I), 0.95),
    (CommandType.START_FOCUS, re.compile(r"\b(start|begin) focus(?P<dur> for (?P<minutes>\d+) minutes?)?\b", re.I), 0.93),
    (CommandType.SET_REMINDER, re.compile(r"\b(remind me to|set (a )?reminder( to)?)\s+(?P<text>.+)$", re.I), 0.9),
    (CommandType.DELETE_MEMORY, re.compile(r"\b(delete|remove|forget) (a )?(memory|remembered item)\b", re.I), 0.92),
    (CommandType.SHOW_MEMORIES, re.compile(r"\b(show|list|what) .{0,12}(memories|do you remember)\b", re.I), 0.9),
    (CommandType.TASKS, re.compile(r"\b(tasks?|to-?do|activity|what did you do)\b", re.I), 0.85),
    (CommandType.DISABLE_NEWS, re.compile(r"\b(turn off|disable|stop) (the )?news\b", re.I), 0.93),
    (CommandType.ENABLE_NEWS, re.compile(r"\b(turn on|enable|start) (the )?news\b", re.I), 0.93),
    (CommandType.NEWS, re.compile(r"\b(news|headlines|what(?:'s| is) happening)\b", re.I), 0.88),
    (CommandType.OPEN_PAPER_TRADE, re.compile(r"\b(open|start|record) (a )?paper (trade|position)\b", re.I), 0.94),
    (CommandType.SHOW_PAPER, re.compile(r"\b(paper trades?|show trades?|trade log|journal)\b", re.I), 0.9),
    (CommandType.RUN_BACKTEST, re.compile(r"\b(run (a )?backtest|backtest|evaluate strategy|test strategy)\b", re.I), 0.9),
    (CommandType.SHOW_DIAGNOSTICS, re.compile(r"\b(diagnostics|system status|health check)\b", re.I), 0.88),
    (CommandType.HELP, re.compile(r"\b(help|what can you do|commands)\b", re.I), 0.85),
    (CommandType.STOP, re.compile(r"^\s*(stop|cancel|never ?mind)\s*$", re.I), 0.9),
    (CommandType.WAKE, re.compile(r"\b(hey |ok |hi )?adesuwa\b", re.I), 0.9),
]


def normalize_text(text: str) -> str:
    return " ".join(str(text).strip().lower().split())


def parse_command(text: str) -> Command:
    """Parse one transcript utterance into a single best command."""
    norm = normalize_text(text)
    if not norm:
        return Command(CommandType.UNKNOWN, text, confidence=0.0)
    for ctype, pattern, confidence in _RULES:
        m = pattern.search(norm)
        if m:
            args = {k: v for k, v in m.groupdict().items() if v is not None}
            return Command(ctype, text, args=args, confidence=confidence)
    return Command(CommandType.UNKNOWN, text, confidence=0.0)


def parse_commands(text: str) -> list[Command]:
    """Parse all commands found in an utterance, highest confidence first."""
    norm = normalize_text(text)
    found: list[Command] = []
    for ctype, pattern, confidence in _RULES:
        m = pattern.search(norm)
        if m:
            args = {k: v for k, v in m.groupdict().items() if v is not None}
            found.append(Command(ctype, text, args=args, confidence=confidence))
    found.sort(key=lambda c: c.confidence, reverse=True)
    return found


def is_wake_word(text: str) -> bool:
    return re.search(r"\b(hey |ok |hi )?adesuwa\b", normalize_text(text)) is not None


def command_help() -> str:
    return (
        "Voice commands: 'listen only' and 'stop listening' control silent "
        "transcription; 'what did you hear' recaps it and 'clear notes' "
        "erases it. 'teaching mode' / 'stop teaching' controls classroom "
        "answering. 'switch to trading mode', 'project builder', 'start "
        "routine ...', 'remind me to ...', 'start focus', 'show memories', "
        "'news' on request, 'enable/disable news', 'run a backtest', 'show "
        "paper trades', 'open a paper trade', 'show diagnostics', and 'help'."
    )
