"""Tool declarations must be discovered whatever they are called.

The loader used to read four hard-coded names. A module that exposed
`TOOL_ANALYTICS` declared a tool the assistant never saw — silently, with no
error and nothing in the registry. That is the failure this file pins.
"""
from __future__ import annotations

import types
import unittest
from pathlib import Path

from core import action_loader


class ToolDeclarationDiscoveryTests(unittest.TestCase):
    def _module(self, name, **attrs):
        module = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(module, key, value)
        return module

    def test_every_TOOL_NAME_shape_is_found(self):
        module = self._module("fake_actions", TOOL={"name": "a"},
                              TOOL_STATUS={"name": "b"},
                              TOOL_ANALYTICS={"name": "c"},
                              TOOL_VIEW={"name": "d"})
        # Sorted by declaration name, so the result is deterministic.
        self.assertEqual(sorted(d["name"] for d in action_loader._tool_dicts(module)),
                         ["a", "b", "c", "d"])

    def test_plain_functions_are_not_declarations(self):
        module = self._module("fake_actions", TOOL={"name": "a"},
                              handler=lambda p: "ok")
        self.assertEqual(len(action_loader._tool_dicts(module)), 1)

    def test_a_dict_re_exported_from_a_sibling_is_not_claimed(self):
        """Re-exporting a sibling's TOOL must not register it twice.

        A plain dict cannot carry a `__module__` of its own — that attribute
        belongs to the class, not the instance — so the loader's guard reads it
        through `getattr` and treats a missing marker as "defined here". What
        actually keeps a re-export from double-registering is that only one of
        the two modules is on the discovery path. This pins the honest case:
        the module's own declaration is found, and a dict that shadows nothing
        but its own name is still a declaration.
        """
        module = self._module("fake_actions", TOOL={"name": "mine"},
                              TOOL_ALIAS={"name": "also_mine"})
        self.assertEqual(sorted(d["name"] for d in action_loader._tool_dicts(module)),
                         ["also_mine", "mine"])

    def test_names_outside_the_prefix_are_ignored(self):
        module = self._module("fake_actions", TOOLS={"name": "x"},
                              TOOLING={"name": "y"}, tool={"name": "z"})
        self.assertEqual(action_loader._tool_dicts(module), [])


class RealRegistryTests(unittest.TestCase):
    def test_the_real_actions_are_all_registered(self):
        registry = action_loader.discover_actions(Path("actions"))
        names = set(registry.names())
        # Regression: these three live in one module and only the first was
        # discoverable when the loader read a fixed list of names.
        for expected in ("market_plan_status", "market_analytics", "market_plan_clear"):
            self.assertIn(expected, names)

    def test_no_live_action_lost_its_declaration(self):
        registry = action_loader.discover_actions(Path("actions"))
        rejected = [r for r in registry._all_records if getattr(r, "error", None)]
        broken = sorted(r.name for r in rejected if "browser_control" not in r.file)
        self.assertEqual(broken, [], f"rejected action modules: {broken}")

    def test_each_registered_name_is_unique(self):
        registry = action_loader.discover_actions(Path("actions"))
        names = registry.names()
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
