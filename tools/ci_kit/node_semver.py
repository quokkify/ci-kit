"""Evaluate npm-style devEngines ranges against an already parsed version."""

import operator
import re

OPS = {"": operator.eq, "=": operator.eq, "<": operator.lt, "<=": operator.le,
       ">": operator.gt, ">=": operator.ge}


# node-semver 7.8.6, classes/range.js: normalize whitespace, split on ||,
# strip builds, expand hyphens, trim tilde/caret gaps and split comparators.
# Token definitions come from internal/re.js (identical in 7.8.5 and 7.8.6).
# For comparator gaps we follow classes/range.js in 7.8.5: COMPARATORTRIM
# with $1$2$3, including LOOSEPLAIN even in strict mode. Corepack 0.37.0
# uses 7.8.6's internal/trim-comparator-whitespace.js for this step.
#
# The ISC License
#
# Copyright (c) Isaac Z. Schlueter and Contributors
#
# Permission to use, copy, modify, and/or distribute this software for any
# purpose with or without fee is hereby granted, provided that the above
# copyright notice and this permission notice appear in all copies.
#
# THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
# WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
# MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
# ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
# WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
# ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR
# IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

_SPACE = re.compile(r"[\t-\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+")
_NUMERIC = r"0|[1-9]\d*"
_NONNUMERIC = r"\d*[a-zA-Z-][a-zA-Z0-9-]*"
_PRE_ID = rf"(?:{_NONNUMERIC}|{_NUMERIC})"
_PRE_ID_LOOSE = rf"(?:{_NONNUMERIC}|\d+)"
_PRERELEASE = rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))"
_PRERELEASE_LOOSE = rf"(?:-?({_PRE_ID_LOOSE}(?:\.{_PRE_ID_LOOSE})*))"
_BUILD_ID = r"[a-zA-Z0-9-]+"
_BUILD = rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))"
_LOOSEPLAIN = rf"[v=\s]*(\d+)\.(\d+)\.(\d+){_PRERELEASE_LOOSE}?{_BUILD}?"
_GTLT = r"((?:<|>)?=?)"
_X = rf"{_NUMERIC}|x|X|\*"
_XRANGEPLAIN = rf"[v=\s]*({_X})(?:\.({_X})(?:\.({_X})(?:{_PRERELEASE})?{_BUILD}?)?)?"
_TOKEN = re.compile(rf"(~>?|\^|(?:<|>)?=?){_XRANGEPLAIN}", re.ASCII)
_WILDCARDS = (None, "x", "X", "*")
_HYPHENRANGE = re.compile(rf"^\s*({_XRANGEPLAIN})\s+-\s+({_XRANGEPLAIN})\s*$", re.ASCII)
_COMPARATORTRIM = rf"(\s*){_GTLT}\s*({_LOOSEPLAIN}|{_XRANGEPLAIN})"
# Skip a failed prefix in one pass instead of retrying at every v or =.
_TRIM_OR_SKIP = re.compile(rf"{_COMPARATORTRIM}|[v=\s]+", re.ASCII)
_TILDETRIM = re.compile(r"(\s*)(?:~>?)\s+", re.ASCII)
_CARETTRIM = re.compile(r"(\s*)(?:\^)\s+", re.ASCII)


def _hyphen_replace(match: re.Match) -> str:
    start, major, minor, patch, _, _, end, top, mid, last, pre, _ = match.groups()
    if major in _WILDCARDS:
        lower = ""
    elif minor in _WILDCARDS:
        lower = f">={major}.0.0"
    elif patch in _WILDCARDS:
        lower = f">={major}.{minor}.0"
    else:
        lower = f">={start}"

    if top in _WILDCARDS:
        upper = ""
    elif mid in _WILDCARDS:
        upper = f"<{int(top) + 1}.0.0-0"
    elif last in _WILDCARDS:
        upper = f"<{top}.{int(mid) + 1}.0-0"
    elif pre:
        upper = f"<={top}.{mid}.{last}-{pre}"
    else:
        upper = f"<={end}"
    return f"{lower} {upper}".strip()


def _comparators(clause: str) -> list[str]:
    clause = re.sub(_BUILD, "", clause.strip(" "))
    clause = _HYPHENRANGE.sub(_hyphen_replace, clause)
    clause = _TRIM_OR_SKIP.sub(lambda m: m[0] if m[1] is None else m[1] + m[2] + m[3], clause)
    clause = _TILDETRIM.sub(r"\1~", clause)
    clause = _CARETTRIM.sub(r"\1^", clause)
    return clause.split(" ") if clause else []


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
    match = _TOKEN.fullmatch(token)
    if not match:
        raise ValueError
    op, major, minor, patch, pre, _ = match.groups()
    # node-semver's replaceXRange checks invalidXRangeOrder after caret
    # and tilde expansion. An unexpanded invalid range fails strict parsing.
    if op in OPS and (
        (major in _WILDCARDS and minor not in _WILDCARDS)
        or (minor in _WILDCARDS and patch not in _WILDCARDS)
    ):
        raise ValueError
    numbers = []
    for part in (major, minor, patch):
        if part in _WILDCARDS:
            break
        numbers.append(int(part))
    size = len(numbers)
    if not size:
        return [("<", _key("0.0.0"))] if op in ("<", ">") else []
    numbers += [0] * (3 - size)
    if size == 3 and op in OPS:
        # Full comparators go through strict validation without expansion.
        version = token[len(op):]
    else:
        version = ".".join(map(str, numbers))
        if size == 3 and pre:
            version += "-" + pre
    parsed = parse_version(version)
    if parsed is None:
        raise ValueError
    lower = _key(parsed)
    if size == 3 and op in OPS:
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
    for clause in _SPACE.sub(" ", constraint).split("||"):
        bounds = [bound for token in _comparators(clause) for bound in _bounds(token)]
        if current and all(OPS[op](current, target) for op, target in bounds):
            # A prerelease needs an explicit comparator on the same core.
            if current[1] or any(not t[1] and t[0] == current[0] for _, t in bounds):
                matched = True
    return matched
