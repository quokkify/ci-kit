#!/usr/bin/env python3
"""Generate the self-contained PR contract workflow without importing the CLI."""

import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/pr-contract.yml"
TEMPLATE = ROOT / "scripts/pr_contract.yml.in"
MODULE = ROOT / "tools/ci_kit/pr_contract.py"
MARKER = "          @PR_CONTRACT@"


def render() -> bytes:
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count(MARKER) != 1:
        raise ValueError(f"{TEMPLATE.name} must contain one PR contract marker")
    source = MODULE.read_text(encoding="utf-8").rstrip("\n")
    return template.replace(MARKER, textwrap.indent(source, " " * 10)).encode("utf-8")


if __name__ == "__main__":
    WORKFLOW.write_bytes(render())
