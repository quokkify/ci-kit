"""Execute the shipped GitHub scripts with API fixtures; no live publication."""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, main

import jinja2
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from module_test_support import GIT_ENV, git, mkdtemp, render_tree, run_copier, shared_template_repo  # noqa: E402

CORE_PATH = ROOT / '.github/workflows/allure-publisher-core.yml'
PAGES_PATH = ROOT / '.github/workflows/allure-pages.yml'
CORE = yaml.safe_load(CORE_PATH.read_text())
PAGES = yaml.safe_load(PAGES_PATH.read_text())
MARKER = '<!-- project-toolkit-allure-report -->'


def script(job: dict, identifier: str) -> str:
    return next(step['with']['script'] for step in job['steps']
                if step.get('id') == identifier or step.get('name') == identifier)


def fixture() -> dict:
    return {
        'run': {'id': 41, 'run_attempt': 1, 'workflow_id': 7, 'name': 'Run tests',
                'path': '.github/workflows/test.yml', 'event': 'pull_request', 'conclusion': 'success',
                'head_sha': 'abc', 'head_branch': 'topic', 'head_repository': {'full_name': 'example/project'}},
        'pull': {'number': 42, 'state': 'open', 'head': {'sha': 'abc', 'repo': {'full_name': 'example/project'}},
                 'base': {'repo': {'full_name': 'example/project'}}, 'user': {'login': 'author'}},
        'runs': [{'id': 41, 'run_attempt': 1}],
        'artifacts': [{'name': 'allure-results-job', 'id': 1, 'size_in_bytes': 1, 'expired': False}],
        'report_artifacts': [{'name': 'allure-report-99', 'id': 9, 'size_in_bytes': 1, 'expired': False}],
        'body': 'Trusted compact report\n' + MARKER,
        'comments': [],
    }


def merged(pull: dict) -> dict:
    """The pull request as the API returns it once auto-merge has closed it."""
    return {**copy.deepcopy(pull), 'state': 'closed', 'merged_at': '2026-12-31T21:35:04Z'}


def execute(scripts: str | list[str], data: dict, mode: str = 'external', minimum: int = 1,
            skip_empty: bool = False) -> dict:
    """Run actual YAML script bodies, binding only GitHub's external interfaces."""
    harness = r'''
const fixture = JSON.parse(process.argv[1]);
const scripts = JSON.parse(process.argv[2]);
const context = {payload: {workflow_run: fixture.run}, repo: {owner: 'example', repo: 'project'}, runId: 99};
const requests = [], failures = [], warnings = [], posted = [], phases = [];
let outputs = {}, pullReads = 0;
const github = {
  rest: {
    pulls: {list: 'pulls', get: async (params) => {
      requests.push({operation: 'getPull', params});
      const list = fixture.pull_sequence || [fixture.pull];
      return {data: list[Math.min(pullReads++, list.length - 1)]};
    }},
    actions: {listWorkflowRuns: 'runs', listWorkflowRunArtifacts: 'artifacts'},
    issues: {listComments: 'comments', updateComment: async (params) => posted.push({kind: 'update', ...params}),
             createComment: async (params) => posted.push({kind: 'create', ...params})},
  },
  paginate: async (operation, params) => {
    requests.push({operation, params});
    if (operation === 'pulls') return fixture.pulls || [fixture.pull];
    if (operation === 'runs') return fixture.runs;
    if (operation === 'comments') return fixture.comments;
    if (operation === 'artifacts') return params.run_id === context.runId ? fixture.report_artifacts : fixture.artifacts;
    throw Error(`Unexpected API operation: ${operation}`);
  },
};
const core = {setOutput: (name, value) => outputs[name] = value,
  warning: (message) => warnings.push(message), setFailed: (message) => failures.push(message)};
const fakeRequire = (name) => {
  if (name !== 'fs') throw Error(`Unexpected module: ${name}`);
  return {readFileSync: (name) => {
    if (name !== '.allure-generated/allure-pr-comment.md') throw Error(`Unexpected file: ${name}`);
    return fixture.body;
  }};
};
(async () => {
  const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
  for (const body of scripts) {
    outputs = {};
    await new AsyncFunction('github', 'context', 'core', 'require', 'process', body)(github, context, core, fakeRequire, process);
    phases.push({...outputs});
  }
  console.log(JSON.stringify({outputs, phases, requests, failures, warnings, posted}));
})().catch((error) => {console.error(error); process.exitCode = 1;});
'''
    env = dict(os.environ, SOURCE_WORKFLOW='Run tests', SOURCE_WORKFLOW_PATH='.github/workflows/test.yml',
               ARTIFACT_PREFIX='allure-results-', ARTIFACT_MODE=mode, MINIMUM_ARTIFACTS=str(minimum),
               MAXIMUM_ARTIFACTS='7', SKIP_EMPTY_ARTIFACTS=str(skip_empty).lower(), PR_NUMBER='42')
    result = subprocess.run(['node', '-e', harness, json.dumps(data), json.dumps([scripts] if isinstance(scripts, str) else scripts)],
                            env=env, text=True, capture_output=True, timeout=15, check=False)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class AllureResolverRuntimeTests(TestCase):
    def resolve(self, data: dict, **options) -> dict:
        return execute(script(CORE['jobs']['resolve'], 'resolve'), data, **options)

    def test_modes_preserve_source_authoritative_provenance_and_exact_api_scope(self) -> None:
        for mode, materialize, source in [('component', '.allure-input/results', ''),
                                          ('external', '.allure-input/source-artifacts', '.allure-input/source-artifacts')]:
            with self.subTest(mode=mode):
                data = fixture()
                data['artifacts'][0]['name'] = 'allure-results-old-component'
                result = self.resolve(data, mode=mode)
                self.assertEqual(result['failures'], [])
                self.assertEqual(result['outputs']['ready'], 'true')
                self.assertEqual(result['outputs']['materialize-root'], materialize)
                self.assertEqual(result['outputs']['source-artifacts-directory'], source)
                self.assertEqual(json.loads(result['outputs']['artifact_manifest']), [{'name': 'allure-results-old-component', 'id': 1}])
                runs = next(item['params'] for item in result['requests'] if item['operation'] == 'runs')
                self.assertEqual(runs, {'owner': 'example', 'repo': 'project', 'workflow_id': 7,
                                        'event': 'pull_request', 'head_sha': 'abc', 'per_page': 100})
                artifacts = next(item['params'] for item in result['requests'] if item['operation'] == 'artifacts')
                self.assertEqual(artifacts['run_id'], 41)

    def test_identity_current_pr_and_newest_attempt_fail_closed_before_download(self) -> None:
        cases = []
        for field, value in [('name', 'Other workflow'), ('path', '.github/workflows/other.yml'), ('head_sha', '')]:
            data = fixture(); data['run'][field] = value; cases.append((field, data))
        data = fixture(); data['pull']['head']['sha'] = 'new'; cases.append(('changed head', data))
        data = fixture(); data['pull']['base']['repo']['full_name'] = 'other/base'; cases.append(('wrong base', data))
        data = fixture(); data['pulls'] = [data['pull'], copy.deepcopy(data['pull'])]; cases.append(('ambiguous PR', data))
        data = fixture(); data['runs'].append({'id': 42, 'run_attempt': 1}); cases.append(('newer run', data))
        data = fixture(); data['runs'][0]['run_attempt'] = 2; cases.append(('newer attempt', data))
        data = fixture(); data['runs'] = []; cases.append(('no authoritative run', data))
        for name, data in cases:
            with self.subTest(name=name):
                result = self.resolve(data)
                self.assertNotEqual(result['outputs'].get('ready'), 'true')
                self.assertFalse(any(item['operation'] == 'artifacts' for item in result['requests']))

    def test_merged_pull_request_is_resolved(self) -> None:
        data = fixture(); data['pull'] = merged(data['pull'])
        result = self.resolve(data)
        self.assertEqual((result['outputs'].get('ready'), result['outputs'].get('pr-number')), ('true', '42'))
        listed = next(item['params'] for item in result['requests'] if item['operation'] == 'pulls')
        self.assertEqual(listed, {'owner': 'example', 'repo': 'project', 'state': 'all', 'head': 'example:topic', 'per_page': 100})

    def test_open_pull_request_wins_over_a_merged_one_of_the_same_commit(self) -> None:
        # A release: the commit was merged into dev, and the pull request into main is open.
        data = fixture(); data['pulls'] = [merged(data['pull']), {**copy.deepcopy(data['pull']), 'number': 43}]
        result = self.resolve(data)
        self.assertEqual((result['outputs'].get('ready'), result['outputs'].get('pr-number')), ('true', '43'))

    def test_two_merged_pull_requests_of_one_commit_are_ambiguous(self) -> None:
        data = fixture(); data['pulls'] = [merged(data['pull']), {**merged(data['pull']), 'number': 43}]
        self.assertNotEqual(self.resolve(data)['outputs'].get('ready'), 'true')

    def test_closed_pull_request_without_a_merge_gets_nothing(self) -> None:
        data = fixture(); data['pull'].update(state='closed', merged_at=None)
        self.assertNotEqual(self.resolve(data)['outputs'].get('ready'), 'true')

    def test_external_empty_skip_and_partial_contract_failure(self) -> None:
        data = fixture(); data['artifacts'] = []
        self.assertEqual(self.resolve(data, minimum=2, skip_empty=True)['outputs']['ready'], 'false')
        self.assertEqual(self.resolve(data, minimum=0)['outputs']['ready'], 'false')
        self.assertTrue(self.resolve(data, minimum=1)['failures'])
        data = fixture()
        self.assertTrue(self.resolve(data, minimum=2, skip_empty=True)['failures'])
        data['artifacts'] *= 8
        self.assertTrue(self.resolve(data)['failures'])

    def test_artifact_metadata_and_component_contract_reject_unsafe_sets(self) -> None:
        for mutation in ['expired', 'too-big', 'duplicate-name', 'duplicate-id', 'traversal', 'invalid-id', 'invalid-size', 'invalid-component']:
            with self.subTest(mutation=mutation):
                data = fixture(); mode = 'external'
                if mutation == 'expired': data['artifacts'][0]['expired'] = True
                if mutation == 'too-big': data['artifacts'][0]['size_in_bytes'] = 262144001
                if mutation == 'duplicate-name': data['artifacts'].append({**data['artifacts'][0], 'id': 2})
                if mutation == 'duplicate-id': data['artifacts'].append({**data['artifacts'][0], 'name': 'allure-results-two'})
                if mutation == 'traversal': data['artifacts'][0]['name'] = 'allure-results-../escape'
                if mutation == 'invalid-id': data['artifacts'][0]['id'] = 1.5
                if mutation == 'invalid-size': data['artifacts'][0]['size_in_bytes'] = -1
                if mutation == 'invalid-component': data['artifacts'][0]['name'] = 'allure-results-bad.id'; mode = 'component'
                self.assertTrue(self.resolve(data, mode=mode)['failures'])
        data = fixture(); data['artifacts'] = []
        self.assertTrue(self.resolve(data, mode='component')['failures'])

    def test_fork_and_dependabot_sources_allow_safe_comment_but_mark_pages_unsafe(self) -> None:
        for fork, author in [(True, 'author'), (False, 'dependabot[bot]'), (False, 'author')]:
            data = fixture(); data['pull']['user']['login'] = author
            if fork:
                data['pull']['head']['repo']['full_name'] = 'example/fork'
                data['run']['head_repository']['full_name'] = 'example/fork'
            result = self.resolve(data)
            self.assertEqual(result['outputs']['ready'], 'true')
            self.assertEqual(result['outputs']['fork-pr'], str(fork or author == 'dependabot[bot]').lower())


