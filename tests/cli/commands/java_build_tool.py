from functools import partial

from compare_commands import Case
from java_build_tool_shadow import CASES as MARKERS, fixture

CASES = [
    Case(" and ".join(markers) or "empty", ("--repo", "{repo}", "--format", "json"), partial(fixture, markers=markers))
    for markers in MARKERS
]
SHADOWS = ["tests/java_build_tool_shadow.py"]
