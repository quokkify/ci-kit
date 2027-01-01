"""Compare the generated PR contract step with the inline Python that it replaced.

Run after a build with python tests/cli/pr_contract_equivalence.py [--node PATH] [--base REVISION], in a
checkout with the baseline commit in its history. It runs both scripts as the runner does, each from a
temporary file, and compares the exit code, stdout, stderr, GITHUB_OUTPUT and GITHUB_STEP_SUMMARY.

One difference is left out of the corpus, because it depends on the two interpreters: an invalid title is
quoted in a message, and a character added to Unicode after the version of the Python on the runner (15.0
for 3.12) is printed there as an escape, while a newer Node.js prints the character. The verdict is the same.

The unit test in this file needs only the build:
python -m unittest discover -s tests/cli -p pr_contract_equivalence.py
"""

import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests/cli")]

from commands.pr_contract import PAYLOADS, SHADOWED, generated  # noqa: E402
from test_pr_contract import MIGRATION, NOTE, event, notes  # noqa: E402

BASE = "3cd788b98e8c4ebd5ed7f93806aad6ee699c264c"
WORKFLOW = ".github/workflows/pr-contract.yml"
SEED = 20261222
COUNT = 1500
# Every message of check() has to show up in the reference output, or the comparison proves nothing about it.
MESSAGES = (
    "title=PR contract::Skipped: bot pull request", "title=PR title::", "title=Release note missing::",
    "title=Release note suggested::", "title=Migration missing::", "title=Long title::",
    "title=Technical title::", "title=Long release note::", "`## Release note` contains",
    "`## Migration` contains", "`## Usage example` contains", "<details>/<summary> markup",
    "an HTML comment without its closing -->", "a heading or --- / === line", "::error title=",
)

# Pieces of titles and bodies that try to leave their place in an annotation or in the Markdown summary.
ATOMS = (
    "::error::", "::add-mask::x", "##[error]", "%", "%0A", "%25", "%0D", "\n", "\r", "\r\n", "`", "```", "~~~~",
    "<!--", "-->", "<details>", "</summary>", "<img src=x>", "[a](b)", "**", "|", "\\", "'", '"', "${{ x }}",
    "#", "## ", "---", "===", "- ", "1. ", "    ", "\t", " ", "\u00a0", "\u2028", "\u2029", "\u0085", "\x00",
    "\x0b", "\x0c", "\x1b[31m", "\x1c", "\x7f", "\ud800", "\udfff", "\ud83d\ude80", "\ufeff", "\u200b",
    "\u202e", "\ue000", "\u0301", "é", "ß", "ſ", "İ", "ı", "ﬁ", "長", "🚀", "\U000e0001", "\U0010ffff",
    "a_b", "aB", "x.py", "f()", "word ", "Release note", "Release notes", "Highlight", "Migration",
    "Usage example", "Breaking change",
)
HEADS = ("feat(a): ", "fix(a): ", "perf(a)!: ", "chore(a): ", "fix(a)!: ", "feat(): ", "nope(a): ", "")


def atoms(rng, limit):
    return "".join(rng.choices(ATOMS, k=rng.randrange(limit)))


def hostile():
    rng = random.Random(SEED)
    for number in range(COUNT):
        sections = [
            f"## {rng.choice(('Release note', 'Migration', 'Usage example', atoms(rng, 3)))}\n{atoms(rng, 14)}"
            for _ in range(rng.randrange(4))
        ]
        title = rng.choice(HEADS) + atoms(rng, 8)
        labels = (atoms(rng, 3),) if number % 7 == 0 else ()
        login, kind = (atoms(rng, 6).replace("\ud800", "").replace("\udfff", "") + "[bot]", "Bot") \
            if number % 11 == 0 else (atoms(rng, 3), "User")
        yield event(title, "\n".join([atoms(rng, 6), *sections]), labels=labels, login=login, user_type=kind)


def pull_request(**fields):
    return {"pull_request": {"title": "feat(core)!: x", **fields}}