class AllurePublicationRuntimeTests(TestCase):
    def pages(self, data: dict) -> dict:
        return execute(script(PAGES['jobs']['pages'], 'freshness'), data)

    def test_closed_pull_request_without_a_merge_is_not_published(self) -> None:
        data = fixture(); data['pull'].update(state='closed', merged_at=None)
        self.assertNotEqual(self.pages(data)['outputs'].get('fresh'), 'true')
        self.assertEqual(execute(script(CORE['jobs']['comment'], 'Revalidate source freshness and update comment'), data)['posted'], [])

    def test_merge_between_the_checks_does_not_stop_the_publication(self) -> None:
        data = fixture(); data['pull_sequence'] = [data['pull'], merged(data['pull'])]
        result = execute([script(PAGES['jobs']['pages'], 'freshness'), script(PAGES['jobs']['pages'], 'publication')], data)
        self.assertEqual([phase['fresh'] for phase in result['phases']], ['true', 'true'])

    def test_pull_request_merged_before_the_first_check_is_published(self) -> None:
        data = fixture(); data['pull'] = merged(data['pull'])
        result = execute([script(PAGES['jobs']['pages'], 'freshness'), script(PAGES['jobs']['pages'], 'publication')], data)
        self.assertEqual([phase['fresh'] for phase in result['phases']], ['true', 'true'])

    def test_close_without_a_merge_between_the_checks_stops_the_publication(self) -> None:
        data = fixture(); data['pull_sequence'] = [data['pull'], {**data['pull'], 'state': 'closed', 'merged_at': None}]
        result = execute([script(PAGES['jobs']['pages'], 'freshness'), script(PAGES['jobs']['pages'], 'publication')], data)
        self.assertEqual([phase['fresh'] for phase in result['phases']], ['true', 'false'])

    def test_merged_pull_request_gets_the_comment(self) -> None:
        data = fixture(); data['pull'] = merged(data['pull'])
        self.assertEqual(len(execute(script(CORE['jobs']['comment'], 'Revalidate source freshness and update comment'), data)['posted']), 1)

    def test_pages_revalidate_exact_report_identity_and_current_same_repository_pr(self) -> None:
        result = self.pages(fixture())
        self.assertEqual(result['outputs']['fresh'], 'true')
        self.assertEqual(json.loads(result['outputs']['artifact_manifest']), [{'name': 'allure-report-99', 'id': 9}])
        request = next(item['params'] for item in result['requests'] if item['operation'] == 'artifacts')
        self.assertEqual(request['run_id'], 99)
        for mutation in ['fork', 'dependabot', 'closed', 'head', 'base', 'rerun', 'attempt', 'missing', 'duplicate', 'expired', 'oversized', 'workflow']:
            with self.subTest(mutation=mutation):
                data = fixture()
                if mutation == 'fork':
                    data['pull']['head']['repo']['full_name'] = 'example/fork'; data['run']['head_repository']['full_name'] = 'example/fork'
                if mutation == 'dependabot': data['pull']['user']['login'] = 'dependabot[bot]'
                if mutation == 'closed': data['pull']['state'] = 'closed'
                if mutation == 'head': data['pull']['head']['sha'] = 'new'
                if mutation == 'base': data['pull']['base']['repo']['full_name'] = 'other/base'
                if mutation == 'rerun': data['runs'].append({'id': 42})
                if mutation == 'attempt': data['runs'][0]['run_attempt'] = 2
                if mutation == 'missing': data['report_artifacts'] = []
                if mutation == 'duplicate': data['report_artifacts'] *= 2
                if mutation == 'expired': data['report_artifacts'][0]['expired'] = True
                if mutation == 'oversized': data['report_artifacts'][0]['size_in_bytes'] = 262144001
                if mutation == 'workflow': data['run']['name'] = 'Wrong workflow'
                self.assertNotEqual(self.pages(data)['outputs'].get('fresh'), 'true')

    def test_pages_recheck_after_extraction_blocks_a_head_changed_during_download(self) -> None:
        data = fixture(); changed = copy.deepcopy(data['pull']); changed['head']['sha'] = 'new'
        data['pull_sequence'] = [data['pull'], changed]
        result = execute([script(PAGES['jobs']['pages'], 'freshness'), script(PAGES['jobs']['pages'], 'publication')], data)
        self.assertEqual(result['phases'][0]['fresh'], 'true')
        self.assertEqual(result['phases'][1]['fresh'], 'false')
        for name in PUBLISH_STEPS:
            self.assertIn("steps.publication.outputs.fresh == 'true'", PAGES_STEPS[name]['if'])

    def test_comment_forwards_builder_body_and_upserts_only_trusted_author_after_freshness(self) -> None:
        body = 'Trusted compact report\n' + MARKER
        poster = script(CORE['jobs']['comment'], 'Revalidate source freshness and update comment')
        for existing, expected in [([], 'create'), ([{'id': 73, 'user': {'login': 'github-actions[bot]'}, 'body': MARKER}], 'update'),
                                   ([{'id': 73, 'user': {'login': 'author'}, 'body': MARKER}], 'create')]:
            data = fixture(); data['comments'] = existing
            result = execute(poster, data)
            self.assertEqual(len(result['posted']), 1)
            self.assertEqual(result['posted'][0]['kind'], expected)
            self.assertEqual(result['posted'][0]['body'], body)
        for mutation in ['head', 'run', 'attempt', 'missing-marker', 'duplicate-marker', 'not-final-marker']:
            data = fixture()
            if mutation == 'head': data['pull']['head']['sha'] = 'new'
            if mutation == 'run': data['runs'].append({'id': 42})
            if mutation == 'attempt': data['runs'][0]['run_attempt'] = 2
            if mutation == 'missing-marker': data['body'] = 'unmarked'
            if mutation == 'duplicate-marker': data['body'] = MARKER + '\n' + MARKER
            if mutation == 'not-final-marker': data['body'] = MARKER + '\nextra'
            with self.subTest(mutation=mutation):
                self.assertEqual(execute(poster, data)['posted'], [])


