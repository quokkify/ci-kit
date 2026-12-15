from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Text that names a path, flag or helper removed in ci-kit 5.0.0, with the reason it is gone.
FORBIDDEN: dict[str, str] = {
    "derive_release_answers": "migration derivation removed in 5.0.0",
    "close_release_please": "flag removed in 5.0.0",
    "settings_from": "rollback removed in 5.0.0",
    "_merge_dev": "rollback removed in 5.0.0",
    ".github/scripts/enrich_release_notes.py": "consumer helper removed in 5.0.0",
    "enrichment-script": "Release Please input",
    "release-please.yml": "reusable workflow removed in 5.0.0",
    "release_please_17_": "Node harnesses removed in 5.0.0",
    "release-single.yml": "example removed",
    "release-components.yml": "example removed",
    "release-please-components-config": "example removed",
    "release-please-components-manifest": "example removed",
    "prepare_release_enrichment": "renderer mode removed",
    "sync_component_releases": "renderer mode removed",
    "parse_release_please_notes": "renderer path removed",
    "--close-release-please": "flag removed in 5.0.0",
    "--settings-from": "flag removed in 5.0.0",
    "autorelease: pending": "Release Please label",
}

# History, the frozen goldens of the branch flow and this file itself may still name what was removed.
EXEMPT = (
    "docs/superpowers/",
    "CHANGELOG.md",
    "tests/fixtures/release-history/",
    "tests/fixtures/release-notes-replay/",
    "tests/fixtures/release-version-files/",
    "tests/test_v5_cleanup.py",
    "tests/deletion_only.py",
    "tests/test_deletion_only.py",
    "tests/test_v5_upgrade.py",
    # Its test name records which release-please version the frozen oracle came from.
    "tests/test_release_parity.py",
    # Asserts that the renderer no longer defines the removed names.
    "tests/test_enrich_release_notes.py",
    # Asserts that the removed migration flags are refused.
    "tests/test_migrate_release_flow.py",
)


def tracked_files() -> list[str]:
    result = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True, text=True)
    return [path for path in result.stdout.split("\0") if path]


class V5CleanupTests(unittest.TestCase):
    def test_no_reference_to_removed_release_please_paths(self) -> None:
        found: list[str] = []
        for path in tracked_files():
            if path.startswith(EXEMPT):
                continue
            file = ROOT / path
            if not file.is_file():
                continue
            try:
                text = file.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                for forbidden, reason in FORBIDDEN.items():
                    if forbidden in line:
                        found.append(f"{path}:{number}: {forbidden} ({reason})")
        self.assertEqual(found, [], "\n".join(found))


if __name__ == "__main__":
    unittest.main()