EDGES = [
    event("::error::%0A`<!--\ud800\u2028" * 40, "## Release note\n::error::%0A`<!--\udfff\u2028" * 40),
    event("fix(core): " + "a." * 2000 + "x " + "é_" * 1000, "## Release note\n" + "word " * 13000),
    event("feat(core): " + "`" * 5000, "## Usage example\n" + "`" * 5000 + "\n" + "<!--" * 2000),
    event("feat(core): x", "## a" + " " * 5000 + "b\n## Release note\n" + " \n" * 5000 + "x"),
    event("feat(core): x", "## Release note\nx" * 3000),
    pull_request(), pull_request(body=None), pull_request(body=""), pull_request(body=0),
    pull_request(body=7), pull_request(body=True), pull_request(body=["## Release note", "x"]),
    pull_request(body={"a": "\n## Release note\nx"}),
    *(pull_request(labels=labels) for labels in (
        None, False, "release-notes: internal", {"release-notes: internal": 1},
        [None, 1, True, "release-notes: internal", ["x"], {}, {"name": None}, {"name": 1}],
        [{"name": ["release-notes: internal"]}], [{"name": {"a": 1}}], [{"name": "release-notes: internal\n"}],
    )),
    *(pull_request(user=user) for user in (None, False, 0, "", [], {}, {"login": None}, {"type": "Bot", "login": 0})),
    pull_request(title=None), pull_request(title=0), pull_request(title=""), pull_request(title=[]),
    *({"pull_request": value} for value in (None, False, 0, "", [], {})),
    {}, {"ref": "refs/heads/main"},
]


def saved_payloads():
    """The corpus of the CLI comparison (fixtures and #702's generator), then the edges and the hostile events."""
    known = {"title that is not text", "array event", "user that is not an object"}
    yield from SHADOWED
    yield from (payload for name, payload in PAYLOADS.items() if name not in known)
    yield from generated()
    yield from EDGES
    yield from hostile()


def encode(payload):
    if isinstance(payload, bytes):
        return payload
    try:
        return json.dumps(payload, ensure_ascii=False).encode()
    except UnicodeEncodeError:
        return json.dumps(payload).encode()


VALID = encode(event("chore(core): x"))
# Environments that a consumer does not produce today, in which both scripts still have to agree.
ENVIRONMENTS = [
    {"ENFORCE": None}, {"ENFORCE": ""}, {"ENFORCE": "TRUE"}, {"ENFORCE": "1"},
    {"GITHUB_STEP_SUMMARY": None}, {"GITHUB_STEP_SUMMARY": ""}, {"summary": b"earlier step\n"},
]
# Events that GitHub does not send. The scripts differ on them, and each result of the new one is fixed here:
# the exit codes with enforce false and true, and whether it reports a crash instead of a verdict.
CRASH = ((1, 1), True)
KNOWN = {
    "no event file": (None, CRASH),
    "invalid JSON": (b"{::error::private", CRASH),
    "byte order mark": (b"\xef\xbb\xbf" + VALID, CRASH),
    "invalid UTF-8": (b'{"pull_request":{"title":"\xff"}}', CRASH),
    "UTF-16": (VALID.decode().encode("utf-16"), CRASH),
    "NaN": (VALID[:-1] + b',"number":NaN}', CRASH),
    "very long integer": (VALID[:-1] + b',"number":' + b"1" * 5000 + b"}", ((0, 0), False)),
    "array event": ([], ((0, 1), False)),
    "number event": (1, ((0, 1), False)),
    "pull request that is a list": ({"pull_request": ["x"]}, ((0, 1), False)),
    "user that is a list": ({"pull_request": {"title": "chore(core): x", "user": ["x"]}}, ((0, 0), False)),
    "labels that are a number": ({"pull_request": {"title": "chore(core): x", "labels": 1}}, ((0, 0), False)),
    "title that is a number": ({"pull_request": {"title": 1}}, ((0, 1), False)),
    "login that is a number": (
        {"pull_request": {"title": "x", "user": {"type": "Bot", "login": 1}}}, ((0, 0), False)),
    "lone surrogate in a bot login": (event("x", login="\ud800", user_type="Bot"), ((0, 0), False)),
    "surrogate pair split by a comment": (
        event("chore(core): x", "## Release note\n" + "\ud83d<!---->\ude80" * 160), ((0, 0), False)),
}


def run(command, script, content, settings):
    with tempfile.TemporaryDirectory(prefix="pr-contract-") as directory:
        root = Path(directory)
        # The runner gives a `node {0}` script no file extension.
        path, step, output, summary = (root / name for name in ("event.json", "step", "output", "summary"))
        step.write_text(script, encoding="utf-8")
        if content is not None:
            path.write_bytes(content)
        env = {"GITHUB_EVENT_PATH": str(path), "GITHUB_OUTPUT": str(output),
               "GITHUB_STEP_SUMMARY": str(summary), **settings}
        if "summary" in env:
            summary.write_bytes(env.pop("summary"))
        env = {key: value for key, value in env.items() if value is not None}
        result = subprocess.run([*command, str(step)], cwd=root, env=env, capture_output=True, timeout=60)
        return {
            "exit": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            "GITHUB_OUTPUT": output.read_bytes() if output.exists() else None,
            "GITHUB_STEP_SUMMARY": summary.read_bytes() if summary.exists() else None,
        }


