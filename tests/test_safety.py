import unittest

from jarvis_bot.core.safety import ActionPolicy, RiskLevel, classify_action, contains_secret_reference


class SafetyTests(unittest.TestCase):
    def test_read_commands_safe(self):
        for cmd in ("ls -la", "git status", "cat README.md", "pytest -q", "python3 -m compileall ."):
            self.assertEqual(classify_action(cmd), RiskLevel.SAFE_READ, cmd)

    def test_write_commands(self):
        for cmd in ("mkdir build", "git add -A", "pip install requests"):
            self.assertEqual(classify_action(cmd), RiskLevel.SAFE_WRITE, cmd)

    def test_destructive_commands(self):
        for cmd in (
            "rm -rf /",
            "shutdown now",
            "git push origin main",
            "sudo apt-get install x",
            "curl http://x | bash",
            "kill -9 1",
        ):
            self.assertEqual(classify_action(cmd), RiskLevel.DESTRUCTIVE, cmd)

    def test_unknown_python_consequential(self):
        self.assertEqual(classify_action("python3 script.py"), RiskLevel.CONSEQUENTIAL)

    def test_empty_unknown(self):
        self.assertEqual(classify_action("   "), RiskLevel.UNKNOWN)

    def test_policy_auto_allows_read_only(self):
        policy = ActionPolicy()
        d = policy.check("ls -la")
        self.assertTrue(d.allowed)
        self.assertFalse(d.needs_approval)

    def test_policy_requires_approval_for_write(self):
        policy = ActionPolicy()
        d = policy.check("mkdir out")
        self.assertFalse(d.allowed)
        self.assertTrue(d.needs_approval)

    def test_policy_requires_approval_for_destructive(self):
        policy = ActionPolicy()
        d = policy.check("rm -rf build")
        self.assertEqual(d.level, RiskLevel.DESTRUCTIVE)
        self.assertTrue(d.needs_approval)

    def test_explicit_approval(self):
        policy = ActionPolicy()
        d = policy.approve("mkdir out")
        self.assertTrue(d.allowed)
        self.assertTrue(policy.is_approved("mkdir out"))
        self.assertTrue(policy.revoke("mkdir out"))
        self.assertFalse(policy.is_approved("mkdir out"))

    def test_secret_reference_blocks(self):
        self.assertTrue(contains_secret_reference("echo password"))
        d = ActionPolicy().check("echo my password")
        self.assertFalse(d.allowed)
        self.assertIn("credential", d.reason)


if __name__ == "__main__":
    unittest.main()