HISTORY_SELECTOR_HARNESS = r"""
const fixture = JSON.parse(process.argv[1]);
const body = JSON.parse(process.argv[2]);
const context = {repo: {owner: 'example', repo: 'project'}, runId: 99, payload: {workflow_run: {workflow_id: fixture.source_workflow_id ?? 3}}};
const requests = [], failures = [], notices = [], infos = [];
const outputs = {};
const github = {
  rest: {actions: {
    listArtifactsForRepo: 'repo-artifacts',
    getWorkflowRun: async ({run_id}) => {
      requests.push({operation: 'getWorkflowRun', run_id});
      if (fixture.denied) throw Object.assign(new Error('Resource not accessible by integration'), {status: 403});
      const run = fixture.runs[String(run_id)];
      if (!run) throw Object.assign(new Error('Not Found'), {status: 404});
      return {data: run};
    },
  }},
  paginate: async (operation, params) => {
    requests.push({operation, params});
    if (operation !== 'repo-artifacts') throw Error(`Unexpected API operation: ${operation}`);
    return fixture.artifacts;
  },
};
const core = {setOutput: (name, value) => outputs[name] = value, setFailed: (message) => failures.push(message),
  notice: (message) => notices.push(message), info: (message) => infos.push(message)};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction('github', 'context', 'core', 'process', body)(github, context, core, process)
  .then(() => console.log(JSON.stringify({outputs, failures, notices, infos, requests})),
        (error) => console.log(JSON.stringify({outputs, failures, notices, infos, requests, error: error.message})));
"""


def generate_step(name: str) -> dict:
    return next(step for step in CORE['jobs']['generate']['steps'] if step.get('name') == name)


def history_run(identifier: int, **overrides) -> dict:
    return {'id': identifier, 'workflow_id': 5, 'event': 'workflow_run', 'status': 'completed',
            'conclusion': 'success', **overrides}


def history_artifact(identifier: int, run_id: int, name: str = 'allure-history-3-pr-42', **overrides) -> dict:
    return {'id': identifier, 'name': name, 'size_in_bytes': 512, 'expired': False,
            'workflow_run': {'id': run_id, 'repository_id': 1, 'head_repository_id': 1}, **overrides}


