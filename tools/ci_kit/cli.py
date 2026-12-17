from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .annotations import annotations, escape_data, escape_property
from .codeql import CODEQL_LANGUAGES, checkout_languages
from .gate import evaluate, render_summary
from .inputs import WORKFLOWS
from .plan import Finding, build_plan, discover


def _compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


def format_finding(finding: Finding) -> str:
    if annotations():
        return f"::error title={escape_property(finding.code)}::{escape_data(f'{finding.module}: {finding.message}')}"
    return f"{finding.code} {finding.module} {finding.path or '-'}: {finding.message} (docs/errors/{finding.code}.md)"


def _template_commits(repo: Path) -> dict[str, str]:
    import yaml

    commits: dict[str, str] = {}
    for module, path in discover(repo)[0].items():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        commit = data.get("_commit") if isinstance(data, dict) else None
        if isinstance(commit, str) and commit:
            commits[module] = commit
    return commits


def _plan(args: argparse.Namespace) -> int:
    plan = build_plan(Path(args.repo), drift=not args.no_drift, src_override=args.template_src)
    outputs = {"modules": _compact(plan.modules)}
    outputs.update({module: _compact(plan.matrices.get(module, [])) for module in WORKFLOWS})
    # Every discovered module counts, loaded or not: a broken declaration must
    # not silently drop its language from security scanning.
    discovered = set().union(*discover(Path(args.repo)))
    outputs["codeql"] = _compact(["actions", *(language for module, language in CODEQL_LANGUAGES.items() if module in discovered)])
    if args.github_output:
        outputs["codes"] = _compact(list(dict.fromkeys(finding.code for finding in plan.findings)))
        outputs["commits"] = _compact(_template_commits(Path(args.repo)))
        with open(args.github_output, "a", encoding="utf-8") as handle:
            for key, value in outputs.items():
                handle.write(f"{key}={value}\n")
    else:
        for key, value in outputs.items():
            print(f"{key}={value}")
    for finding in plan.findings:
        print(format_finding(finding), file=None if annotations() else sys.stderr)
    return 1 if plan.findings else 0


def _java_build_tool(args: argparse.Namespace) -> int:
    from .java_build_tool import detect

    tool = detect(args.repo)
    if tool is None:
        print("Could not detect Gradle or Maven", file=sys.stderr)
        return 2
    print(_compact({"tool": tool}))
    return 0
def _node_package_manager(args: argparse.Namespace) -> int:
    from .node_package_manager import DecisionError, preview

    def boolean(value: str | None, default: bool) -> bool:
        if value is None:
            return default
        if value == "true":
            return True
        if value == "false":
            return False
        # Keep the raw text so the preview reports the same escaped message.
        return value  # type: ignore[return-value]

    try:
        result = preview(
            args.repo,
            package_manager=args.package_manager,
            install_command=args.install_command,
            corepack_version=args.corepack_version,
            cache_dependencies=boolean(args.cache_dependencies, True),
            install_dependencies=boolean(args.install_dependencies, True) if args.install_dependencies is not None else None,
        )
    except DecisionError as error:
        print(error.message, file=sys.stderr)
        return error.code
    print(_compact(result))
    return 0


def _pr_contract(args: argparse.Namespace) -> int:
    from .pr_contract import evaluate

    try:
        result = evaluate(json.loads(args.event.read_text(encoding="utf-8")), enforce=args.enforce)
    except (OSError, ValueError, RecursionError):
        print("ci-kit pr-contract: expected a readable pull request event", file=sys.stderr)
        return 2
    print(_compact(result))
    return int(result["verdict"] == "fail")


def _codeql_languages(args: argparse.Namespace) -> int:
    try:
        override = json.loads(args.override)
        languages = checkout_languages(Path(args.repo), args.base, override)
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("ci-kit codeql-languages: check the override, checkout and local base commit", file=sys.stderr)
        return 2
    print(_compact(languages))
    return 0


def _doctor(args: argparse.Namespace) -> int:
    plan = build_plan(Path(args.repo), src_override=args.template_src)
    for finding in plan.findings:
        print(format_finding(finding))
    if not plan.findings:
        print(f"ok: modules {', '.join(plan.modules) or '(none)'}")
    return 1 if plan.findings else 0


def _update(args: argparse.Namespace) -> int:
    from .update import run_update

    updates, findings = run_update(
        Path(args.repo), args.to, modules=args.module or None, src_override=args.template_src,
    )
    for update in updates:
        print(f"{update.module}: {update.from_ref} -> {update.to_ref} {update.commit or '(unchanged)'}")
    for finding in findings:
        print(format_finding(finding))
    if args.json:
        payload = {
            "ref": args.to,
            "modules": [{"module": u.module, "from": u.from_ref, "to": u.to_ref, "commit": u.commit} for u in updates],
            "findings": [{"code": f.code, "module": f.module, "message": f.message, "path": f.path} for f in findings],
        }
        Path(args.json).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 1 if findings else 0


