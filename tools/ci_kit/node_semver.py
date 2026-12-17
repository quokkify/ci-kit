"""Evaluate npm-style devEngines ranges against an already parsed version."""

import operator
import re

OPS = {"": operator.eq, "=": operator.eq, "<": operator.lt, "<=": operator.le,
       ">": operator.gt, ">=": operator.ge}


def parse_version(raw: str) -> str | None:
    # node-semver's strict form accepts a leading v and trims the range.
    if len(raw) > 256:
        return None
    version, plus, build = raw.strip().removeprefix("v").partition("+")
    core, dash, pre = version.partition("-")
    parts = core.split(".")
    if len(parts) != 3 or any(not re.fullmatch(r"0|[1-9][0-9]*", p) or int(p) > 2**53 - 1 for p in parts):
        return None
    for marker, value in ((dash, pre), (plus, build)):
        if marker:
            for part in value.split("."):
                if not re.fullmatch(r"[a-zA-Z0-9-]+", part) or (marker == "-" and re.fullmatch(r"0[0-9]+", part)):
                    return None
    return version


def _key(version: str) -> tuple:
    core, _, pre = version.partition("-")
    # Numeric identifiers precede strings. A stable release sorts last.
    labels = tuple((0, int(x)) if x.isdigit() else (1, x) for x in pre.split("."))
    return tuple(map(int, core.split("."))), not pre, labels


def _bounds(token: str):
    match = re.fullmatch(r"([<>]=?|=|~>?|\^)?([v=]*)([0-9xX*.]+)([-+].*)?", token)
    if not match:
        raise ValueError
    op, prefix, core, suffix = match.groups("")
    parts = core.split(".")
    numbers = []
    if len(parts) > 3:
        raise ValueError
    for i, part in enumerate(parts):
        if part in ("*", "x", "X"):
            continue
        if not re.fullmatch(r"0|[1-9][0-9]*", part) or int(part) > 2**53 - 1:
            raise ValueError
        if len(numbers) == i:
            numbers.append(int(part))
    size = len(numbers)
    if suffix and size != 3:
        raise ValueError
    if not size:
        return [("<", _key("0.0.0"))] if op in ("<", ">") else []
    numbers += [0] * (3 - size)
    version = ".".join(map(str, numbers)) + suffix
    parsed = parse_version(version)
    if parsed is None:
        raise ValueError
    lower = _key(parsed)
    if size == 3 and op in OPS:
        # Only caret, tilde and partial ranges expand before strict comparison.
        # A full comparator accepts >=v9.0.0 but rejects >==9.0.0.
        if prefix not in ("", "v"):
            raise ValueError
        return [(op, lower)]
    pivot = size - 1
    if op == "^":
        pivot = next((i for i, n in enumerate(numbers) if n), pivot)
    elif op.startswith("~"):
        pivot = min(1, pivot)
    numbers[pivot] += 1
    numbers[pivot + 1:] = [0] * (2 - pivot)
    upper = _key(".".join(map(str, numbers)))
    if op in ("<", ">="):
        return [(op, lower)]
    if op in (">", "<="):
        return [(">=" if op == ">" else "<", upper)]
    return [(">=", lower), ("<", upper)]


def satisfies(version: str | None, constraint: str) -> bool:
    """Return membership, raising ValueError for an invalid range."""
    current = _key(version) if version else None
    matched = False
    for clause in constraint.split("||"):
        clause = re.sub(r"^(\S+)\s+-\s+(\S+)$", r">=\1 <=\2", clause.strip())
        # Trim only the operator's gap. Consume the attached prefix so the
        # equals sign in "< = 9" cannot start a second substitution.
        joined = re.sub(r"(?<!\S)(~>?=?|\^=?|[<>]=?|=)\s+([v=]*)", r"\1\2", clause)
        bounds = [bound for token in joined.split() for bound in _bounds(token)]
        if current and all(OPS[op](current, target) for op, target in bounds):
            # A prerelease needs an explicit comparator on the same core.
            if current[1] or any(not t[1] and t[0] == current[0] for _, t in bounds):
                matched = True
    return matched