class AllureHistoryTransportTests(TestCase):
    def select(self, fixture: dict, history_path: str = 'allure-history/history.jsonl', pr_number: str = '42') -> dict:
        fixture = {'runs': {'99': history_run(99, status='in_progress', conclusion=None)}, 'artifacts': [], **fixture}
        env = dict(os.environ, HISTORY_PATH=history_path, PR_NUMBER=pr_number)
        result = subprocess.run(['node', '-e', HISTORY_SELECTOR_HARNESS, json.dumps(fixture),
                                 json.dumps(script(CORE['jobs']['generate'], 'history'))],
                                env=env, text=True, capture_output=True, timeout=15, check=False)
        if result.returncode:
            raise AssertionError(result.stderr)
        return json.loads(result.stdout)

    def test_first_run_without_previous_history_is_an_explicit_new_history(self) -> None:
        outcome = self.select({})
        self.assertEqual(outcome['failures'], [])
        self.assertEqual(outcome['outputs']['found'], 'false')
        self.assertEqual(outcome['outputs']['artifact-name'], 'allure-history-3-pr-42')
        self.assertIn('this report starts a new history', outcome['notices'][0])
        listing = next(request for request in outcome['requests'] if request['operation'] == 'repo-artifacts')
        self.assertEqual(listing['params']['name'], 'allure-history-3-pr-42')

    def test_selects_newest_accepted_run_of_the_same_workflow_and_pull_request(self) -> None:
        runs = {'99': history_run(99, status='in_progress', conclusion=None),
                '98': history_run(98, conclusion='cancelled'), '97': history_run(97, workflow_id=6),
                '96': history_run(96, conclusion='failure'), '95': history_run(95, event='push'),
                '93': history_run(93), '90': history_run(90), '120': history_run(120)}
        artifacts = [history_artifact(1, 90), history_artifact(2, 93), history_artifact(3, 95), history_artifact(4, 96),
                     history_artifact(5, 97), history_artifact(6, 98), history_artifact(7, 99), history_artifact(8, 120),
                     history_artifact(9, 94, expired=True), history_artifact(10, 98, name='allure-history-3-pr-7'),
                     history_artifact(11, 98), history_artifact(12, 92, workflow_run={'id': 92, 'repository_id': 1,
                                                                                    'head_repository_id': 2})]
        outcome = self.select({'runs': runs, 'artifacts': artifacts})
        self.assertEqual(outcome['failures'], [])
        self.assertEqual(outcome['outputs']['found'], 'true')
        self.assertEqual(outcome['outputs']['source-run-id'], '93')
        self.assertEqual(json.loads(outcome['outputs']['artifact_manifest']), [{'name': 'allure-history-3-pr-42', 'id': 2}])
        inspected = [request['run_id'] for request in outcome['requests'] if request['operation'] == 'getWorkflowRun']
        self.assertEqual(inspected, [99, 98, 97, 96, 95, 93])

    def test_forged_artifact_floods_cost_one_lookup_per_run_and_fork_runs_none(self) -> None:
        runs = {'99': history_run(99, status='in_progress', conclusion=None), '98': history_run(98, event='pull_request')}
        forged = [history_artifact(index, 98) for index in range(100, 400)]
        forked = [history_artifact(index, 97, workflow_run={'id': 97, 'repository_id': 1, 'head_repository_id': 2})
                  for index in range(400, 700)]
        outcome = self.select({'runs': runs, 'artifacts': forged + forked})
        self.assertEqual(outcome['outputs']['found'], 'false')
        inspected = [request['run_id'] for request in outcome['requests'] if request['operation'] == 'getWorkflowRun']
        self.assertEqual(inspected, [99, 98])

    def test_access_errors_and_oversized_history_are_not_reported_as_missing_history(self) -> None:
        denied = self.select({'artifacts': [history_artifact(2, 93)], 'denied': True})
        self.assertIn('Resource not accessible', denied['error'])
        self.assertNotEqual(denied['outputs'].get('found'), 'true')
        self.assertEqual(denied['notices'], [])
        oversized = self.select({'runs': {'99': history_run(99), '93': history_run(93)},
                                 'artifacts': [history_artifact(2, 93, size_in_bytes=52428801)]})
        self.assertIn('exceeds 50 MiB', oversized['failures'][0])
        self.assertEqual(oversized['outputs']['found'], 'false')

    def test_history_path_must_be_a_dedicated_workspace_relative_jsonl(self) -> None:
        for unsafe in ['/tmp/history.jsonl', '../history.jsonl', 'history.jsonl', 'allure-history/../x.jsonl',
                       'allure-report/history.jsonl', '.allure-input/history.jsonl', 'allure-history/history.json',
                       'allure-history/-x.jsonl', 'allure history/history.jsonl']:
            outcome = self.select({}, history_path=unsafe)
            self.assertTrue(outcome['failures'], unsafe)
            self.assertEqual([request for request in outcome['requests'] if request['operation'] == 'repo-artifacts'], [])
        self.assertTrue(self.select({}, pr_number='')['failures'])
        for invalid in (0, 'x'):
            self.assertTrue(self.select({'source_workflow_id': invalid})['failures'], invalid)

    def test_history_streams_are_separated_by_source_workflow(self) -> None:
        runs = {'99': history_run(99, status='in_progress', conclusion=None), '93': history_run(93)}
        outcome = self.select({'runs': runs, 'source_workflow_id': 4,
                               'artifacts': [history_artifact(2, 93, name='allure-history-3-pr-42')]})
        self.assertEqual(outcome['outputs']['artifact-name'], 'allure-history-4-pr-42')
        self.assertEqual(outcome['outputs']['found'], 'false')

    def test_pages_download_materializes_a_report_not_results(self) -> None:
        # Regression guard: the generated report has no *-result.json, so the Pages download must not
        # run the results-at-root guard that the component download relies on.
        download = next(step for step in PAGES['jobs']['pages']['steps'] if step.get('name') == 'Safely download generated report')
        self.assertEqual(download['env']['MATERIALIZE_CONTENT'], 'report')
        self.assertNotIn('MATERIALIZE_CONTENT', next(
            step for step in CORE['jobs']['download']['steps'] if step.get('name') == 'Download, preflight, and merge Allure results'
        )['env'])

    def test_restore_steps_are_gated_bounded_and_read_only(self) -> None:
        names = [step.get('name') for step in CORE['jobs']['generate']['steps']]
        self.assertLess(names.index('Install restored Allure history'), names.index('Build report without write privileges'))
        self.assertLess(names.index('Build report without write privileges'), names.index('Upload updated Allure history'))
        self.assertEqual(CORE['jobs']['generate']['permissions'], {'actions': 'read', 'contents': 'read'})
        restore = generate_step('Restore previous Allure history')
        self.assertEqual(restore['run'], 'python .toolkit/modules/allure/template/.github/allure/safe_extract.py.jinja')
        self.assertEqual(restore['env']['ARTIFACT_MANIFEST'], '${{ steps.history.outputs.artifact_manifest }}')
        self.assertNotIn('MATERIALIZE_ROOT', restore['env'])
        self.assertEqual(generate_step('Install restored Allure history')['env']['EXPANDED_ROOT'], restore['env']['OUTPUT_ROOT'])
        for name in ['Check out trusted toolkit extractor', 'Restore previous Allure history', 'Install restored Allure history']:
            self.assertEqual(next(step for step in CORE['jobs']['generate']['steps'] if step.get('name') == name)['if'],
                             "${{ steps.history.outputs.found == 'true' }}")
        upload = generate_step('Upload updated Allure history')
        self.assertEqual(upload['with']['name'], '${{ steps.history.outputs.artifact-name }}')
        self.assertEqual(upload['with']['path'], '${{ inputs.history-path }}')
        self.assertIn("steps.updated.outputs.present == 'true'", upload['if'])
        self.assertEqual(CORE[True]['workflow_call']['inputs']['history-path']['default'], '')

    def run_install(self, expanded: dict[str, str], checkout: dict[str, str | None] | None = None,
                    history_path: str = 'allure-history/history.jsonl') -> tuple[subprocess.CompletedProcess, Path]:
        step = generate_step('Install restored Allure history')
        root = Path(tempfile.mkdtemp(prefix='allure-history-install-'))
        self.addCleanup(shutil.rmtree, root)
        workspace, temporary = root / 'workspace', root / 'expanded'
        for base, files in ((temporary, expanded), (workspace, checkout or {})):
            base.mkdir(parents=True, exist_ok=True)
            for relative, content in files.items():
                target = base / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if content is None:
                    target.symlink_to(root)
                else:
                    target.write_text(content)
        env = dict(os.environ, HISTORY_PATH=history_path, EXPANDED_ROOT=str(temporary), SOURCE_RUN_ID='93',
                   GITHUB_OUTPUT=str(root / 'github-output'))
        result = subprocess.run(['python3', '-c', step['run']], cwd=workspace, env=env, text=True,
                                capture_output=True, timeout=15, check=False)
        return result, root

    def test_restored_history_must_be_one_regular_jsonl_file(self) -> None:
        valid, root = self.run_install({'history.jsonl': '{"uuid": "a"}\n\n{"uuid": "b"}\n'})
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertIn('from history artifact from run 93', valid.stdout)
        self.assertEqual((root / 'workspace/allure-history/history.jsonl').read_text(), '{"uuid": "a"}\n\n{"uuid": "b"}\n')
        self.assertRegex((root / 'github-output').read_text(), r'^sha256=[0-9a-f]{64}\n$')
        corrupted, _ = self.run_install({'history.jsonl': '{"uuid": "a"}\n{"uuid":\n'})
        self.assertIn('line 2', corrupted.stderr)
        self.assertNotEqual(corrupted.returncode, 0)
        not_object, _ = self.run_install({'history.jsonl': '[1, 2]\n'})
        self.assertIn('is not a JSON object', not_object.stderr)
        extra, root = self.run_install({'history.jsonl': '{}\n', 'run.sh': 'exit 0\n'})
        self.assertIn('expected only', extra.stderr)
        self.assertFalse((root / 'workspace/allure-history').exists())
        renamed, _ = self.run_install({'other.jsonl': '{}\n'})
        self.assertIn('expected only history.jsonl', renamed.stderr)

    def test_restore_never_deletes_or_overwrites_checked_out_files(self) -> None:
        sibling, root = self.run_install({'history.jsonl': '{}\n'},
                                         {'tools/allure/allurerc.mjs': 'export default {};\n'},
                                         history_path='tools/allure/history.jsonl')
        self.assertEqual(sibling.returncode, 0, sibling.stderr)
        self.assertEqual((root / 'workspace/tools/allure/allurerc.mjs').read_text(), 'export default {};\n')
        self.assertEqual((root / 'workspace/tools/allure/history.jsonl').read_text(), '{}\n')
        existing, root = self.run_install({'history.jsonl': '{}\n'}, {'allure-history/history.jsonl': 'committed\n'})
        self.assertIn('already exists', existing.stderr)
        self.assertEqual((root / 'workspace/allure-history/history.jsonl').read_text(), 'committed\n')
        linked, root = self.run_install({'history.jsonl': '{}\n'}, {'allure-history': None})
        self.assertIn('Unsafe history-path ancestor', linked.stderr)
        self.assertEqual(list(root.glob('history.jsonl')), [])

    def run_check(self, setup, restored_sha256: str = '') -> tuple[subprocess.CompletedProcess, str]:
        step = generate_step('Check updated Allure history')
        workspace = Path(tempfile.mkdtemp(prefix='allure-history-check-'))
        self.addCleanup(shutil.rmtree, workspace)
        setup(workspace)
        output = workspace / 'github-output'
        env = dict(os.environ, HISTORY_PATH='allure-history/history.jsonl', GITHUB_OUTPUT=str(output),
                   RESTORED_SHA256=restored_sha256)
        result = subprocess.run(['bash', '-c', step['run']], cwd=workspace, env=env, text=True,
                                capture_output=True, timeout=15, check=False)
        return result, output.read_text() if output.exists() else ''

    def test_persistence_respects_disabled_history_and_rejects_symlinks(self) -> None:
        def written(workspace: Path) -> None:
            (workspace / 'allure-history').mkdir()
            (workspace / 'allure-history/history.jsonl').write_text('{}\n')
        result, output = self.run_check(written)
        self.assertEqual((result.returncode, output), (0, 'present=true\n'))
        self.assertNotIn('unchanged', result.stdout)
        unchanged = hashlib.sha256(b'{}\n').hexdigest()
        result, output = self.run_check(written, restored_sha256=unchanged)
        self.assertEqual((result.returncode, output), (0, 'present=true\n'))
        self.assertIn('left the restored history at allure-history/history.jsonl unchanged', result.stdout)
        result, output = self.run_check(written, restored_sha256='0' * 64)
        self.assertNotIn('unchanged', result.stdout)
        result, output = self.run_check(lambda workspace: None)
        self.assertEqual((result.returncode, output), (0, 'present=false\n'))
        self.assertIn('Allure wrote no history', result.stdout)

        def linked(workspace: Path) -> None:
            (workspace / 'allure-history').mkdir()
            (workspace / 'allure-history/history.jsonl').symlink_to('/etc/hosts')
        result, output = self.run_check(linked)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(output, '')

    def test_template_config_and_caller_share_one_history_path(self) -> None:
        config = (ROOT / 'modules/allure/template/.github/allure/allurerc.mjs.jinja').read_text()
        self.assertIn('historyPath: "./allure-history/history.jsonl",', config)
        self.assertIn('historyLimit: 20,', config)
        self.assertNotIn('appendHistory', config)
        legacy = yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())
        self.assertEqual(legacy[True]['workflow_call']['inputs']['history-path']['default'], '')
        self.assertEqual(legacy['jobs']['report']['with']['history-path'], '${{ inputs.history-path }}')


