"""Integration controls for the advisory shadow. Run explicitly with Docker."""

import io
import unittest
from contextlib import redirect_stdout

import node_package_manager_shadow as shadow


class ActionControls(unittest.TestCase):
    def check_change(self, name, step, original, changed):
        case = next(case for case in shadow.CASES if case.name == name)
        scripts = shadow.fragments()
        self.assertEqual(shadow.compare([case], scripts), [])
        action = scripts["action-" + step]
        self.assertEqual(action["run"].count(original), 1)
        action["run"] = action["run"].replace(original, changed)
        with redirect_stdout(io.StringIO()) as output:
            shadow.main([case], scripts)
        self.assertEqual(output.getvalue(), shadow.WARNING.format(case=f"{name} (action)") + "\n")

    def test_disabled_pin_check(self):
        self.check_change("pnpm foreign pin", "prepare", "throw new Error(", "void (")

    def test_extra_install_argument(self):
        command = "pnpm install --frozen-lockfile"
        self.check_change("pnpm lock", "install", command, command + " --extra")


if __name__ == "__main__":
    unittest.main()
