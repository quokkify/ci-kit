import assert from 'node:assert/strict';
import test from 'node:test';
import { register, run } from '../dist/index.js';
import { independent } from './independent.mjs';

const kind = 'example.count/v1';
const success = { ok: true, kind, payload: { counts: [42] } };
const command = {
  type: 'command', path: 'example count', produces: kind,
  execute: async () => success,
};
const reporter = {
  type: 'reporter', id: 'plain', accepts: kind,
  render: result => String(result.payload.counts[0]),
};
const plugin = (...capabilities) => ({
  id: 'example', version: '1.0.0', apiMajor: 1, capabilities,
});
const request = {
  command: command.path, input: 'sample',
  reporters: [{ id: reporter.id, required: true }],
};

test('registration rejects ambiguous identities and unsupported contracts', () => {
  let calls = 0;
  const first = plugin({ ...command, execute: async () => { calls++; return success; } }, reporter);
  const other = { ...plugin(), id: 'other' };
  for (const [second, reason] of [
    [plugin(), /duplicate plugin/i],
    [{ ...other, capabilities: [command] }, /duplicate command/i],
    [{ ...other, capabilities: [reporter] }, /duplicate reporter/i],
    [{ ...other, apiMajor: 2 }, /unsupported API major/i],
  ]) {
    assert.throws(() => register([first, second]), reason);
  }
  assert.equal(calls, 0);
});

test('the entire request is checked before invoking the command', async () => {
  let calls = 0;
  const registry = register([plugin(
    { ...command, execute: async () => { calls++; return success; } },
    reporter, { ...reporter, id: 'other', accepts: 'example.count/v2' },
  )]);
  for (const id of ['other', 'missing', 'plain']) {
    const reporters = [...request.reporters, { id, required: false }];
    assert.equal((await run({ ...request, reporters }, registry)).exitCode, 2);
  }
  assert.equal((await run({ ...request, command: 'missing' }, registry)).exitCode, 2);
  assert.equal(calls, 0);
});

for (const required of [true, false]) {
  test(`one frozen result survives reporter failure (required=${required})`, async () => {
    let calls = 0;
    const seen = [];
    const registry = register([plugin(
      { ...command, execute: async input => {
        calls++;
        assert.equal(input, request.input);
        return success;
      } },
      { ...reporter, id: 'broken', render(result) {
        seen.push(result);
        result.payload.counts.push(99);
        return 'unexpected';
      } },
      { ...reporter, render(result) {
        seen.push(result);
        return reporter.render(result);
      } },
    )]);
    const reporters = [{ id: 'broken', required }, ...request.reporters];
    const result = await run({ ...request, reporters }, registry);
    assert.equal(calls, 1);
    assert.equal(result.exitCode, required ? 1 : 0);
    assert.deepEqual(result.failedReporters, ['broken']);
    assert.deepEqual([...result.outputs], [['plain', '42']]);
    assert.equal(seen.length, 2);
    assert.equal(seen[0], seen[1]);
    assert.equal(seen[0], result.outcome);
    assert.ok(Object.isFrozen(seen[0]));
    assert.ok(Object.isFrozen(seen[0].payload.counts));
    assert.equal(Object.isFrozen(success.payload.counts), false);
  });
}

test('invalid outcomes and command errors skip all reporters', async () => {
  let renders = 0;
  for (const [execute, expected] of [
    [async () => ({ ok: false, code: 2, message: 'invalid' }), 2],
    [async () => ({ ok: false, code: 1, message: 'failed' }), 1],
    [async () => { throw new Error('unexpected'); }, 1],
    [async () => ({ ...success, kind: 'example.count/v2' }), 2],
    [async () => ({ ...success, payload: new Map() }), 2],
    [async () => ({ ok: false, code: 0 }), 2],
  ]) {
    const registry = register([plugin({ ...command, execute },
      { ...reporter, render() { renders++; return ''; } })]);
    const result = await run(request, registry);
    assert.equal(result.exitCode, expected);
    assert.equal(result.outcome.ok, false);
    assert.equal(result.outputs.size, 0);
  }
  assert.equal(renders, 0);
});

test('a successful report leaves the exit status at zero', async () => {
  const result = await run(request, register([plugin(command, reporter)]));
  assert.equal(result.exitCode, 0);
  assert.equal(result.outputs.get('plain'), '42');
});

test('a failed check still renders the reports and exits with one', async () => {
  const failing = { ...command, execute: async () => ({ ...success, failed: true }) };
  const result = await run(request, register([plugin(failing, reporter)]));
  assert.equal(result.exitCode, 1);
  assert.equal(result.outcome.ok, true);
  assert.equal(result.outputs.get('plain'), '42');
});

test('a non-boolean failed flag is an invalid outcome', async () => {
  const invalid = { ...command, execute: async () => ({ ...success, failed: 'yes' }) };
  const result = await run(request, register([plugin(invalid, reporter)]));
  assert.equal(result.exitCode, 2);
  assert.equal(result.outputs.size, 0);
});

test('a separately authored plugin can consume the public result', async () => {
  const registry = register([plugin(command), independent]);
  const reporters = [{ id: 'external-json', required: true }];
  const result = await run({ ...request, reporters }, registry);
  assert.equal(result.exitCode, 0);
  assert.equal(result.outputs.get('external-json'), '{"counts":[42]}');
});