def concurrency_group(text: str, values: dict[str, str]) -> str:
    group = yaml.safe_load(text)['concurrency']['group']
    return re.sub(r'\$\{\{\s*([^}]+?)\s*\}\}', lambda match: values[match.group(1)], group)


class AllureConcurrencyTests(TestCase):
    """A report triggered by one source workflow must not cancel the report of another source workflow."""

    def groups(self, trigger: int, source_path: str, branch: str = 'feature') -> dict[str, str]:
        values = {'github.event.workflow_run.workflow_id': str(trigger),
                  'github.event.workflow_run.head_repository.id': '1',
                  'github.event.workflow_run.head_branch': branch,
                  'inputs.source-workflow-path': source_path}
        caller = jinja2.Environment().from_string(
            (ROOT / 'modules/allure/template/.github/workflows/allure-report.yml.jinja').read_text()).render(
            toolkit_version='v99.0.0', allure_mode='external', allure_external_workflow_name='Run tests',
            allure_external_workflow_path='.github/workflows/test.yml', allure_external_artifact_prefix='allure-results-',
            allure_external_artifact_min_count=1, allure_external_artifact_max_count=7, allure_categories_file='',
            allure_publish_pages=False, allure_pages_url='')
        return {'caller': concurrency_group(caller, values),
                'core': concurrency_group(CORE_PATH.read_text(), values),
                'legacy': concurrency_group((ROOT / '.github/workflows/allure-publisher.yml').read_text(), values)}

    def test_sibling_sources_never_share_a_cancelling_group(self) -> None:
        validate, run_tests = 11, 12
        validate_report = self.groups(validate, '.github/workflows/validate.yml')
        run_tests_report = self.groups(run_tests, '.github/workflows/test.yml')
        validate_call_on_run_tests = self.groups(run_tests, '.github/workflows/validate.yml')
        for level in ('caller', 'core', 'legacy'):
            self.assertNotEqual(validate_report[level], run_tests_report[level], level)
        self.assertNotEqual(validate_call_on_run_tests['core'], run_tests_report['core'])
        self.assertNotEqual(validate_call_on_run_tests['core'], validate_report['core'])

    def test_newer_commit_of_the_same_source_still_supersedes_the_older_report(self) -> None:
        first = self.groups(12, '.github/workflows/test.yml')
        self.assertEqual(first, self.groups(12, '.github/workflows/test.yml'))
        self.assertNotEqual(first['core'], self.groups(12, '.github/workflows/test.yml', branch='other')['core'])
        for source in (CORE, yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())):
            self.assertTrue(source['concurrency']['cancel-in-progress'])

    def test_publications_of_one_repository_wait_for_each_other(self) -> None:
        # Regression guard: two publications that both remove the oldest report cannot be rebased onto each other.
        job = PAGES['jobs']['pages']
        self.assertEqual(job['concurrency'], {'group': 'allure-pages-branch', 'queue': 'max'})
        self.assertNotEqual(job['concurrency']['group'], PAGES['concurrency']['group'])


