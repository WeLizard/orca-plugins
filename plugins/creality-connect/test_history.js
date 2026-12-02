'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const P = require('./creality_connect_ui/protocol.js');

const payload = { historyList: [
  { id: '003', filename: '/usr/data/gcodes/Bracket.gcode', starttime: 100, usagetime: 3601, size: 2048, printfinish: 1 },
  { id: 2, filename: '/usr/data/gcodes/Bench.gcode', starttime: 200, usagetime: 0, size: 1048576, printfinish: 0 },
  { id: 1, filename: '/usr/data/gcodes/Bracket test.gcode', starttime: 300 },
] };

test('history uses the reported size and actual elapsed time and keeps the exact ID', () => {
  const entries = P.history(payload);
  assert.equal(P.completeHistory(payload, entries), true);
  assert.deepEqual(entries.map(({ id, duration, size }) => [id, duration, size]), [
    [1, null, null], [2, 0, 1048576], ['003', 3601, 2048],
  ]);
  assert.deepEqual(P.requests.deleteHistory(entries[2].id), { method: 'set', params: { deleteHistory: ['003'] } });
});

test('history filters by name and result and sorts unknown sizes and durations last', () => {
  const entries = P.history(payload);
  const ids = (query, result, order) => P.selectHistory(entries, query, result, order).map(({ id }) => id);
  assert.deepEqual(ids(' BRACKET ', 'all', 'newest'), [1, '003']);
  assert.deepEqual(ids('BRACKET', 'finished', 'newest'), ['003']);
  assert.deepEqual(ids('', 'failed', 'newest'), [2]);
  assert.deepEqual(ids('', 'all', 'oldest'), ['003', 2, 1]);
  assert.deepEqual(ids('', 'all', 'longest'), ['003', 2, 1]);
  assert.deepEqual(ids('', 'all', 'largest'), [2, '003', 1]);
  assert.deepEqual(entries.map(({ id }) => id), [1, 2, '003']);
});

test('only a complete history reply can authorize deletion or confirm absence of an ID', () => {
  for (const invalid of [null, {}, { id: false, filename: 'fake.gcode' }, { id: 3, filename: 'duplicate.gcode' }]) {
    const incomplete = { historyList: [payload.historyList[0], invalid] };
    assert.equal(P.completeHistory(incomplete, P.history(incomplete)), false);
  }
  const missing = { historyList: {} };
  assert.equal(P.completeHistory(missing, P.history(missing)), false);
  const empty = { historyList: [] };
  assert.equal(P.completeHistory(empty, P.history(empty)), true);
});

test('a refreshed list must still contain the other entries to confirm one deletion', () => {
  const before = P.history(payload);
  assert.equal(P.historyRemovalConfirmed(before, [{ id: 1 }, { id: 2 }, { id: 4 }], '003'), true);
  assert.equal(P.historyRemovalConfirmed(before, [{ id: 1 }], '003'), false);
  assert.equal(P.historyRemovalConfirmed(before, [{ id: 1 }, { id: 2 }, { id: 3 }], '003'), false);
  assert.equal(P.historyRemovalConfirmed([{ id: 1 }], [], 1), true);
});
