'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const P = require('./creality_connect_ui/protocol.js');

test('active print identity survives pause and is distinct from a restarted filename', () => {
  const status = { state: 1, printFileName: 'same.gcode', printId: '000', printStartTime: 100 };
  const job = P.activePrintJobKey(status);
  P.mergeStatus(status, { state: 5 });
  assert.equal(P.activePrintJobKey(status), job);
  P.mergeStatus(status, { state: 0 });
  P.mergeStatus(status, { state: 9, printFileName: 'same.gcode' });
  assert.equal(P.activePrintJobKey(status), null);
  P.mergeStatus(status, { printStartTime: 101 });
  assert.notEqual(P.activePrintJobKey(status), job);
  assert.equal(P.exclusionJobKey(status), null);
});

test('a separate filepath change invalidates the same-named target and old paused flag', () => {
  const status = { state: 1, printFileName: 'same.gcode', printStartTime: 100, pause: 1, filePath: '/first/same.gcode' };
  const job = P.activePrintJobKey(status);
  P.mergeStatus(status, { filePath: '/second/same.gcode', printStartTime: 100 });
  assert.notEqual(P.activePrintJobKey(status), job);
  assert.equal(P.view(status).canPause, true);
});

test('only an exact listed size can confirm an upload', () => {
  const name = 'new.gcode';
  const entry = { name, path: '/printer_data/gcodes/new.gcode', size: 222 };
  assert.equal(P.listedUpload([entry], name, 222, [], false), entry);
  assert.equal(P.listedUpload([entry], name, 223, [], false), null);
  assert.equal(P.listedUpload([{ ...entry, size: null }], name, 222, [], true), null);
  assert.equal(P.listedUpload([entry, { ...entry, path: '/other/new.gcode' }], name, 222, [], true), null);
});

test('an opaque response cannot confirm replacement with identical or unknown old size', () => {
  const name = 'same.gcode';
  const entry = { name, path: '/printer_data/gcodes/same.gcode', size: 222 };
  assert.equal(P.listedUpload([entry], name, 222, [entry], false), null);
  assert.equal(P.listedUpload([entry], name, 222, [{ ...entry, size: null }], false), null);
  assert.equal(P.listedUpload([entry], name, 222, null, false), null);
  assert.equal(P.listedUpload([entry], name, 222, [{ ...entry, size: 221 }], false), entry);
  assert.equal(P.listedUpload([entry], name, 222, [entry], true), entry);
});

test('a refreshed file keeps the confirmation only while its path, size and creation time still match', () => {
  const path = '/usr/data/printer_data/gcodes/one.gcode';
  const legacy = { retGcodeFileInfo: { fileInfo: '/usr/data/printer_data/gcodes:one.gcode:200:0:100:0;' } };
  const [selected] = P.files(legacy);
  assert.equal(selected.created, 100);
  assert.equal(P.fileStillListed(P.files(legacy), selected), true);
  assert.equal(P.fileStillListed(P.files({ retGcodeFileInfo2: [{ path, file_size: 200, create_time: 101 }] }), selected), false);
  assert.equal(P.fileStillListed([{ ...selected, size: 201 }], selected), false);
  assert.equal(P.fileStillListed([], selected), false);
  assert.equal(P.fileStillListed([selected, selected], selected), false);
});

test('a feed confirmation identifies the still-loaded spool by its RFID and description', () => {
  const status = { boxsInfo: { materialBoxs: [
    { id: 1, type: 0, state: 1, materials: [{ id: 0, state: 1, type: 'PLA', rfid: 'original', color: '#ff0000' }] },
  ] } };
  const original = P.feedSlotIdentity(status, 1, 0);
  assert.ok(original);
  const spool = status.boxsInfo.materialBoxs[0].materials[0];
  spool.percent = 50;
  assert.equal(P.feedSlotIdentity(status, 1, 0), original);
  spool.rfid = 'replacement';
  assert.notEqual(P.feedSlotIdentity(status, 1, 0), original);
  spool.state = 0;
  assert.equal(P.feedSlotIdentity(status, 1, 0), null);
  assert.equal(P.feedSlotIdentity(status, 1, 1), null);
});