class AllureCallerContracts(TestCase):
    def test_generated_variants_delegate_exact_inputs_and_no_broad_token(self) -> None:
        template = jinja2.Environment().from_string((ROOT / 'modules/allure/template/.github/workflows/allure-report.yml.jinja').read_text())
        with tempfile.TemporaryDirectory(prefix='allure-callers-') as directory:
            for component in [False, True]:
                for pages in [False, True]:
                    for publisher in ['action', 'plugin']:
                        for name in ['Validate', 'Run tests', 'CI: build', 'A "quoted" name', 'Workflow with spaces']:
                            for category in ['', '.github/allure/categories.json']:
                                text = template.render(toolkit_version='v99.0.0',
                                    allure_mode='component' if component else 'external',
                                    allure_external_workflow_name=name, allure_external_workflow_path='.github/workflows/test.yml',
                                    allure_external_artifact_prefix='external-allure-', allure_external_artifact_min_count=2,
                                    allure_external_artifact_max_count=7, allure_categories_file=category,
                                    allure_publish_pages=pages, allure_pages_url='https://example.org/reports',
                                    allure_pages_publisher=publisher)
                                data = yaml.safe_load(text); jobs = data['jobs']; report = jobs['report']
                                self.assertEqual(set(jobs), {'report', 'pages'} if pages else {'report'})
                                self.assertTrue(all('steps' not in job and 'secrets' not in job for job in jobs.values()))
                                self.assertEqual(report['uses'], 'quokkify/ci-kit/.github/workflows/allure-publisher-core.yml@v99.0.0')
                                self.assertEqual(report['permissions'], {'actions': 'read', 'contents': 'read', 'pull-requests': 'write'})
                                self.assertEqual(report['with'], {
                                    'source-workflow': 'Validate' if component else name,
                                    'source-workflow-path': '.github/workflows/validate.yml' if component else '.github/workflows/test.yml',
                                    'artifact-prefix': 'allure-results-' if component else 'external-allure-',
                                    'artifact-mode': 'component' if component else 'external', 'minimum-artifacts': 1 if component else 2,
                                    'maximum-artifacts': 50 if component else 7, 'skip-empty-artifacts': not component,
                                    'config-file': '.github/allure/allurerc.mjs', 'categories-file': category,
                                    'publish-pages': pages, 'managed-pages-layout': True,
                                    'history-path': 'allure-history/history.jsonl',
                                    'pages-url': 'https://example.org/reports' if pages else ''})
                                if pages:
                                    self.assertEqual(jobs['pages']['permissions'], {'actions': 'read', 'contents': 'write', 'pull-requests': 'read'})
                                    self.assertTrue(jobs['pages']['with']['managed-pages-layout'])
                                    self.assertEqual(jobs['pages']['with']['pr-number'], '${{ needs.report.outputs.pr-number }}')
                                    self.assertEqual(jobs['pages']['with'].get('publisher'), 'plugin' if publisher == 'plugin' else None)
                                path = Path(directory) / 'allure.yml'; path.write_text(text)
                                self.assertIsNotNone(shutil.which('actionlint'), 'actionlint is required for rendered callers')
                                subprocess.run(['actionlint', str(path)], capture_output=True, text=True, timeout=15, check=True)

    def test_external_source_reports_from_the_external_workflow(self) -> None:
        copier = shutil.which('copier')
        self.assertIsNotNone(copier, 'Copier is required for generated workflow regression coverage')
        answers = {
            'module': 'allure', 'project_name': 'fixture-mixed', 'toolkit_version': 'v1.0.0',
            'allure_source': 'external', 'allure_external_workflow_name': 'Run tests',
            'allure_external_workflow_path': '.github/workflows/test.yml', 'allure_external_artifact_prefix': 'allure-results-',
            'allure_external_artifact_min_count': 2, 'allure_external_artifact_max_count': 9,
        }
        with tempfile.TemporaryDirectory(prefix='allure-external-') as directory:
            source = Path(directory) / 'template-source'
            shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns('.git', '.worktrees', '__pycache__', 'node_modules'))
            data = Path(directory) / 'answers.yml'
            data.write_text(yaml.safe_dump(answers))
            destination = Path(directory) / 'consumer'
            subprocess.run([copier, 'copy', '--defaults', '--data-file', str(data), str(source), str(destination)],
                           check=True, capture_output=True, text=True)
            report = yaml.safe_load((destination / '.github/workflows/allure-report.yml').read_text())['jobs']['report']['with']
            self.assertEqual((report['source-workflow'], report['source-workflow-path'], report['artifact-mode']),
                             ('Run tests', '.github/workflows/test.yml', 'external'))
            self.assertEqual((report['minimum-artifacts'], report['maximum-artifacts']), (2, 9))
            recorded = yaml.safe_load((destination / '.copier-answers.allure.yml').read_text())
            self.assertEqual(recorded['allure_source'], 'external')

    def test_pyramid_inputs_are_opt_in_and_forwarded_with_the_action_contract(self) -> None:
        wrapper = yaml.safe_load((ROOT / 'actions/allure-report/action.yml').read_text())['inputs']
        legacy = yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())
        names = sorted(name for name in wrapper if name.startswith('pyramid-'))
        self.assertIn('pyramid-enabled', names)
        builder = next(step for step in CORE['jobs']['generate']['steps'] if step.get('name') == 'Build report without write privileges')
        for workflow in [CORE, legacy]:
            inputs = workflow[True]['workflow_call']['inputs']
            self.assertEqual(sorted(name for name in inputs if name.startswith('pyramid-')), names)
            for name in names:
                # Defaults mirror the action; the wrapper pins a policy path the reusable workflow leaves unset.
                expected = '' if name == 'pyramid-policy-path' else wrapper[name]['default']
                self.assertEqual(str(inputs[name]['default']).lower(), str(expected).lower(), name)
                self.assertFalse(inputs[name]['required'])
        self.assertIs(CORE[True]['workflow_call']['inputs']['pyramid-enabled']['default'], False)
        derived = {'pyramid-source-run-id': 'github.event.workflow_run.id',
                   'pyramid-head-sha': 'github.event.workflow_run.head_sha'}
        for name in names:
            expected = f'${{{{ inputs.{name} || {derived[name]} }}}}' if name in derived else f'${{{{ inputs.{name} }}}}'
            self.assertEqual(builder['with'][name], expected)
            self.assertEqual(legacy['jobs']['report']['with'][name], f'${{{{ inputs.{name} }}}}')

    def test_core_permissions_token_and_legacy_api_pages_layout_are_preserved(self) -> None:
        self.assertTrue(all('write' not in job['permissions'].values() or job == CORE['jobs']['comment'] for job in CORE['jobs'].values()))
        self.assertTrue(all(job['permissions'].get('contents') != 'write' for job in CORE['jobs'].values()))
        for source in [CORE, PAGES]:
            self.assertFalse(source[True]['workflow_call']['secrets']['github-token']['required'])
            for job in source['jobs'].values():
                for step in job['steps']:
                    token = step.get('with', {}).get('github-token')
                    if token:
                        self.assertEqual(token, '${{ secrets.github-token || github.token }}')
                    if step.get('name') == 'Check out trusted toolkit extractor':
                        self.assertEqual(step['with']['repository'], '${{ job.workflow_repository }}')
                        self.assertEqual(step['with']['ref'], '${{ job.workflow_sha }}')
        legacy = yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())
        api = legacy[True]['workflow_call']['inputs']
        for name in ['source-workflow', 'source-workflow-path', 'artifact-prefix', 'minimum-artifacts', 'maximum-artifacts',
                     'config-file', 'categories-file', 'pages-url', 'publish-pages', 'pages-destination-directory']:
            self.assertIn(name, api)
        self.assertEqual(api['artifact-mode']['default'], 'external')
        self.assertFalse(api['managed-pages-layout']['default'])
        self.assertEqual(legacy['jobs']['report']['uses'], './.github/workflows/allure-publisher-core.yml')
        self.assertEqual(legacy['jobs']['pages']['uses'], './.github/workflows/allure-pages.yml')
        self.assertEqual(PAGES_STEPS['Publish Allure HTML to GitHub Pages']['with']['publish-dir'],
                         "${{ inputs.managed-pages-layout && 'allure-report' || 'allure-report/allure-report' }}")
        builder = next(step for step in CORE['jobs']['generate']['steps'] if step.get('name') == 'Build report without write privileges')
        self.assertEqual(builder['with']['comment-marker'], MARKER)

    def test_released_template_fresh_copies_bind_the_selected_tag_and_updates_preserve_answers(self) -> None:
        copier = shutil.which('copier')
        self.assertIsNotNone(copier, 'Copier is a required release migration test dependency')
        with tempfile.TemporaryDirectory(prefix='allure-release-default-') as directory:
            source = Path(directory) / 'source'
            shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns('.git', '__pycache__', 'node_modules'))
            def git(args, cwd=source):
                subprocess.run(['git', '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', *args],
                               cwd=cwd, capture_output=True, text=True, check=True, timeout=30)
            git(['init', '--quiet']); git(['add', '.']); git(['commit', '-qm', 'fixture']); git(['tag', 'v9.1.0'])
            for explicit in [False, True]:
                target = Path(directory) / ('explicit' if explicit else 'automatic')
                command = [copier, 'copy', '--defaults', '--data', 'module=allure']
                if explicit:
                    command += ['--vcs-ref', 'v9.1.0']
                subprocess.run([*command, str(source), str(target)], check=True, capture_output=True, text=True, timeout=30)
                answers = yaml.safe_load((target / '.copier-answers.allure.yml').read_text())
                self.assertEqual(answers['_commit'], 'v9.1.0')
                self.assertEqual(answers['toolkit_version'], 'v9.1.0')
                self.assertIn('allure-publisher-core.yml@v9.1.0', (target / '.github/workflows/allure-report.yml').read_text())
            target = Path(directory) / 'explicit'
            git(['init', '--quiet'], cwd=target); git(['add', '.'], cwd=target); git(['commit', '-qm', 'consumer'], cwd=target)
            (source / 'README.md').write_text((source / 'README.md').read_text() + '\nFixture second release.\n')
            git(['add', '.']); git(['commit', '-qm', 'second release']); git(['tag', 'v9.2.0'])
            subprocess.run([copier, 'update', '--defaults', '-a', '.copier-answers.allure.yml', '--vcs-ref', 'v9.2.0',
                            '--data', 'toolkit_version=v9.2.0'],
                           cwd=target, check=True, capture_output=True, text=True, timeout=30)
            answers = yaml.safe_load((target / '.copier-answers.allure.yml').read_text())
            self.assertEqual(answers['_commit'], 'v9.2.0')
            self.assertEqual(answers['toolkit_version'], 'v9.2.0')

    def test_validator_contracts_retain_executable_negative_probes(self) -> None:
        tree = ast.parse((ROOT / 'scripts/validate.py').read_text())
        names = {'allure_publisher_workflow_errors', 'allure_publisher_negative_probes', 'allure_pages_workflow_errors', 'allure_legacy_wrapper_errors',
                 'allure_pages_negative_probes'}
        selected = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names], type_ignores=[])
        import re
        namespace = {'ROOT': ROOT, 'Path': Path, 'yaml': yaml, 're': re, 'tempfile': tempfile, 'json': json,
                     'RESOLVE_SCRIPT_ACTION': 'actions/github-script', 'GENERATE_REPORT_ACTION': 'quokkify/allure-report-action'}
        exec(compile(selected, '<allure-validators>', 'exec'), namespace)
        self.assertEqual(namespace['allure_publisher_workflow_errors'](CORE_PATH), [])
        self.assertEqual(namespace['allure_publisher_negative_probes'](CORE_PATH), [])
        self.assertEqual(namespace['allure_pages_workflow_errors'](PAGES_PATH), [])
        self.assertEqual(namespace['allure_pages_negative_probes'](PAGES_PATH), [])
        self.assertEqual(namespace['allure_legacy_wrapper_errors'](ROOT / '.github/workflows/allure-publisher.yml'), [])
        wrapper = yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())
        del wrapper['jobs']['pages']['with']['publisher']
        with tempfile.TemporaryDirectory() as directory:
            mutated = Path(directory) / 'allure-publisher.yml'
            mutated.write_text(yaml.safe_dump(wrapper))
            self.assertIn('Allure legacy Pages must forward the publisher input', namespace['allure_legacy_wrapper_errors'](mutated))


