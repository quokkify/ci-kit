# The events of tests/cli/pr_contract_equivalence.py. The Python command is gone, so there are no CASES.
import random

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
SHADOWS = []
