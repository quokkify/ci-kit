"""Preview build-tool: auto from java-ci.yml without executing a wrapper."""

import os
from pathlib import Path


def detect(repo: Path) -> str | None:
    if (os.access(repo / "gradlew", os.X_OK)
            or (repo / "build.gradle").is_file()
            or (repo / "build.gradle.kts").is_file()):
        return "gradle"
    if (repo / "pom.xml").is_file():
        return "maven"
    return None
