"""GitHub Actions workflow-command escaping, shared by the CLI and the release commands."""
from __future__ import annotations

import os


def escape_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_property(value: str) -> str:
    return escape_data(value).replace(":", "%3A").replace(",", "%2C")


def annotations() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"
