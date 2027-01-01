import json
import random
from functools import partial

from compare_commands import Case
from ci_kit.gate import RESULT_LABELS, TOOLKIT_STEPS
from ci_kit.modules import MODULES
from test_ci_kit_gate import REF, jobs_with_failed_step, needs

SEED = 20261222
COUNT = 1024
SUMMARY = "{repo}/summary.md"
NOTHING = object()
# Differences that change the table, so the summary differs as well.
OTHER_TABLE = {"NaN and Infinity", "Very long integers", "A jobs file of another shape", "Large step numbers",
               "A trailing slash on the jobs file path", "Job names that are integers",
               "Arguments that are not valid UTF-8", "An option that takes the next one as its value"}


def write(jobs, repo):
    (repo / "summary.md").write_bytes(b"existing\n")
    if jobs is not None:
        (repo / "jobs.json").write_bytes(jobs)


def text(value):
    return value if isinstance(value, str) else json.dumps(value)


def case(name, enabled, results, *options, jobs=NOTHING, ref=REF, summary=SUMMARY, github=False,
         difference="", code=None):
    """jobs: bytes are written as they are, None names a file that is not there, NOTHING gives no --jobs-file."""
    args = ["--enabled", text(enabled), "--needs", text(results), "--ref", ref]
    if jobs is not NOTHING:
        args += ["--jobs-file", "{repo}/jobs.json"]
        if jobs is not None and not isinstance(jobs, bytes):
            jobs = json.dumps(jobs).encode()
    if summary is not None:
        args += ["--summary", summary]
    env = {"GITHUB_ACTIONS": "true"} if github else {}
    files = () if difference in OTHER_TABLE else ("summary.md", "no/summary.md")
    return Case(name, (*args, *options), partial(write, None if jobs is NOTHING else jobs), difference,
                env=env, files=files, code=code)


def both(name, *args, **kwargs):
    return [case(f"{name}, plain", *args, **kwargs), case(f"{name}, actions", *args, github=True, **kwargs)]


def failed_job(name, *steps):
    return {"name": name, "conclusion": "failure", "steps": list(steps)}


def step(name, number=None, conclusion="failure"):
    return {"name": name, "conclusion": conclusion, **({} if number is None else {"number": number})}


# Every module with every result, under the job name that modules.py gives it.
CASES = []
for module, info in MODULES.items():
    job = info.job or module
    jobs = [failed_job(f"ci / {job} (App) / ci", step("Set up Java", 2))]
    entries = {result: {"result": result} for result in (*RESULT_LABELS, "neutral")}
    entries |= {"missing": NOTHING, "no result": {"outputs": {}}, "result that is not text": {"result": 1}}
    for label, entry in entries.items():
        results = {"plan": {"result": "success"}, **({} if entry is NOTHING else {job: entry})}
        CASES += both(f"{module} {label}", [module], results, jobs=jobs)
for name in (*sorted(TOOLKIT_STEPS), "Gradle test with bounded recovery"):
    CASES += both(f"step {name}", ["java"], needs(java="failure"), jobs=jobs_with_failed_step(name))

# The scenarios of tests/test_ci_kit_gate.py.
JAVA = ["core", "java"]
PLAN_FAILED = needs(plan="failure", core="skipped", java="skipped")
MODULE_TEST = [failed_job("java (GW) / test (core)", step("Set up Java", 3, "success"),
                          step("Gradle module test with bounded recovery", 7))]