def _add(args: argparse.Namespace) -> int:
    from .add import add_module

    result = add_module(Path(args.repo), args.module, args.to, src_override=args.template_src)
    if result.installed:
        print(f"{result.module}: added at {result.ref} {' '.join(result.commits)}")
    elif not result.findings:
        print(f"{result.module}: already installed")
    for finding in result.findings:
        print(format_finding(finding))
    if args.json:
        payload = {
            "module": result.module,
            "ref": result.ref,
            "installed": result.installed,
            "commits": result.commits,
            "findings": [{"code": f.code, "module": f.module, "message": f.message, "path": f.path} for f in result.findings],
        }
        Path(args.json).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 1 if result.findings else 0


def _load_json(text: str, label: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{label} is not valid JSON: {error}") from error


def _load_jobs(path: str | None) -> list[dict] | None:
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        data = data.get("jobs")
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        return None
    return data


def _gate(args: argparse.Namespace) -> int:
    try:
        enabled = _load_json(args.enabled, "--enabled")
        needs = _load_json(args.needs, "--needs")
    except ValueError as error:
        print(f"ci-kit gate: {error}", file=sys.stderr)
        return 1
    if not isinstance(enabled, list) or not all(isinstance(item, str) for item in enabled):
        print("ci-kit gate: --enabled must be a JSON array of strings", file=sys.stderr)
        return 1
    if not isinstance(needs, dict):
        print("ci-kit gate: --needs must be a JSON object", file=sys.stderr)
        return 1
    try:
        plan_codes = _load_json(args.plan_codes, "--plan-codes")
        commits = _load_json(args.template_commits, "--template-commits")
    except ValueError as error:
        print(f"ci-kit gate: {error}", file=sys.stderr)
        return 1
    if not isinstance(plan_codes, list) or not all(isinstance(item, str) for item in plan_codes):
        print("ci-kit gate: --plan-codes must be a JSON array of strings", file=sys.stderr)
        return 1
    if not isinstance(commits, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in commits.items()):
        print("ci-kit gate: --template-commits must be a JSON object of strings", file=sys.stderr)
        return 1
    ok, rows = evaluate(enabled, needs, _load_jobs(args.jobs_file), args.ref, plan_codes=plan_codes, template_commits=commits)
    table = render_summary(rows)
    print(table, end="")
    if args.summary:
        try:
            with open(args.summary, "a", encoding="utf-8") as handle:
                handle.write(table)
        except OSError as error:
            print(f"ci-kit gate: cannot write --summary {args.summary}: {error}", file=sys.stderr)
            return 1
    for row in rows:
        if row.result != "ok":
            detail = f"{row.module}: {row.result}"
            parts = [row.category] if row.category else []
            if row.failing_step:
                parts.append(f"step {row.failing_step!r}")
            if parts:
                detail += f" ({', '.join(parts)})"
            if annotations():
                title = f" title={escape_property(row.code)}" if row.code else ""
                print(f"::error{title}::{escape_data(detail)}")
            else:
                print(f"{row.code or 'gate'} {detail}", file=sys.stderr)
    return 0 if ok else 1


def _release_run(args: argparse.Namespace):
    from .release import config, flow
    from .release.errors import ReleaseError
    from .release.gh import Gh

    repo = Path(args.repo).resolve()
    try:
        declared = config.load_config(repo)
        run = flow.Run(
            repo=repo,
            repository=args.repository,
            gh=Gh(args.repository),
            config=declared,
            today=datetime.now(timezone.utc).date().isoformat(),
            github_output=Path(args.github_output) if args.github_output else None,
            step_summary=Path(args.summary) if args.summary else None,
        )
    except ReleaseError as error:
        return None, flow.report(error)
    return run, 0


def _release_command(module: str, name: str, options):
    def handler(args: argparse.Namespace) -> int:
        command = getattr(importlib.import_module(f".release.{module}", __package__), name)
        run, code = _release_run(args)
        if run is None:
            return code
        return command(run, **options(args))

    return handler


def _release_doctor(args: argparse.Namespace) -> int:
    from .release import doctor
    from .release.errors import ReleaseError
    from .release.gh import Gh

    try:
        return doctor.doctor(args.repository, Gh(args.repository), Path(args.checkout) if args.checkout else None)
    except ReleaseError as error:
        print(f"ci-kit release doctor: {error}", file=sys.stderr)
        return error.exit_code


def add_release_commands(sub: argparse._SubParsersAction) -> argparse._SubParsersAction:
    release = sub.add_parser("release", help="cut, guard, tag and back-merge dev/main releases")
    commands = release.add_subparsers(dest="release_command", required=True)

    def command(cli_name: str, name: str, help_text: str, options, module: str = "flow") -> argparse.ArgumentParser:
        parser = commands.add_parser(cli_name, help=help_text)
        parser.add_argument("--repo", required=True)
        parser.add_argument("--repository", required=True)
        parser.add_argument("--github-output")
        parser.add_argument("--summary")
        parser.set_defaults(func=_release_command(module, name, options))
        return parser

    cut = command("cut", "cut", "cut a release branch from dev", lambda a: {
        "ref": a.ref, "bump": a.bump, "version": a.version or None, "dry_run": a.dry_run,
    })
    cut.add_argument("--ref", required=True)
    cut.add_argument("--bump", choices=["auto", "patch", "minor", "major"], default="auto")
    cut.add_argument("--version", default="")
    cut.add_argument("--dry-run", action="store_true")
    refresh = command("refresh", "refresh", "refresh the notes on a release branch", lambda a: {"ref": a.ref})
    refresh.add_argument("--ref", required=True)
    guard = command("guard", "guard", "check a pull request into main", lambda a: {"head_ref": a.head_ref, "head_repository": a.head_repository})
    guard.add_argument("--head-ref", required=True)
    guard.add_argument("--head-repository", required=True)
    tag = command("tag", "tag", "tag a release merge", lambda a: {"sha": a.sha})
    tag.add_argument("--sha", required=True)
    back_merge = command("back-merge", "back_merge", "back-merge a release into dev", lambda a: {
        "tag": a.tag, "sha": a.sha, "timeout_minutes": a.timeout_minutes,
    }, module="back_merge")
    back_merge.add_argument("--tag", required=True)
    back_merge.add_argument("--sha", required=True)
    back_merge.add_argument("--timeout-minutes", type=int, default=45)
    doctor = commands.add_parser("doctor", help="check that a repository is set up for the release flow (read-only)")
    doctor.add_argument("--repository", required=True)
    doctor.add_argument("--checkout")
    doctor.set_defaults(func=_release_doctor)
    return commands


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ci-kit")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--repo", required=True)
    plan.add_argument("--github-output")
    plan.add_argument("--template-src")
    plan.add_argument("--no-drift", action="store_true")
    plan.set_defaults(func=_plan)
    java = sub.add_parser("java-build-tool", help="preview Java build-tool auto detection")
    java.add_argument("--repo", type=Path, default=Path("."))
    java.add_argument("--format", choices=["json"], default="json")
    java.set_defaults(func=_java_build_tool)
    node = sub.add_parser("node-package-manager", help="preview the Node.js package manager and install strategy")
    node.add_argument("--repo", type=Path, default=Path("."))
    node.add_argument("--format", choices=["json"], default="json")
    node.add_argument("--package-manager", default="auto")
    node.add_argument("--install-command", default="")
    node.add_argument("--corepack-version", default="0.37.0")
    node.add_argument("--cache-dependencies", default="true", help="true or false")
    node.add_argument("--install-dependencies", default=None, help="true or false (setup-node input)")
    node.set_defaults(func=_node_package_manager)
    contract = sub.add_parser("pr-contract", help="preview PR contract findings from a local event")
    contract.add_argument("--event", required=True, type=Path)
    contract.add_argument("--format", choices=["json"], default="json")
    contract.add_argument("--enforce", action="store_true", help="fail on contract errors")
    contract.set_defaults(func=_pr_contract)
    languages = sub.add_parser("codeql-languages", help="print the CodeQL language array for a checkout")
    languages.add_argument("--repo", default=".")
    languages.add_argument("--base", help="full pull request base SHA available locally")
    languages.add_argument("--override", default="[]", help="explicit JSON array for local replay")
    languages.set_defaults(func=_codeql_languages)
    doctor = sub.add_parser("doctor")
    doctor.add_argument("--repo", required=True)
    doctor.add_argument("--template-src")
    doctor.set_defaults(func=_doctor)
    update = sub.add_parser("update")
    update.add_argument("--repo", required=True)
    update.add_argument("--to", required=True)
    update.add_argument("--module", action="append")
    update.add_argument("--template-src")
    update.add_argument("--json")
    update.set_defaults(func=_update)
    add = sub.add_parser("add")
    add.add_argument("--module", required=True)
    add.add_argument("--repo", required=True)
    add.add_argument("--to", required=True)
    add.add_argument("--template-src")
    add.add_argument("--json")
    add.set_defaults(func=_add)
    gate = sub.add_parser("gate")
    gate.add_argument("--enabled", required=True)
    gate.add_argument("--needs", required=True)
    gate.add_argument("--jobs-file")
    gate.add_argument("--ref", required=True)
    gate.add_argument("--summary")
    gate.add_argument("--plan-codes", default="[]")
    gate.add_argument("--template-commits", default="{}")
    gate.set_defaults(func=_gate)
    add_release_commands(sub)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