PAGES_STEPS = {step.get('name'): step for step in PAGES['jobs']['pages']['steps']}
FRESH = "steps.freshness.outputs.fresh == 'true' && steps.publication.outputs.fresh == 'true'"
PREPARE_STEPS = ('Set up Node.js for the Pages publisher', 'Install pinned Pages publisher')
PUBLISH_STEPS = ('Publish Allure HTML to GitHub Pages', 'Publish Allure HTML with the plugin command')
PUBLISHER_LOCK = ROOT / 'tools/allure-gh-pages/package-lock.json'
PUBLISHER_PACKAGE = '@quokkify/allure-plugin-gh-pages'


def publisher_pin_errors(manifest: dict, lock: dict) -> list[str]:
    """Derive the expected pin from package.json so a Renovate bump needs no test edit."""
    errors: list[str] = []
    if manifest.get('private') is not True:
        errors.append('manifest must be private')
    if set(manifest.get('dependencies', {})) != {PUBLISHER_PACKAGE}:
        return errors + ['manifest must depend on exactly the publisher package']
    version = manifest['dependencies'][PUBLISHER_PACKAGE]
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        errors.append(f'dependency must be an exact version, got {version!r}')
    packages = {name: value for name, value in lock.get('packages', {}).items() if name}
    key = f'node_modules/{PUBLISHER_PACKAGE}'
    if set(packages) != {key}:
        return errors + ['lock must install exactly the publisher package']
    entry = packages[key]
    name = PUBLISHER_PACKAGE.split('/')[1]
    if entry.get('version') != version:
        errors.append('lock version must equal the manifest version')
    if entry.get('resolved') != f'https://registry.npmjs.org/{PUBLISHER_PACKAGE}/-/{name}-{version}.tgz':
        errors.append('lock resolved URL must be the npm registry tarball of that version')
    if not re.fullmatch(r'sha512-[A-Za-z0-9+/]+={0,2}', str(entry.get('integrity', ''))):
        errors.append('lock integrity must be sha512')
    return errors


class AllurePagesPublisherInputTests(TestCase):
    """Regression guards for the opt-in `publisher` input of the privileged Pages job."""

    def test_pages_publisher_input_defaults_to_the_action(self) -> None:
        spec = PAGES[True]['workflow_call']['inputs']['publisher']
        self.assertEqual((spec['type'], spec['default'], spec.get('required', False)), ('string', 'action', False))

    def test_keep_defaults_to_no_pruning_and_the_wrapper_forwards_it(self) -> None:
        wrapper = yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())
        for workflow in (PAGES, wrapper):
            spec = workflow[True]['workflow_call']['inputs']['keep']
            self.assertEqual((spec['type'], spec['default'], spec.get('required', False)), ('number', 0, False))
        self.assertEqual(wrapper['jobs']['pages']['with']['keep'], '${{ inputs.keep }}')

    def test_plugin_publisher_installs_from_the_toolkit_lock_without_a_token(self) -> None:
        install = PAGES_STEPS['Install pinned Pages publisher']
        self.assertEqual(install['working-directory'], '.toolkit/tools/allure-gh-pages')
        self.assertEqual(install['run'], 'npm ci --ignore-scripts')
        self.assertNotIn('env', install)
        self.assertNotIn('with', install)
        publish = PAGES_STEPS['Publish Allure HTML with the plugin command']
        self.assertEqual(set(publish['env']), {'GITHUB_TOKEN', 'PUBLISH_DIR', 'DESTINATION_DIR', 'KEEP'})
        self.assertEqual(publish['env'], {
            'GITHUB_TOKEN': '${{ secrets.github-token || github.token }}',
            'PUBLISH_DIR': "${{ inputs.managed-pages-layout && 'allure-report' || 'allure-report/allure-report' }}",
            'DESTINATION_DIR': '${{ inputs.pages-destination-directory }}',
            'KEEP': '${{ inputs.keep }}'})
        self.assertNotIn('${{', publish['run'])
        self.assertIn('--keep "$KEEP"', publish['run'])
        setup = PAGES_STEPS['Set up Node.js for the Pages publisher']
        self.assertRegex(setup['uses'], r'^actions/setup-node@[0-9a-f]{40}$')
        self.assertEqual(setup['with'], {'node-version': '>=22.18 <23', 'package-manager-cache': False})
        self.assertNotIn('env', setup)

    def test_each_publisher_runs_only_its_own_steps_and_only_when_fresh(self) -> None:
        self.assertEqual(PAGES_STEPS['Publish Allure HTML to GitHub Pages']['if'],
                         "${{ " + FRESH + " && inputs.publisher == 'action' }}")
        self.assertEqual(PAGES_STEPS['Publish Allure HTML with the plugin command']['if'],
                         "${{ " + FRESH + " && inputs.publisher == 'plugin' }}")
        for name in PREPARE_STEPS:
            self.assertEqual(PAGES_STEPS[name]['if'], "${{ steps.freshness.outputs.fresh == 'true' && inputs.publisher == 'plugin' }}")
        names = [step.get('name') for step in PAGES['jobs']['pages']['steps']]
        recheck = names.index('Revalidate source immediately before publication')
        self.assertEqual(names[recheck - 2:recheck], list(PREPARE_STEPS))
        self.assertEqual(names[recheck + 1:], list(PUBLISH_STEPS))

    def test_action_publisher_step_is_otherwise_unchanged(self) -> None:
        step = PAGES_STEPS['Publish Allure HTML to GitHub Pages']
        self.assertEqual(step['uses'], 'quokkify/gh-pages-subdir-action@8b3b829924b615e6f7f600925173dea2b8e2c9ad')
        self.assertEqual(step['with'], {
            'token': '${{ secrets.github-token || github.token }}',
            'publish-dir': "${{ inputs.managed-pages-layout && 'allure-report' || 'allure-report/allure-report' }}",
            'destination-dir': '${{ inputs.pages-destination-directory }}',
            'retention-count': '${{ inputs.keep }}'})

    def test_only_the_publish_steps_sit_between_the_final_recheck_and_the_push(self) -> None:
        names = [step.get('name') for step in PAGES['jobs']['pages']['steps']]
        recheck = names.index('Revalidate source immediately before publication')
        self.assertEqual(names[recheck + 1:], list(PUBLISH_STEPS))
        for name in PREPARE_STEPS:
            self.assertLess(names.index(name), recheck)
            self.assertGreater(names.index(name), names.index('Safely download generated report'))

    def test_unknown_publisher_fails_before_any_download(self) -> None:
        first = PAGES['jobs']['pages']['steps'][0]
        self.assertEqual(first['name'], 'Validate publisher input')
        self.assertNotIn('if', first)
        self.assertNotIn('uses', first)
        self.assertEqual(first['env'], {'PUBLISHER': '${{ inputs.publisher }}'})
        self.assertNotIn('${{', first['run'])
        results = {}
        for value in ('action', 'plugin', 'other', 'Plugin', ''):
            done = subprocess.run(['bash', '-c', first['run']], env={**os.environ, 'PUBLISHER': value},
                                  capture_output=True, text=True, timeout=30)
            results[value] = done.returncode
        self.assertEqual(results, {'action': 0, 'plugin': 0, 'other': 1, 'Plugin': 1, '': 1})

    def test_pages_permissions_are_unchanged(self) -> None:
        self.assertEqual(PAGES['jobs']['pages']['permissions'],
                         {'actions': 'read', 'contents': 'write', 'pull-requests': 'read'})

    def test_wrapper_forwards_the_publisher(self) -> None:
        wrapper = yaml.safe_load((ROOT / '.github/workflows/allure-publisher.yml').read_text())
        spec = wrapper[True]['workflow_call']['inputs']['publisher']
        self.assertEqual((spec['type'], spec['default'], spec.get('required', False)), ('string', 'action', False))
        self.assertEqual(wrapper['jobs']['pages']['with']['publisher'], '${{ inputs.publisher }}')

    def test_pinned_publisher_lock_names_one_exact_package(self) -> None:
        lock = json.loads(PUBLISHER_LOCK.read_text())
        manifest = json.loads((PUBLISHER_LOCK.parent / 'package.json').read_text())
        self.assertEqual(publisher_pin_errors(manifest, lock), [])

    def test_publisher_pin_check_rejects_unpinned_or_unverifiable_locks(self) -> None:
        # Mutations prove the derived check is real; a Renovate bump changes none of these properties.
        lock = json.loads(PUBLISHER_LOCK.read_text())
        manifest = json.loads((PUBLISHER_LOCK.parent / 'package.json').read_text())
        key = f'node_modules/{PUBLISHER_PACKAGE}'

        def mutated(change) -> list[str]:
            return publisher_pin_errors(*change(copy.deepcopy(manifest), copy.deepcopy(lock)))

        def range_version(m, l):
            m['dependencies'][PUBLISHER_PACKAGE] = '^' + m['dependencies'][PUBLISHER_PACKAGE]
            return m, l

        def other_registry(m, l):
            l['packages'][key]['resolved'] = 'https://example.invalid/pkg.tgz'
            return m, l

        def no_integrity(m, l):
            del l['packages'][key]['integrity']
            return m, l

        def extra_package(m, l):
            l['packages']['node_modules/extra'] = {'version': '1.0.0'}
            return m, l

        for change in (range_version, other_registry, no_integrity, extra_package):
            with self.subTest(change=change.__name__):
                self.assertNotEqual(mutated(change), [])