MODULE_SETUP = [failed_job("java (GW) / test (core)", step("Set up Java", 3))]
SEVENTH = jobs_with_failed_step("Gradle test with bounded recovery", number=7)
SEVENTH[1]["steps"].append(step("Set up Java", 3))
SCENARIOS = {
    "all success": (JAVA, needs(all="success"), [], []),
    "module without job": ([*JAVA, "release"], needs(all="success"), [], []),
    "cancelled": (JAVA, needs(java="cancelled"), [], []),
    "disabled module skipped": (["core"], needs(java="skipped"), [], []),
    "enabled module skipped": (JAVA, needs(java="skipped"), [], []),
    "failed module test job": (JAVA, needs(java="failure"), MODULE_TEST, []),
    "failed module setup": (JAVA, needs(java="failure"), MODULE_SETUP, []),
    "first failed step by number": (["java"], needs(java="failure"), SEVENTH, []),
    "plan failure": ([], needs(plan="failure", core="skipped", java="skipped"), [], []),
    "plan failure with codes": (JAVA, PLAN_FAILED, [], ["--plan-codes", '["CIK-CORE-010","CIK-CORE-003"]']),
    "plan failure without codes": (["core"], needs(plan="failure", core="skipped"), [], []),
    "plan cancelled, module failed": (["core"], needs(plan="cancelled", core="failure"), [], []),
    "skipped keeps its code": (["java"], needs(java="skipped"), [], ["--plan-codes", '["CIK-CORE-010"]']),
    "template commits": (JAVA, needs(plan="failure", core="skipped"), [],
                         ["--template-commits", '{"core":"abcdef1234567890","java":"fedcba"}']),
    "no jobs": (JAVA, needs(java="failure"), NOTHING, []),
    "failed job of no enabled module": ([], needs(core="skipped", java="failure"), [], []),
    "cancelled job of no enabled module": ([], needs(core="skipped", java="cancelled"), [], []),
    "unknown result of no enabled module": ([], needs(core="skipped", java="neutral"), [], []),
    "skipped job of no enabled module": ([], needs(core="skipped", java="skipped"), [], []),
    "pipe in step name": (JAVA, needs(java="failure"), jobs_with_failed_step("a | b"), []),
    "module without job is not evaluated": (["core", "labels"], needs(java="skipped"), NOTHING, []),
    "step without number": (["python"], needs(python="failure"),
                            [failed_job("ci / python (App Python) / ci", step("Run tests"))], []),
    "jobs wrapper": (JAVA, needs(java="failure"), {"jobs": jobs_with_failed_step("Set up Java")}, []),
    "malformed jobs file": (["java"], needs(java="failure"), b"{", []),
    "plan failure output": (JAVA, PLAN_FAILED, NOTHING,
                            ["--plan-codes", '["CIK-CORE-010"]', "--template-commits", '{"core":"c0ffee"}']),
}
for module, name in (
    ("python", "Set up Python"), ("python", "Prepare Python package manager"), ("python", "Cache Python dependencies"),
    ("python", "Test"), ("python", "Validate inputs"), ("node", "Set up Node.js"),
    ("node", "Prepare Node.js package manager"), ("node", "Cache Node.js dependencies"), ("node", "Lint"),
    ("node", "Validate inputs"), ("docker", "Set up Docker Buildx"), ("docker", "Build image"),
):
    jobs = [failed_job(f"ci / {module} (Component) / ci", step(name, 2))]
    SCENARIOS[f"{module} {name}"] = (["core", module], needs(**{module: "failure"}), jobs, [])
for name, (enabled, results, jobs, options) in SCENARIOS.items():
    CASES += both(name, enabled, results, *options, jobs=jobs)
TYPES = (
    ("{}", "{}", []), ('"java"', "{}", []), ("[1]", "{}", []), ("null", "{}", []),
    ("[]", "[]", []), ("[]", "null", []), ("{}", "[]", []), ("[]", "[]", ["--plan-codes", "["]),
    ("[]", "{}", ["--plan-codes", '{"a":1}']), ("[]", "{}", ["--plan-codes", "[1]"]),
    ("[]", "{}", ["--template-commits", "[]"]), ("[]", "{}", ["--template-commits", '{"core":1}']),
    ("[]", "{}", ["--plan-codes", "1", "--template-commits", "1"]),
)
# Here a JSON error comes first, and only its reason differs.
SYNTAX = (
    ("[", "{}", []), ("[]", "nope", []), ("[", "nope", []), ("", "{}", []), ("[]", "", []), ("{}", "nope", []),
    ("[]", "{}", ["--plan-codes", "["]), ("[]", "{}", ["--template-commits", "{"]),
    ("[]", "{}", ["--plan-codes", "1", "--template-commits", "{"]), ("\ufeff[]", "{}", []), ("[]", "\u00a0{}", []),
)
for number, (enabled, results, options) in enumerate(TYPES):
    CASES += both(f"refused type {number}", enabled, results, *options)
