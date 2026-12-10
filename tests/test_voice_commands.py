import unittest

from jarvis_bot.core.voice_commands import (
    CommandType,
    is_wake_word,
    normalize_text,
    parse_command,
    parse_commands,
)


class ParserTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_text("  Listen   ONLY "), "listen only")

    def test_wake_word(self):
        self.assertTrue(is_wake_word("hey Adesuwa"))
        self.assertTrue(is_wake_word("Adesuwa"))
        self.assertFalse(is_wake_word("what time is it"))

    def assertType(self, text, expected):
        self.assertEqual(parse_command(text).type, expected, text)

    def test_listen_only_commands(self):
        self.assertType("listen only", CommandType.ENTER_LISTEN_ONLY)
        self.assertType("go listen only mode", CommandType.ENTER_LISTEN_ONLY)
        self.assertType("stop talking", CommandType.ENTER_LISTEN_ONLY)
        self.assertType("stop listening", CommandType.EXIT_LISTEN_ONLY)
        self.assertType("exit listen only", CommandType.EXIT_LISTEN_ONLY)
        self.assertType("talk to me", CommandType.EXIT_LISTEN_ONLY)

    def test_recap_and_clear(self):
        self.assertType("what did you hear", CommandType.RECAP)
        self.assertType("recap", CommandType.RECAP)
        self.assertType("clear notes", CommandType.CLEAR_NOTES)
        self.assertType("forget that", CommandType.CLEAR_NOTES)

    def test_teaching_commands(self):
        self.assertType("teaching mode", CommandType.ENTER_TEACHING)
        self.assertType("start teaching", CommandType.ENTER_TEACHING)
        self.assertType("stop teaching", CommandType.EXIT_TEACHING)
        self.assertType("back to listening", CommandType.EXIT_TEACHING)

    def test_trading_commands(self):
        self.assertType("switch to trading mode", CommandType.SWITCH_TRADING)
        self.assertType("open trading", CommandType.SWITCH_TRADING)
        self.assertType("close trading", CommandType.CLOSE_TRADING)

    def test_project_builder_commands(self):
        self.assertType("project builder", CommandType.OPEN_PROJECT_BUILDER)
        self.assertType("open project builder", CommandType.OPEN_PROJECT_BUILDER)
        self.assertType("close project builder", CommandType.CLOSE_PROJECT_BUILDER)

    def test_routines_reminders_focus(self):
        self.assertType("start morning routine", CommandType.START_ROUTINE)
        self.assertEqual(parse_command("start morning routine").args.get("name"), "morning")
        self.assertType("stop routine", CommandType.STOP_ROUTINE)
        self.assertType("start focus", CommandType.START_FOCUS)
        self.assertType("stop focus", CommandType.STOP_FOCUS)
        cmd = parse_command("remind me to call the bank")
        self.assertEqual(cmd.type, CommandType.SET_REMINDER)
        self.assertIn("call the bank", cmd.args.get("text", ""))

    def test_memory_and_news(self):
        self.assertType("show memories", CommandType.SHOW_MEMORIES)
        self.assertType("what do you remember", CommandType.SHOW_MEMORIES)
        self.assertType("delete a memory", CommandType.DELETE_MEMORY)
        self.assertType("what's the news", CommandType.NEWS)

    def test_unknown(self):
        self.assertEqual(parse_command("the weather is nice").type, CommandType.UNKNOWN)

    def test_parse_commands_sorted(self):
        cmds = parse_commands("switch to trading mode and close notes")
        self.assertGreaterEqual(len(cmds), 2)
        self.assertEqual([c.confidence for c in cmds], sorted([c.confidence for c in cmds], reverse=True))

    def test_mode_change_flag(self):
        self.assertTrue(parse_command("listen only").is_mode_change)
        self.assertFalse(parse_command("recap").is_mode_change)

    def test_trading_diagnostics_commands(self):
        self.assertType("run a backtest", CommandType.RUN_BACKTEST)
        self.assertType("show paper trades", CommandType.SHOW_PAPER)
        self.assertType("open a paper trade", CommandType.OPEN_PAPER_TRADE)
        self.assertType("show diagnostics", CommandType.SHOW_DIAGNOSTICS)

    def test_news_opt_in_commands(self):
        self.assertType("enable news", CommandType.ENABLE_NEWS)
        self.assertType("turn off the news", CommandType.DISABLE_NEWS)
        self.assertType("what's the news", CommandType.NEWS)


if __name__ == "__main__":
    unittest.main()