PAGES_DATA = {'module': 'allure', 'toolkit_version': 'v99.0.0', 'project_name': 'fixture',
              'allure_publish_pages': 'true', 'allure_pages_url': 'https://example.github.io/repo'}
CALLER = '.github/workflows/allure-report.yml'
ANSWERS_FILE = '.copier-answers.allure.yml'
DEFAULT_CALLER_GOLDEN = ROOT / 'tests/fixtures/allure-pages-publisher/allure-report-pages-default.yml'


def copier_update(repo: Path, *data: str) -> None:
    done = subprocess.run(
        [shutil.which('copier'), 'update', '--trust', '--defaults', '--quiet', '-a', ANSWERS_FILE, '--vcs-ref', 'v99.0.0',
         *[arg for item in data for arg in ('-d', item)]],
        cwd=repo, capture_output=True, text=True, env={**os.environ, **GIT_ENV})
    if done.returncode:
        raise AssertionError(done.stderr or done.stdout)


class AllurePagesPublisherAnswerTests(TestCase):
    """Regression guards for the opt-in `allure_pages_publisher` Copier answer."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.template = shared_template_repo()

    def caller(self, **extra: str) -> bytes:
        return render_tree(self.template, None, {**PAGES_DATA, **extra})[CALLER]

    def rendered_repo(self, **extra: str) -> Path:
        dest = mkdtemp('allure-answer-')
        run_copier(self.template, dest, '-a', ANSWERS_FILE, *[arg for key, value in {**PAGES_DATA, **extra}.items() for arg in ('-d', f'{key}={value}')])
        git(dest, 'init', '-q')
        git(dest, 'add', '-A')
        git(dest, 'commit', '-q', '-m', 'render')
        return dest

    def test_default_publisher_renders_the_caller_byte_for_byte_as_before(self) -> None:
        golden = DEFAULT_CALLER_GOLDEN.read_bytes()
        self.assertEqual(self.caller(), golden)
        self.assertEqual(self.caller(allure_pages_publisher='action'), golden)
        self.assertNotIn(b'      publisher:', golden)

    def test_existing_answers_without_the_key_update_without_changing_the_caller(self) -> None:
        repo = self.rendered_repo()
        answers = repo / ANSWERS_FILE
        lines = answers.read_text().splitlines(keepends=True)
        self.assertEqual([line for line in lines if line.startswith('allure_pages_publisher')], ['allure_pages_publisher: action\n'])
        answers.write_text(''.join(line for line in lines if not line.startswith('allure_pages_publisher')))
        git(repo, 'commit', '-q', '-am', 'consumer answers from before the key existed')
        copier_update(repo)
        self.assertEqual((repo / CALLER).read_bytes(), DEFAULT_CALLER_GOLDEN.read_bytes())

    def test_plugin_publisher_adds_exactly_one_input(self) -> None:
        default, plugin = self.caller(), self.caller(allure_pages_publisher='plugin')
        self.assertEqual(plugin.decode().replace('      publisher: plugin\n', ''), default.decode())
        parsed = yaml.safe_load(plugin)
        self.assertEqual(parsed['jobs']['pages']['with'], {**yaml.safe_load(default)['jobs']['pages']['with'], 'publisher': 'plugin'})
        self.assertEqual(parsed['jobs']['report'], yaml.safe_load(default)['jobs']['report'])

    def test_publisher_answer_is_not_asked_without_pages(self) -> None:
        tree = render_tree(self.template, None, {**PAGES_DATA, 'allure_publish_pages': 'false', 'allure_pages_publisher': 'plugin'})
        self.assertNotIn('allure_pages_publisher', tree[ANSWERS_FILE].decode())
        self.assertNotIn(b'      publisher:', tree[CALLER])
        self.assertNotIn('allure_pages_publisher', render_tree(self.template, None, {**PAGES_DATA, 'allure_publish_pages': 'false'})[ANSWERS_FILE].decode())
        self.assertIn('allure_pages_publisher: plugin', render_tree(self.template, None, {**PAGES_DATA, 'allure_pages_publisher': 'plugin'})[ANSWERS_FILE].decode())

    def test_invalid_publisher_answer_is_rejected(self) -> None:
        for value in ('npm', 'Plugin', ''):
            with self.subTest(value=value):
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    render_tree(self.template, None, {**PAGES_DATA, 'allure_pages_publisher': value})
                self.assertIn('allure_pages_publisher', raised.exception.stdout + raised.exception.stderr)

    def test_switching_the_publisher_updates_without_conflicts_and_back(self) -> None:
        repo = self.rendered_repo()
        original = (repo / CALLER).read_bytes()
        for target in ('plugin', 'action'):
            copier_update(repo, f'allure_pages_publisher={target}')
            self.assertEqual([p.name for p in repo.rglob('*.rej')], [])
            self.assertNotIn(b'<<<<<<<', (repo / CALLER).read_bytes())
            self.assertEqual(b'      publisher: plugin\n' in (repo / CALLER).read_bytes(), target == 'plugin')
            git(repo, 'add', '-A')
            git(repo, 'commit', '-q', '-m', f'switch to {target}')
        self.assertEqual((repo / CALLER).read_bytes(), original)

    def test_keep_is_absent_from_the_caller_unless_it_is_set(self) -> None:
        self.assertEqual(self.caller(allure_pages_keep='0'), DEFAULT_CALLER_GOLDEN.read_bytes())
        for publisher in ('action', 'plugin'):
            with self.subTest(publisher=publisher):
                default = self.caller(allure_pages_publisher=publisher)
                kept = self.caller(allure_pages_publisher=publisher, allure_pages_keep='30')
                self.assertEqual(kept.decode().replace('      keep: 30\n', ''), default.decode())
                self.assertEqual(yaml.safe_load(kept)['jobs']['pages']['with'],
                                 {**yaml.safe_load(default)['jobs']['pages']['with'], 'keep': 30})

    def test_invalid_keep_answer_is_rejected(self) -> None:
        # Copier itself refuses a word where a number is asked, without naming the question.
        for value, reason in (('-1', 'allure_pages_keep'), ('501', 'allure_pages_keep'), ('many', "invalid literal for int() with base 10: 'many'")):
            with self.subTest(value=value):
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    render_tree(self.template, None, {**PAGES_DATA, 'allure_pages_keep': value})
                self.assertIn(reason, raised.exception.stdout + raised.exception.stderr)


if __name__ == '__main__':
    main()
