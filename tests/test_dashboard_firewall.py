"""The Linux firewall path used a variable it did not have.

`_ensure_network_access(*ports)` opens the OS firewall for every port it is
given. The Linux branches all referenced a single bare `port`, which the
function never defines, so opening REMOTE CONTROL on Linux raised NameError
inside a background thread — swallowed by the thread, so the phone stayed
unreachable and nothing was printed. Windows was already correct.

These tests pin the signature shape and the per-port calls, without needing a
firewall or root.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from unittest import mock

from dashboard import server


def _run_ensure(platform: str, which: str, *ports: int) -> list[list]:
    """Drive _ensure_network_access down one Linux branch and return every call.

    `_privileged` is a closure inside the function, so it cannot be patched; the
    fake `subprocess.run` answers pkexec/sudo with a zero exit code instead,
    which is what makes `_privileged` return True.
    """
    calls: list[list] = []

    def fake_run(cmd, **kwargs):
        cmd = [str(part) for part in cmd]
        calls.append(cmd)
        result = subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if which == "ufw":
            result.stdout = "Status: active\n" if "status" in cmd else ""
        elif which == "firewalld":
            result.stdout = "running\n" if "--state" in cmd else ""
        elif which == "iptables":
            result.stdout = ""
        return result

    # `subprocess` is imported inside the function, so patch the module itself.
    with mock.patch.object(sys, "platform", platform), \
            mock.patch.object(subprocess, "run", side_effect=fake_run):
        server._ensure_network_access(*ports)
    return calls


class LinuxFirewallTests(unittest.TestCase):
    def test_the_function_takes_several_ports_not_one(self):
        import inspect
        params = list(inspect.signature(server._ensure_network_access).parameters.values())
        self.assertTrue(params, "the function has no parameters at all")
        self.assertTrue(all(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params),
                        "ports must be *ports; a single `port` parameter is the bug")

    def test_ufw_is_asked_for_every_port(self):
        calls = _run_ensure("linux", "ufw", 8000, 8001)
        # `_privileged` prefixes each command with pkexec, so match on the tail.
        allowed = [c for c in calls if "ufw" in c and "allow" in c]
        self.assertEqual([c[-1] for c in allowed], ["8000/tcp", "8001/tcp"], calls)

    def test_firewalld_is_asked_for_every_port(self):
        calls = _run_ensure("linux", "firewalld", 8000, 8001)
        opened = [c for c in calls if "--add-port" in c]
        self.assertEqual(len(opened), 2, calls)
        self.assertTrue(any("--reload" in c for c in calls), calls)

    def test_iptables_is_asked_for_every_port(self):
        calls = _run_ensure("linux", "iptables", 8000, 8001)
        opened = [c for c in calls if "--dport" in c]
        self.assertEqual(len(opened), 2, calls)

    def test_no_port_is_left_out_when_only_one_is_given(self):
        calls = _run_ensure("linux", "ufw", 8000)
        self.assertTrue(any("8000/tcp" in c for c in calls), calls)


if __name__ == "__main__":
    unittest.main()
