#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');

const releasePleaseRoot = process.argv[2];
const casesPath = process.argv[3];
if (!releasePleaseRoot || !casesPath) {
  throw new Error('usage: release_please_17_versioning.cjs RELEASE_PLEASE_ROOT CASES_JSON');
}

const load = relative => require(path.join(releasePleaseRoot, relative));
const packageJson = JSON.parse(fs.readFileSync(path.join(releasePleaseRoot, 'package.json'), 'utf8'));
if (packageJson.version !== '17.6.0') {
  throw new Error(`expected release-please 17.6.0, got ${packageJson.version}`);
}

const {parseConventionalCommits} = load('build/src/commit.js');
const {Version} = load('build/src/version.js');
const {DefaultVersioningStrategy} = load('build/src/versioning-strategies/default.js');
const {DefaultChangelogNotes} = load('build/src/changelog-notes/default.js');

const quiet = {warn() {}, error() {}, info() {}, debug() {}, trace() {}};

// Mirrors BaseStrategy.buildReleasePullRequest: no parsed commits or an empty changelog means no release.
async function decide(testCase) {
  // A case may give each message the body of its pull request; preprocessCommitMessage reads only the body.
  const bodies = testCase.prBodies || [];
  const raw = testCase.messages.map((message, index) => ({
    sha: index.toString(16).padStart(40, '0'),
    message,
    files: [],
    pullRequest: typeof bodies[index] === 'string'
      ? {headBranchName: 'x', baseBranchName: 'main', number: index + 1, title: '', body: bodies[index], labels: [], files: []}
      : undefined,
  }));
  const commits = parseConventionalCommits(raw, quiet);
  if (commits.length === 0) {
    return null;
  }
  const strategy = new DefaultVersioningStrategy({bumpMinorPreMajor: testCase.bumpMinorPreMajor, logger: quiet});
  const version = strategy.bump(Version.parse(testCase.last), commits);
  const notes = await new DefaultChangelogNotes().buildNotes(commits, {
    owner: 'acme',
    repository: 'widget',
    version: version.toString(),
    currentTag: `v${version}`,
    changelogSections: testCase.sections,
    commits: [],
  });
  return notes.split('\n').length <= 1 ? null : version.toString();
}

(async () => {
  const cases = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
  const rows = [];
  for (const testCase of cases) {
    rows.push({id: testCase.id, version: await decide(testCase)});
  }
  process.stdout.write(JSON.stringify(rows));
})().catch(error => {
  console.error(error);
  process.exit(1);
});