for number, (enabled, results, options) in enumerate(SYNTAX):
    CASES += both(f"invalid JSON {number}", enabled, results, *options,
                  difference="The reason for invalid JSON", code=1)

# Names of object prototypes are unknown names like any other.
PROTOTYPE = ("constructor", "toString", "__proto__", "hasOwnProperty", "valueOf")
for name in PROTOTYPE:
    jobs = [failed_job(f"{name} / ci", step(name, 1))]
    for label, results in (
        ("missing", '{"plan":{"result":"success"}}'),
        ("success", '{"plan":{"result":"success"},"%s":{"result":"success"}}' % name),
        ("failure", '{"plan":{"result":"success"},"%s":{"result":"failure"}}' % name),
        ("result of that name", '{"plan":{"result":"success"},"%s":{"result":"%s"}}' % (name, name)),
    ):
        CASES += both(f"module {name} {label}", [name], results, jobs=jobs)
        CASES += both(f"job {name} {label}", [], results, jobs=jobs)
CASES += both("inherited result", ["java"], '{"plan":{"result":"success"},"java":{"__proto__":{"result":"success"}}}')

# Needs without the job of an enabled module.
CASES += both("no core job", ["core"], {"plan": {"result": "success"}})
CASES += both("empty needs", JAVA, {})
CASES += both("needs entry that is not an object", ["java"], {"plan": "success", "java": ["success"]})

# Text that could break a table row or an annotation.
HOSTILE = "a | b\nc % d :: e\r%0A, f\\ ' \" \t\x1b é 🚀 \u2028\u00a0\u200b"
for name, value in (("hostile", HOSTILE), ("quote", "it's"), ("command", "::error::x"), ("empty", "")):
    CASES += both(f"step name {name}", ["java"], needs(java="failure"), jobs=jobs_with_failed_step(value))
CASES += both("hostile result", ["java"], needs(java=HOSTILE))
CASES += both("result ok", [], needs(java="ok"))
CASES += both("hostile module", [HOSTILE], {HOSTILE: {"result": "failure"}})
CASES += both("hostile job of no enabled module", [], {HOSTILE: {"result": "failure"}})
CASES += both("hostile codes and commits", ["core"], PLAN_FAILED, "--plan-codes",
              json.dumps([HOSTILE, "", "a,b,,c", "x:y,z%"], ensure_ascii=False),
              "--template-commits", json.dumps({"core": HOSTILE}, ensure_ascii=False))
CASES += both("empty codes", [], needs(plan="failure"), "--plan-codes", '["",","]')

# A jobs file that cannot be read.
FAILED = needs(java="failure")
GOOD = json.dumps(jobs_with_failed_step("Set up Java")).encode()
for name, jobs in {
    "missing": None,
    "truncated": GOOD[:-3],
    "not UTF-8": GOOD.replace(b"Post", b"\xff"),
    "UTF-16": GOOD.decode().encode("utf-16"),
    "byte order mark": b"\xef\xbb\xbf" + GOOD,
    "empty": b"",
    "number": b"1",
    "object without jobs": b"{}",
    "jobs that are not a list": b'{"jobs":{}}',
    "list of numbers": b"[1]",
    "null job": b'{"jobs":[null]}',
    "nested list": b"[[]]",
}.items():
    CASES += both(f"jobs file {name}", ["java"], FAILED, jobs=jobs)
CASES += both("jobs file with carriage returns", ["java"], FAILED, jobs=GOOD.replace(b" ", b"\r\n"))
CASES += both("jobs file of empty list", ["java"], FAILED, jobs=b"[]")
CASES += both("steps absent or null", ["java"], FAILED, jobs=[
    {"name": "java", "conclusion": "success"}, {"name": "java", "conclusion": "success", "steps": None}])
CASES += both("empty jobs path", ["java"], FAILED, "--jobs-file", "", jobs=GOOD)
CASES += both("jobs path that is a directory", ["java"], FAILED, "--jobs-file", "{repo}", jobs=GOOD)