def script_of(data):
    return yaml.safe_load(data)["jobs"]["contract"]["steps"][0]["run"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--node", default=shutil.which("node"))
    args = parser.parse_args()
    reference = script_of(subprocess.check_output(["git", "show", f"{args.base}:{WORKFLOW}"], cwd=ROOT))
    candidate = script_of((ROOT / WORKFLOW).read_bytes())
    scripts = (([sys.executable, "-I"], reference), ([args.node], candidate))

    def both(content, settings):
        return [run(command, script, content, settings) for command, script in scripts]

    def compare(case):
        number, content, settings = case
        before, after = both(content, settings)
        differences = [key for key in before if before[key] != after[key]]
        if before["exit"] not in (0, 1) or before["stderr"]:
            differences.append("invalid reference")
        # Never echo annotations, summaries or PR content: they are workflow commands.
        failure = f"case {number}, {settings}: {', '.join(differences)}" if differences else None
        return failure, before["stdout"].decode(errors="replace")

    def check_known(item):
        (name, (payload, (codes, crashes))), enforce = item
        content = None if payload is None else encode(payload)
        before, after = both(content, {"ENFORCE": str(enforce).lower()})
        problems = []
        if before == after:
            problems.append("no longer differs")
        if after["exit"] != codes[enforce]:
            problems.append(f"exit {after['exit']}")
        stderr = after["stderr"]
        if crashes and not (stderr.startswith(b"PR contract: cannot check the event") and stderr.count(b"\n") == 1
                            and b"private" not in stderr and not after["stdout"]):
            problems.append("unexpected crash report")
        if not crashes and stderr:
            problems.append("stderr")
        return f"{name}, enforce={enforce}: {', '.join(problems)}" if problems else None

    saved = [encode(payload) for payload in saved_payloads()]
    cases = [(number, content, {"ENFORCE": enforce})
             for number, content in enumerate(saved, 1) for enforce in ("false", "true")]
    failing = encode(event("feat(api)!: drop file.py"))
    cases += [(f"environment {number}", failing, {"ENFORCE": "true", **settings})
              for number, settings in enumerate(ENVIRONMENTS, 1)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(compare, cases))
        known = list(pool.map(check_known, [(item, enforce) for item in KNOWN.items() for enforce in (False, True)]))
    failures = [failure for failure, _ in results if failure]
    output = "".join(stdout for _, stdout in results)
    failures += [f"message not covered: {message}" for message in MESSAGES if message not in output]
    version = subprocess.check_output([args.node, "--version"], text=True).strip()
    print(f"node={version} seed={SEED} events={len(saved)} comparisons={len(cases)} differences={len(failures)}")
    failures += [failure for failure in known if failure]
    print(f"known differences checked={len(known)} unexpected={len([item for item in known if item])}")
    for item in failures[:20]:
        print(item)
    return int(bool(failures))


class SectionParserTests(TestCase):
    def test_section_parser_matches_the_release_notes_helper(self):
        corpus = [
            NOTE + MIGRATION,
            "## Release note\n<!-- only a comment -->\n## Migration\nStep.\n",
            "## Usage example\n````md\n```java\n## Migration\n```\n````\n## Migration\nApply.\n",
            "## Highlight\nLegacy.\n## Breaking changes\nOld alias.\n## Checklist\n- [ ] x\n",
            "## Release note\nfirst\n## Release note\nduplicate\n",
            "## Release notes\nLegacy plural.\n## Release note\nCurrent.\n",
            "## Highlight\nLegacy.\n## Release notes\nLegacy plural.\n",
            "## Description\nReviewer only.\n",
        ]
        module = (ROOT / "plugins/builtin/decisions/dist/pr-contract.js").as_uri()
        program = (f"import {{ sections }} from {json.dumps(module)};\n"
                   "import { readFileSync } from 'node:fs';\n"
                   "const bodies = JSON.parse(readFileSync(0, 'utf8'));\n"
                   "console.log(JSON.stringify(bodies.map(body => [...sections(body).keys()])));")
        output = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", program],
            input=json.dumps(corpus), capture_output=True, text=True, check=True, timeout=30,
        ).stdout
        for body, keys in zip(corpus, json.loads(output), strict=True):
            with self.subTest(body=body[:30]):
                helper = notes.extract_rich_sections(body)
                published = {
                    "release note" if key == "highlight" else key: notes._neutralize(value)
                    for key, value in helper.items()
                    if notes._neutralize(value)
                }
                if "highlight" in helper and "release note" in helper:
                    published["release note"] = notes._neutralize(helper["release note"])
                self.assertEqual(set(keys), set(published))


if __name__ == "__main__":
    sys.exit(main())
