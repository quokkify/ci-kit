"""Git checkouts for `codeql-languages`. Its YAML shadow runs in the consumers' workflow, so there is none here."""

import os
import subprocess
import sys
from functools import partial
from pathlib import Path

from compare_commands import ROOT, Case

sys.path.append(str(ROOT / "tools"))
from ci_kit.codeql import CODEQL_LANGUAGES, SOURCE_SUFFIXES

ALL = ("python", "node", "java")
# Fixed, so that every run builds the same commits whatever the user's git configuration says.
ENV = {
    **{name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
}


def git(repo: Path, *args: str, stdin: bytes | None = None) -> str:
    command = ["git", "-c", f"core.excludesFile={os.devnull}", "-c", f"core.attributesFile={os.devnull}", *args]
    return subprocess.run(command, cwd=repo, env=ENV, input=stdin, check=True, capture_output=True).stdout.decode().strip()


def write(repo: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(content, encoding="utf-8")


def declared(modules) -> dict[str, str]:
    return {name: "schema_version: 1\n" for module in ("core", *modules)
            for name in (f".copier-answers.{module}.yml", f".ci/modules/{module}.yml")}


def index(repo: Path, entries: list[tuple[str, str, bytes]]) -> None:
    """Add entries that need no file on disk: any name, mode or object ID."""
    records = b"".join(f"{mode} {oid}\t".encode() + name + b"\0" for mode, oid, name in entries)
    git(repo, "update-index", "-z", "--index-info", stdin=records)


def blob(repo: Path, content: bytes) -> str:
    return git(repo, "hash-object", "-w", "--stdin", stdin=content)


def checkout(repo: Path, *, base=ALL, head=(), base_files=None, files=None, entries=()) -> dict[str, str]:
    """A pull request head whose base commit, returned as {base}, declares other modules."""
    git(repo, "init", "-q", "-b", "main")
    write(repo, {**declared(base), **(base_files or {})})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    sha = git(repo, "rev-parse", "HEAD")
    git(repo, "rm", "-rq", ".")
    write(repo, {**declared(head), **(files or {})})
    git(repo, "add", "-A")
    index(repo, [(mode, blob(repo, content), name) for mode, name, content in entries])
    git(repo, "commit", "-q", "--allow-empty", "-m", "head")
    write(repo, {"untracked.py": "ignored"})
    return {"base": sha}


def broken(repo: Path, declaration: str) -> dict[str, str]:
    values = checkout(repo, head=("java",), files={"keep.py": ""})
    write(repo, {".ci/modules/java.yml": declaration})
    git(repo, "add", ".ci/modules/java.yml")
    return values


def large(repo: Path) -> dict[str, str]:
    values = checkout(repo, base=("python",), files={"job": "#!/bin/python\n" + "#" * (2 << 20)})
    oid = blob(repo, b"")
    index(repo, [("100644", oid, f"generated/{'x' * 40}-{number}.txt".encode()) for number in range(12000)])
    return values


def missing_object(repo: Path) -> dict[str, str]:
    values = checkout(repo, base=("python",))
    index(repo, [("100644", "1" * 40, b"job")])
    return values


def unfetched_object(repo: Path) -> dict[str, str]:
    """A partial clone that lacks the object of a script, which its promisor remote has."""
    values = checkout(repo, base=("python",), files={"job": "#!/usr/bin/env python3\n"})
    git(repo, "clone", "-q", "--bare", "--no-hardlinks", ".", "promisor.git")
    for key in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):
        git(repo / "promisor.git", "config", key, "true")
    git(repo, "remote", "add", "origin", (repo / "promisor.git").as_uri())
    git(repo, "config", "remote.origin.promisor", "true")
    git(repo, "config", "extensions.partialClone", "origin")
    oid = git(repo, "rev-parse", "HEAD:job")
    (repo / ".git/objects" / oid[:2] / oid[2:]).unlink()
    return values


def looped_modules(repo: Path) -> None:
    """A link to itself cannot be read by anyone, so this holds for root too."""
    (repo / ".ci").mkdir()
    (repo / ".ci/modules").symlink_to("modules")


def plain(repo: Path, files: dict[str, str]) -> None:
    write(repo, files)


def linked(repo: Path) -> None:
    """`link/..` is `real` on disk, and the repository itself if collapsed as text."""
    write(repo, {**{f"real/{name}": text for name, text in declared(("python",)).items()}, **declared(("java",))})
    (repo / "real/inner").mkdir()
    (repo / "link").symlink_to("real/inner")


REPO = ("--repo", "{repo}")
BASE = (*REPO, "--base", "{base}")


def removed(name: str, **state) -> Case:
    return Case(name, BASE, partial(checkout, **state))


def script(name: str, line: str, path: str = "bin/job") -> Case:
    return removed(name, files={path: line})


CASES = [
    removed("removed modules with web and Java files", files={"web.ts": "", "Main.java": ""}),
    removed("documents only", files={"docs.md": ""}),
    removed("suffixes in capitals", files={"A.PY": "", "b.Vue": ""}),
    removed("Kelvin sign in a suffix", files={"page.nj\u212a": ""}),
    removed("suffix that is the whole name", files={".java": ""}),
    script("Python script", "#!/usr/bin/env python3\n"),
    script("Node script", "#!/usr/bin/env node\n"),
    script("nodejs script", "#!/usr/bin/nodejs\n"),
    script("bun script", "#!/usr/bin/env bun"),
    script("tsx script", "#!/usr/bin/env tsx\n"),
    script("not a whole word", "#!/usr/bin/pythonic-nodes\n"),
    script("shebang on the second line", "\n#!/usr/bin/env python\n"),
    script("no shebang", "python node\n"),
    script("script named ..job", "#!/usr/bin/env python3\n", "..job"),
    script("script named .job", "#!/usr/bin/env python3\n", ".job"),
    script("name with an extension after dots", "#!/usr/bin/env python3\n", "...job.txt"),
    script("name that ends with a dot", "#!/usr/bin/env python3\n", "job."),
    removed("names that are not UTF-8", entries=[
        ("100644", b"bin/\xff", b"#!/usr/bin/env python\n"), ("100644", b"\xff\xfe.java", b""),
    ]),
    removed("symlink and executable entries", entries=[
        ("120000", b"job", b"#!/usr/bin/env python\n"), ("100755", b"tool", b"#!/usr/bin/env node\n"),
    ]),
    Case("submodule named like source", BASE, lambda repo: (
        values := checkout(repo), index(repo, [("160000", values["base"], b"lib.py")]))[0]),
    removed("unsupported module", base=("rust",), head=("go",), files={"main.py": "", "main.rs": ""}),
    removed("modules that stay", head=ALL),
    removed("base without modules", base=(), head=("node",)),
    removed("base declarations that are directories", base=(), base_files={
        ".copier-answers.python.yml/keep": "", ".ci/modules/java.yml/keep": "",
    }, files={"a.py": "", "A.java": ""}),
    Case("head declarations that are directories", REPO, partial(plain, files={
        ".copier-answers.python.yml/keep": "", ".ci/modules/java.yml/keep": "",
    })),
    Case("subdirectory of a checkout", ("--repo", "{repo}/sub", "--base", "{base}"), partial(
        checkout, base=(), base_files={f"sub/{name}": text for name, text in declared(ALL).items()},
        files={"sub/a.py": "", "Outside.java": ""})),
    *[Case(f"broken declaration {declaration!r} {label}", args, partial(broken, declaration=declaration))
      for declaration in ("[", "schema_version: 999\n") for label, args in (("alone", REPO), ("with a base", BASE))],
    Case("git output over 1 MB", BASE, large),
    Case("no base", REPO, partial(checkout, head=("node",))),
    Case("no git repository and no base", REPO, partial(plain, files=declared(ALL))),
    Case("no git repository with a base", (*REPO, "--base", "a" * 40), partial(plain, files=declared(ALL))),
    Case("default repository", (), partial(plain, files={})),
    Case("empty repository option", ("--repo", ""), partial(plain, files={})),
    Case("missing checkout", ("--repo", "{repo}/missing"), partial(plain, files={})),
    Case("checkout that is a file", ("--repo", "{repo}/file"), partial(plain, files={"file": ""})),
    *[Case(f"base {name}", (*REPO, "--base", value), checkout) for name, value in (
        ("empty", ""), ("missing", "a" * 40), ("of 64 digits", "a" * 64), ("too short", "a" * 39),
        ("in capitals", "A" * 40), ("by name", "HEAD"), ("with a newline", "a" * 40 + "\n"),
    )],
    *[Case(f"override {value}", ("--repo", "{repo}/missing", "--override", value), partial(plain, files={}))
      for value in ('["ruby","actions"]', '["é \\ud800 \\u007f 🚀"]', '["é"]', "{}", "null", '"python"', "0", "[1]",
                    '["a",null]', "not json", "", "\ufeff[]")],
    Case("override ignores the base", (*REPO, "--override", '["go"]', "--base", ""), checkout),
    Case("empty override selects automatically", (*BASE, "--override", " [] "), partial(checkout, files={"a.py": ""})),
    Case("empty object as override of a checkout", (*REPO, "--override", "{}"), checkout),
    Case("index entry without its object", BASE, missing_object, "Index entry without its object"),
    Case("module directory that cannot be read", REPO, looped_modules, "Module directory that cannot be read"),
    Case("file in place of the module directory", REPO, partial(plain, files={".ci": ""})),
    # The compared file makes a fresh fixture for TypeScript, without what Python has fetched.
    Case("object that a partial clone lacks", BASE, unfetched_object, "Object that a partial clone lacks",
         files=("job",)),
    Case("override that is not UTF-8", ("--override", '["\udcff"]'), partial(plain, files={}),
         "Arguments that are not UTF-8"),
]
# Generated from the reference, so that a suffix added there is compared too.
MODULE_OF = {language: module for module, language in CODEQL_LANGUAGES.items()}
CASES += [removed(f"only a {suffix} file", base=(MODULE_OF[language],), files={f"only{suffix}": ""})
          for language, suffixes in SOURCE_SUFFIXES.items() for suffix in suffixes]
CASES.append(Case("parent of a symlink", ("--repo", "{repo}/link/.."), linked))
# One case for each difference of all commands that this command can show.
CASES += [
    Case(difference, args, checkout, difference)
    for difference, args in (
        ("Usage errors", ("--unknown",)),
        ("Option abbreviations", ("--rep", "{repo}")),
        ("Option values that start with a hyphen", ("--repo", "-x")),
        ("The end-of-options marker", (*REPO, "--")),
        ("The --format option", (*REPO, "--format", "json")),
    )
]
# macOS refuses to create such a directory.
if sys.platform == "linux":
    CASES.append(Case("repository path that is not UTF-8", ("--repo", "{repo}/r\udcff"), partial(
        plain, files={"r\udcff/.ci/modules/python.yml": ""}), "Arguments that are not UTF-8"))
SHADOWS = []