CASES += both("empty summary path", ["java"], FAILED, summary="", jobs=GOOD)
CASES += both("no summary", ["java"], FAILED, summary=None, jobs=GOOD)
CASES += both("repeated argument", ["java"], FAILED, "--enabled", '["core"]')
CASES += both("empty template commit", ["core"], needs(all="success"), "--template-commits", '{"core":""}')
CASES += both("first failed job has no failed step", ["java"], FAILED, jobs=[
    failed_job("java (a) / ci", step("x", 1, "success")), failed_job("java (b) / ci", step("Set up Java", 1))])
CASES += both("first failed job has an unnamed step", ["java"], FAILED, jobs=[
    failed_job("java", step("", 1), step("Set up Java", 2))])
CASES += both("job names that only look alike", ["java"], FAILED, jobs=[
    failed_job(name, step(name, 1)) for name in ("javascript", "java(x)", "a/java", "Java", "java  / ci", "x java")])
CASES += both("step numbers", ["java"], FAILED, jobs=[failed_job(
    "java", step("late", 2), step("negative", -1), step("none"), step("zero", 0), step("fraction", -0.5))])
CASES += both("equal step numbers", ["java"], FAILED, jobs=[failed_job("java", step("b", 1), step("a", 1))])
CASES += both("needs order", [], '{"b":{"result":"failure"},"a":{"result":"failure","x":{"9":1,"y":"\\"}{"}},'
              '"c":{"result":"neutral"},"b":{"result":"cancelled"},"\\u0064":{"result":"failure"}}')
CASES += both("enabled twice and plan", ["java", "java", "plan"], FAILED)
CASES += both("short ref", ["core"], needs(all="success"), ref="v1")
CASES += both("ref of pictures", ["java"], needs(java="skipped"), ref="🚀|\n" * 7)
CASES += both("empty ref", ["java"], needs(java="skipped"), ref="")

# Accepted differences. Each names the exit code that TypeScript must return.
MATCHING = failed_job("java", step("Set up Java", 1))
UNWRITABLE = "Reason a summary cannot be written"
for name, results, path in (
    ("missing directory", needs(all="success"), "{repo}/no/summary.md"),
    ("missing directory, failed job", FAILED, "{repo}/no/summary.md"),
    ("directory", needs(all="success"), "{repo}"),
):
    CASES += both(f"summary in a {name}", JAVA, results, summary=path, difference=UNWRITABLE, code=1)

CASES += both("NaN", "[]", '{"x":NaN}', difference="NaN and Infinity", code=1)
CASES += both("NaN in the jobs file", ["java"], FAILED, jobs=json.dumps([MATCHING])[:-2].encode() + b',"id":NaN}]',
              difference="NaN and Infinity", code=1)
DIGITS = "1" * 5000
for name, results, code in (("success", needs(all="success"), 0), ("failure", FAILED, 1)):
    CASES += both(f"very long integer, {name}", JAVA, json.dumps(results)[:-1] + f',"x":{DIGITS}}}',
                  difference="Very long integers", code=code)
CASES += both("very long integer in the jobs file", ["java"], FAILED,
              jobs=GOOD[:-1] + b"," + json.dumps({"name": "x"})[:-1].encode() + f',"id":{DIGITS}}}]'.encode(),
              difference="Very long integers", code=1)

SHAPE = "A jobs file of another shape"
for name, jobs in {
    "job without a name": [{"conclusion": "success"}, MATCHING],
    "job name that is not text": [{"name": 5}, MATCHING],
    "steps that are empty text": [{"name": "x", "steps": ""}, MATCHING],
    "steps that are not a list": [{"name": "x", "steps": 1}, MATCHING],
    "step that is not an object": [{"name": "x", "steps": [1]}, MATCHING],
    "step without a name": [failed_job("java", {"conclusion": "success"}, step("Set up Java", 1))],
    "step number that is text": [failed_job("java", step("Set up Java", "1"))],
    "step number that is null": [failed_job("java", {"name": "Set up Java", "conclusion": "failure", "number": None})],
    "step number that is true": [failed_job("java", step("Set up Java", True))],
}.items():
    CASES += both(f"shape: {name}", ["java"], FAILED, jobs=jobs, difference=SHAPE, code=1)

