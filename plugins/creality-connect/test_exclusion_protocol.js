'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const P = require('./creality_connect_ui/protocol.js');

const status = {
  state: 1, printFileName: 'plate.gcode', printId: '000000', printStartTime: 1000,
  objects: JSON.stringify([{ name: 'Крышка' }, { name: 'Bottom 2' }, { name: 'Bracket' }]),
  current_object: 'Крышка', excluded_objects: ['Bracket']
};

test('only named, other and still active objects can be excluded', () => {
  assert.deepEqual(P.exclusionOptions(status), [
    { name: 'Крышка', state: 'current' },
    { name: 'Bottom 2', state: 'available' },
    { name: 'Bracket', state: 'excluded' }
  ]);
  assert.deepEqual(P.requests.printObjects(), { method: 'get', params: { reqPrintObjects: 1 } });
  assert.deepEqual(P.requests.excludeObject('Bottom 2'), { method: 'set', params: { excludeObjects: ['Bottom 2'] } });
  assert.equal(P.exclusionOptions({ ...status, excluded_objects: ['Bracket', 'Bottom 2'] })[0].state, 'current');
  assert.equal(P.exclusionOptions({ ...status, excluded_objects: ['Bracket', 'Крышка'], current_object: '' })[1].state, 'last');
  assert.equal(P.exclusionOptions({ ...status, current_object: undefined }), null);
  assert.equal(P.exclusionOptions({ ...status, current_object: 'Unknown current object' }), null);
  assert.equal(P.exclusionOptions({ ...status, excluded_objects: ['unknown'] }), null);
  assert.equal(P.exclusionOptions({ ...status, objects: [{ name: 'duplicate' }, { name: 'duplicate' }] }), null);
});

test('a different or completed job invalidates the old object list', () => {
  const merged = { ...status };
  assert.ok(P.exclusionJobKey(merged));
  P.mergeStatus(merged, { state: 5 });
  assert.ok(P.exclusionOptions(merged));
  P.mergeStatus(merged, { printStartTime: 2000 });
  assert.equal(P.exclusionOptions(merged), null);
  assert.equal(merged.objects, undefined);
  P.mergeStatus(merged, { state: 2, objects: status.objects });
  assert.equal(P.exclusionJobKey(merged), null);
  assert.equal(merged.objects, undefined);
});

test('a different path invalidates the object list even if the printer reports the same basename and start time', () => {
  const merged = { ...status, filePath: '/first/plate.gcode' };
  const job = P.exclusionJobKey(merged);
  P.mergeStatus(merged, { filePath: '/second/plate.gcode', printStartTime: status.printStartTime });
  assert.notEqual(P.exclusionJobKey(merged), job);
  assert.equal(P.exclusionOptions(merged), null);
  assert.equal(merged.objects, undefined);
});

test('valid plate contours are retained and unfamiliar shapes stay selectable by name', () => {
  const polygon = [[22, 15], [29, 15], [28, 24]];
  const geometry = { ...status, objects: [
    {name: 'Крышка', center: [18, 2], polygon: [[15, 1], [19, 2], [17, 6]]},
    {name: 'Bottom 2', center: [26, 18.5], polygon},
    {name: 'Bracket', center: [35, 14], polygon: [[30, 12], [Infinity, 45], [40, 12]]}
  ] };
  assert.deepEqual(P.exclusionOptions(geometry).slice(1), [
    {name: 'Bottom 2', state: 'available', center: [26, 18.5], polygon},
    {name: 'Bracket', state: 'excluded', center: [35, 14]}
  ]);
});

test('centers and polygon vertices require two bounded finite numbers without inventing geometry', () => {
  for (const invalid of [[1], [1, 2, 3], ['1', 2], [NaN, 2], [1, -10001], [, 2], { x: 1, y: 2 }]) {
    const result = P.exclusionOptions({ ...status, objects: [
      { name: 'Крышка', center: [10000, -10000] }, { name: 'Bottom 2', center: invalid, polygon: [[0, 0], invalid, [1, 1]] },
      { name: 'Bracket', polygon: [[0, 0], , [1, 1]] },
    ] });
    assert.deepEqual(result, [
      { name: 'Крышка', state: 'current', center: [10000, -10000] },
      { name: 'Bottom 2', state: 'available' },
      { name: 'Bracket', state: 'excluded' },
    ]);
  }
});

test('stock LAN string exclusions normalize for the menu and for write confirmation', () => {
  const raw = { ...status, excluded_objects: JSON.stringify(['Bracket']) };
  assert.equal(P.exclusionOptions(raw)[2].state, 'excluded');
  const merged = P.mergeStatus({}, raw);
  assert.deepEqual(merged.excluded_objects, ['Bracket']);
  P.mergeStatus(merged, { excluded_objects: JSON.stringify(['Bracket', 'Bottom 2']) });
  assert.deepEqual(merged.excluded_objects, ['Bracket', 'Bottom 2']);
  assert.equal(P.exclusionOptions(merged)[1].state, 'excluded');
  for (const invalid of ['{', '{}', 'null', '42', '[false]', '[" "]', '["Bracket\\n"]']) {
    P.mergeStatus(merged, { excluded_objects: ['Bracket'] });
    P.mergeStatus(merged, { excluded_objects: invalid });
    assert.equal(merged.excluded_objects, null);
    assert.equal(P.exclusionOptions(merged), null);
  }
});
