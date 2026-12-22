import json
import random
from functools import partial

from compare_commands import Case
from test_pr_contract import PrContractTests, event

# The generator of tests/pr_contract_equivalence.py on the feat/pr-contract-generation branch.
SEED = 20261217
COUNT = 1024


def generated():
    rng = random.Random(SEED)
    titles = (
        "feat(api)!: remove v1", "feat(core): café 🚀", "fix(工具): " + "長" * 100,
        "bad %0A::warning::x\r\n::error::y", "perf(core): speed up parse_args()",
        "fix: missing scope", "refactor(api): change file.py", "docs(i18n): naïve пример",
    )
    fragments = (
        "## Release note\nПривет 🌍", "## Release note\n<!-- hidden -->",
        "## Migration\n1. Update.", "## Highlight\n<details><summary>More</summary></details>",
        "## Usage example\n```md\n## Release note\nignored\n```",
        "~~~\n## Migration\n~~~", "## Release note\nA\n## Release note\nB",
        "## Breaking changes\n<!-- unfinished", "## Release notes\n" + "é" * 301,
        "## Release note\n### Heading\n%\r\n::warning::", "## Usage example\n---",
    )
    for number in range(COUNT):
        sep = rng.choice(("\n", "\r\n", "\r"))
        body = "\n".join(rng.choices(fragments, k=rng.randrange(5))).replace("\n", sep)
        label = rng.choice(("", "", "release-notes: title-only", "release-notes: internal", "release-notes: other"))
        login, kind = rng.choice((("human", "User"),) * 6 + (("app[bot]", "User"), ("app%\r\n::error::", "Bot")))
        yield event(f"{rng.choice(titles)} #{number}", body, labels=(label,) if label else (),
                    login=login, user_type=kind)


def write(content, repo):
    if content is not None:
        (repo / "event.json").write_bytes(content)


def case(name, content, *options, difference="", path="{repo}/event.json"):
    args = ("--event", path, "--format", "json", *options)
    return Case(name, args, partial(write, content), difference)


def both_modes(name, payload):
    content = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
    return [case(f"{name}, warn", content), case(f"{name}, enforce", content, "--enforce")]


def pull_request(**fields):
    return {"pull_request": {"title": "chore(core): x", **fields}}


NOTE = "## Release note\n\nUsers get x.\n\n"
SHADOWED = [payload for payload, _ in PrContractTests.contract_cases().values()]
SHADOWED += [*PrContractTests.bot_cases(), event("feat: missing scope", branch="renovate/x")]

PAYLOADS = {
    "missing title": {"pull_request": {}},
    "title that is not text": {"pull_request": {"title": 1}},
    "empty title": event(""),
    "no pull request": {},
    "array event": [],
    "labels as an empty object": pull_request(labels={}),
    "labels as an object": pull_request(labels={"a": 1}),
    "labels and user empty": pull_request(labels="", user=0),
    "labels that are not objects": pull_request(labels=["release-notes: internal", None, {"name": 1}]),
    "user that is not an object": pull_request(user=["x"]),
    "user without a login": pull_request(user={"type": "Bot"}),
    "login that is not text": pull_request(user={"login": ["a[bot]"]}),
    "body that is not text": event("feat(core): x", ["## Release note", "x"]),
    "null body": pull_request(body=None),
    "title of 72 characters with emoji": event("chore(core): " + "🚀" * 59),
    "title of 73 characters with emoji": event("chore(core): " + "🚀" * 60),
    "release note of 200 emoji": event("feat(core): x", "## Release note\n" + "🚀" * 200),
    "release note of 301 emoji": event("feat(core): x", "## Release note\n" + "🚀" * 301),
    "heading after U+2028": event("feat(core): x", NOTE + "## Usage example\ntext\u2028# heading"),
    "list item after U+2028": event("feat(core): x", "## Release note\ntext\u2028- item"),
    "rule after U+2028": event("feat(core): x", NOTE + "## Usage example\ntext\u2028---"),
    "long s in markup": event("feat(core): x", "## Release note\n<detailſ>"),
    "dotted and dotless i in markup": event("feat(core): x", "## Release note\n<DETAİLS>\n## Migration\n<detaıls>"),
    "long s in headings": event("feat(core)!: x", "## Releaſe noteſ\nNew.\n## Migration\nStep."),
    "Python whitespace": event("\u001cfeat(core):\u0085add\u3000x\u001f", "##\tRelease note\u0085\n\u001cNew.\u001f"),
    "byte order mark character in the title": event("\ufeffchore(core): x"),
    "fence after Python whitespace": event("feat(core): x", "\u0085```\n## Release note\nx\n```"),
    "non-ASCII word characters": event("chore(core): call функция()"),
    "no boundary inside a non-ASCII word": event("chore(core): fixédFooBar and ёsnake_case"),
    "letter after an extension": event("chore(core): open file.pyé"),
    "file name after a hyphen": event("chore(core): open -.py and é.py"),
    "non-ASCII digits in a list": event("feat(core): x", "## Release note\n\u0663. item"),
    "lone surrogate": b'{"pull_request":{"title":"chore(core): \\ud800"}}',
}
CASES = [item for number, payload in enumerate(SHADOWED, 1) for item in both_modes(f"shadow {number}", payload)]
CASES += [item for name, payload in PAYLOADS.items() for item in both_modes(name, payload)]
# One mode for each generated event, in turn: the mode only renames the severity of errors and sets the exit code,
# and both modes for all of them take the CI runner more than a minute.
CASES += [both_modes(f"generated {number}", payload)[number % 2] for number, payload in enumerate(generated(), 1)]

VALID = json.dumps(event("chore(core): x")).encode()
CASES += [
    case("missing file", None),
    case("directory", None, path="{repo}"),
    case("empty path", VALID, path=""),
    case("invalid JSON", b"{"),
    case("byte order mark", b"\xef\xbb\xbf" + VALID),
    case("invalid UTF-8", b'{"pull_request":{"title":"\xff"}}'),
    case("UTF-16", VALID.decode().encode("utf-16")),
    case("raw carriage returns between tokens", VALID.replace(b" ", b"\r\n")),
    case("event given twice", VALID, "--event", "{repo}/event.json"),
    case("enforce with a value", VALID, "--enforce=true", difference="Usage errors"),
    case("no event option", VALID, path="--enforce", difference="Usage errors"),
    case("abbreviation", VALID, "--enf", difference="Option abbreviations"),
    case("hyphen value", VALID, difference="Option values that start with a hyphen", path="-x"),
    case("end of options", VALID, "--", difference="The end-of-options marker"),
    case("NaN", VALID[:-1] + b',"number":NaN}', difference="NaN and Infinity"),
    case("very long integer", VALID[:-1] + b',"number":' + b"1" * 5000 + b"}", difference="Very long integers"),
    case("trailing slash", VALID, difference="A trailing slash on the event path", path="{repo}/event.json/"),
    case("trailing slash and dot", VALID, difference="A trailing slash on the event path",
         path="{repo}/event.json/."),
    case("surrogate pair split by a comment",
         json.dumps(event("chore(core): x", "## Release note\n" + "\ud83d<!---->\ude80" * 160)).encode(),
         difference="A surrogate pair split by a comment"),
]
SHADOWS = ["tests/pr_contract_shadow.py"]