CASES += both("large step numbers", ["java"], FAILED, jobs=[failed_job(
    "java", step("Set up Java", 2**53 + 1), step("Test", 2**53))], difference="Large step numbers", code=1)
CASES += both("trailing slash", ["java"], FAILED, "--jobs-file", "{repo}/jobs.json/", jobs=GOOD,
              difference="A trailing slash on the jobs file path", code=1)

UNICODE = "Lone surrogates"
CASES += both("surrogate commit", ["core"], needs(all="success"), "--template-commits", '{"core":"\\ud800"}',
              difference=UNICODE, code=1)
CASES += both("surrogate module", ["\ud800"], {"\ud800": {"result": "success"}}, difference=UNICODE, code=1)
CASES += both("surrogate step", ["java"], FAILED, jobs=jobs_with_failed_step("\udc00"), difference=UNICODE, code=1)

CASES += both("job names that are integers", [],
              '{"plan":{"result":"success"},"b":{"result":"failure"},"10":{"result":"failure"},"2":{"result":"failure"}}',
              difference="Job names that are integers", code=1)


# "\udcff" is how Python spells the byte 0xff in an argument.
CASES += both("invalid bytes in two names", '["a\udcff"]',
              '{"plan":{"result":"success"},"a\udcfe":{"result":"success"}}',
              difference="Arguments that are not valid UTF-8", code=0)
CASES += both("invalid bytes hide a failed job", [],
              '{"plan":{"result":"success"},"a\udcff":{"result":"failure"},"a\udcfe":{"result":"success"}}',
              difference="Arguments that are not valid UTF-8", code=0)
SWALLOWED = "An option that takes the next one as its value"
for name in ("--ref", "--summary"):
    CASES += both(f"{name} takes the needs that follow", [], '{"plan":{"result":"success"}}',
                  name, '--needs={"plan":{"result":"failure"}}', difference=SWALLOWED, code=0)


def generated():
    rng = random.Random(SEED)
    modules = [*MODULES, "plan", "other", "constructor"]
    results = [*RESULT_LABELS, "neutral", None, 1]
    steps = [*sorted(TOOLKIT_STEPS), "Test", "Build image", "a | b\n%", ""]
    for number in range(COUNT):
        enabled = rng.choices(modules, k=rng.randrange(7))
        ids = [*(MODULES[name].job or name if name in MODULES else name for name in enabled), "plan", "java", "docker"]
        entries = {}
        for job in dict.fromkeys(rng.sample(ids, len(ids))):
            if rng.random() < 0.8:
                result = rng.choice(results[:2] * 6 + results)
                entries[job] = {"outputs": {}} if result is None else {"result": result}
        if rng.random() < 0.5:
            entries["plan"] = {"result": "success"}
        jobs = []
        for _ in range(rng.randrange(9)):
            job = rng.choice(ids)
            name = rng.choice((f"ci / {job} (App) / test (core)", f"ci / {job} (App) / ci", f"ci / {job} / ci",
                               job, f"{job}x / ci", f"ci / x{job}"))
            found = [step(rng.choice(steps), rng.choice((None, rng.randrange(12))),
                          rng.choice(("failure", "failure", "success", "skipped"))) for _ in range(rng.randrange(5))]
            jobs.append({"name": name, "conclusion": rng.choice(("failure", "failure", "success", None)),
                         "steps": found})
        codes = rng.sample(["CIK-CORE-003", "CIK-CORE-010", "a,b", ""], rng.randrange(3))
        commits = {name: rng.choice(("", "c0ffee", "f" * 40)) for name in enabled if rng.random() < 0.5}
        yield case(f"generated {number}", enabled, entries, "--plan-codes", json.dumps(codes),
                   "--template-commits", json.dumps(commits), jobs=rng.choice((jobs, {"jobs": jobs}, jobs, NOTHING)),
                   github=bool(number % 2))


CASES += generated()
SHADOWS = ["tests/gate_shadow.py"]
