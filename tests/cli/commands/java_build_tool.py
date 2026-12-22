from functools import partial

from compare_commands import Case
from java_build_tool_shadow import CASES as MARKERS, fixture

CASES = [
    Case(" and ".join(markers) or "empty", ("--repo", "{repo}", "--format", "json"), partial(fixture, markers=markers))
    for markers in MARKERS
]
# One case for each difference of all commands that this command can show.
CASES += [
    Case(difference, args, partial(fixture, markers=("pom.xml",)), difference)
    for difference, args in (
        ("Usage errors", ("--unknown",)),
        ("Option abbreviations", ("--rep", "{repo}")),
        ("Option values that start with a hyphen", ("--repo", "-x")),
        ("The end-of-options marker", ("--repo", "{repo}", "--")),
    )
]
SHADOWS = ["tests/java_build_tool_shadow.py"]
