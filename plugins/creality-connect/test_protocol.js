// Run with: node --test test_protocol.js
// What the page makes of a printer's messages. Each case guards a reading that
// would otherwise show a person the wrong state of their printer.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const P = require('./creality_connect_ui/protocol.js');

const dump = JSON.parse(fs.readFileSync(
  path.join(__dirname, 'fixtures', 'k1c_2025_cfs_real_dump.json'), 'utf8'));

function realStatus(extra) {
  const status = {};
  dump.ws_9999.initial_messages.forEach((message) => P.mergeStatus(status, message));
  return P.mergeStatus(status, extra || {});
}

test('reported feed states gate filament actions independently of motion and spool editing', () => {
  assert.equal(P.view({state: 0}).canFeed, true);
  for (const feedState of [0, 3, 14, 100]) assert.equal(P.view({state: 0, feedState}).canFeed, true);
  for (const feedState of [1, 11, 101, null, false, '', '0', 14.5, {}]) {
    const view = P.view({state: 0, feedState});
    assert.equal(view.canFeed, false);
    assert.equal(view.canMove, true);
  }
  assert.equal(P.view({state: 1, feedState: 0}).canFeed, false);
  assert.equal(P.materialEditReason({state: 0, feedState: 100}, 1, 0), 'slot_edit_busy');
});

function feedScreen(t, mode, initialFeed) {
  t.mock.timers.enable({apis: ['setTimeout', 'setInterval']});
  const sent = [];
  const notices = [];
  let socket;
  let dialog;
  const status = {
    state: 0,
    boxsInfo: {materialBoxs: [{id: 1, type: 0, state: 1, materials: [
      {id: 0, state: 2, selected: 0, type: 'PLA', color: '#FFFFFF'},
      {id: 1, state: 2, selected: 0, type: 'PLA', color: '#00FFFF'},
    ]}, {id: 0, type: 1, state: 1, materials: [
      {id: 0, state: 2, selected: 0, type: 'PETG', color: '#000000'},
    ]}]},
  };
  if (initialFeed !== undefined) status.feedState = initialFeed;
  const screen = vm.createContext({
    CCProtocol: P,
    URL,
    document: {getElementById: () => ({textContent: JSON.stringify({mode, locale: 'en', strings: {}})}), addEventListener() {}},
    window: {setTimeout, clearTimeout, setInterval, addEventListener() {}, orca: {postMessage: message => sent.push(message)}},
    WebSocket: class {
      constructor() { socket = this; this.readyState = 1; }
      send(data) { sent.push(JSON.parse(data)); }
      close() { this.readyState = 3; }
    },
  });
  for (const name of ['app.js', 'panels.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, 'creality_connect_ui', name), 'utf8'), screen);
  }
  Object.assign(screen, {
    render() {},
    toast: key => notices.push(key),
    confirm: options => { dialog = options; },
    h: (tag, props, children) => ({tag, ...props, children}),
  });
  function link(state) {
    if (mode === 'direct') {
      if (state === 'online') socket.onopen();
      else socket.onclose();
    } else screen.onPluginMessage({type: 'link', tag: screen.app.tag, state});
  }
  function frame(data, revision = 91) {
    if (mode === 'direct') socket.onmessage({data: JSON.stringify(data)});
    else screen.onPluginMessage({type: 'frame', tag: screen.app.tag, data, resourceRevisions: {slots: revision}});
  }
  function connect(host = 'printer.test') {
    screen.connectTo({host, httpPort: 80}, '');
    link('online');
    frame(status);
    screen.app.slot = 'cfs:1:0';
  }
  function bar() {
    return screen.feedBar(P.view(screen.app.status), screen.app.link === 'online').children;
  }
  function open(load = true) {
    dialog = null;
    bar()[load ? 1 : 2].onclick();
    return dialog;
  }
  function commands(key = 'feedInOrOut') {
    return sent.filter(message => (message.payload || message).params?.[key]);
  }
  function rfidButton(slotId = 0, boxId = 1) {
    const view = P.view(screen.app.status);
    const box = view.boxes.find(box => box.boxId === boxId);
    const slot = box.slots.find(slot => slot.id === slotId);
    const tile = screen.slotTile(box, slot, screen.rfidActionBlock(view, screen.app.link === 'online'));
    return tile.children[1];
  }
  function openRfid(slotId) {
    dialog = null;
    rfidButton(slotId).onclick();
    return dialog;
  }
  function assertBar(disabled, text) {
    const [note, load, unload] = bar();
    assert.equal(load.disabled, disabled);
    assert.equal(unload.disabled, disabled);
    if (text) assert.equal(note.text, text);
  }
  connect();
  return {screen, status, notices, open, frame, commands, assertBar, connect, link, rfidButton, openRfid};
}

for (const mode of ['direct', 'bridge']) {
  test(`${mode}: both feed actions wait through repeated stale frames and allow the ready terminal code`, t => {
    const ui = feedScreen(t, mode, 0);
    const dialog = ui.open();
    dialog.onConfirm();
    dialog.onConfirm();
    ui.assertBar(true, 'feed_wait_load');
    ui.frame({feedState: 0});
    ui.frame(0);
    ui.frame(ui.status);
    ui.assertBar(true, 'feed_wait_load');
    assert.equal(ui.open(false), null);
    assert.equal(ui.commands().length, 1);
    ui.frame({feedState: 11});
    ui.assertBar(true, 'feed_in_progress');
    ui.frame({feedState: 100});
    ui.assertBar(false);
    ui.open(false).onConfirm();
    ui.assertBar(true, 'feed_wait_unload');
    assert.equal(ui.commands().length, 2);
  });

  test(`${mode}: a previously confirmed target cannot send when the feed state or connection changes`, t => {
    const ui = feedScreen(t, mode, 3);
    const delayed = ui.open();
    ui.frame({feedState: null});
    delayed.onConfirm();
    ui.assertBar(true, 'feed_in_progress');
    assert.equal(ui.commands().length, 0);
    ui.frame({feedState: 14});
    const oldPrinter = ui.open();
    ui.link('offline');
    ui.connect('another-printer.test');
    oldPrinter.onConfirm();
    assert.equal(ui.commands().length, 0);
    ui.open().onConfirm();
    assert.equal(ui.commands().length, 1);
    ui.link('offline');
    ui.connect('another-printer.test');
    ui.assertBar(false);
    t.mock.timers.tick(10000);
    assert.equal(ui.notices.includes('feed_unconfirmed'), false);
  });
}

test('the bridge clears only the matching refusal and the legacy wait expires without fabricated feedback', t => {
  const ui = feedScreen(t, 'bridge');
  ui.open().onConfirm();
  const request = ui.commands()[0];
  assert.equal(request.resourceRevision, 91);
  const rejection = {type: 'rejected', request: 'resourceControl', code: 'feed_busy', tag: request.tag};
  ui.screen.onPluginMessage({...rejection, cfsRequestId: request.cfsRequestId + 1});
  ui.assertBar(true, 'feed_wait_load');
  ui.screen.onPluginMessage({...rejection, cfsRequestId: request.cfsRequestId});
  ui.assertBar(false);
  assert.equal(ui.notices.at(-1), 'feed_in_progress');
  ui.open(false).onConfirm();
  ui.frame(ui.status);
  t.mock.timers.tick(9999);
  ui.assertBar(true, 'feed_wait_unload');
  t.mock.timers.tick(1);
  ui.assertBar(false);
  assert.equal(ui.notices.at(-1), 'feed_unconfirmed');
});

test('legacy firmware unlocks after reporting a changed feeding mark on the confirmed slot', t => {
  const ui = feedScreen(t, 'direct');
  ui.open().onConfirm();
  ui.status.boxsInfo.materialBoxs[0].materials[0].selected = 1;
  ui.frame(ui.status);
  ui.assertBar(false);
  assert.equal(ui.notices.length, 0);
});

for (const mode of ['direct', 'bridge']) {
  test(`${mode}: RFID waits for the printer's raw reply, with only the selected letter busy`, t => {
    const ui = feedScreen(t, mode, 0);
    assert.equal(ui.rfidButton(0).tag, 'button');
    assert.equal(ui.rfidButton(0).text, 'A');
    assert.equal(ui.rfidButton(1).text, 'B');
    assert.equal(ui.rfidButton(2)['aria-disabled'], 'true');
    assert.equal(ui.rfidButton(0, 0), null);
    const beforeReads = ui.commands('boxsInfo').length;
    const dialog = ui.openRfid(0);
    assert.equal(dialog.lines[0], 'rfid_confirm_motion');
    dialog.onConfirm();
    dialog.onConfirm();
    const request = ui.commands('refreshBox')[0];
    assert.equal(ui.commands('refreshBox').length, 1);
    assert.deepEqual(JSON.parse(JSON.stringify((request.payload || request).params)), {refreshBox: {boxId: 1, materialId: 0}});
    assert.equal(ui.rfidButton(0)['aria-busy'], 'true');
    assert.equal(ui.rfidButton(1)['aria-busy'], null);
    assert.equal(ui.rfidButton(1)['aria-disabled'], 'true');
    ui.assertBar(true, 'rfid_preloading');
    assert.equal(ui.screen.materialEditorReason({boxId: 1, slotId: 0}), 'rfid_preloading');
    assert.equal(ui.openRfid(1), null);
    if (mode === 'bridge') {
      ui.frame({cmd: 'refreshBox', result: {code: 23}});
      const ack = {type: 'rfid_refresh_sent', tag: request.tag, cfsRequestId: request.cfsRequestId};
      ui.screen.onPluginMessage({...ack, cfsRequestId: request.cfsRequestId + 1});
      ui.frame({cmd: 'refreshBox', result: {code: 23}});
      assert.equal(ui.rfidButton(0)['aria-busy'], 'true');
      ui.screen.onPluginMessage(ack);
    }
    ui.frame({cmd: 'refreshBox', result: {code: -1}});
    ui.frame(ui.status);
    ui.frame({cmd: 'refreshBox', result: {code: '0'}});
    assert.equal(ui.rfidButton(0)['aria-busy'], 'true');
    assert.equal(ui.commands('boxsInfo').length, beforeReads);
    ui.frame({cmd: 'refreshBox', result: {code: 23}});
    assert.equal(ui.rfidButton(0)['aria-busy'], null);
    assert.equal(ui.rfidButton(1)['aria-disabled'], 'true');
    ui.assertBar(true, 'rfid_wait_slots');
    assert.equal(ui.notices.at(-1), 'rfid_reply');
    assert.equal(ui.commands('boxsInfo').length, beforeReads + 1);
    ui.frame(ui.status);
    assert.equal(ui.rfidButton(1)['aria-disabled'], null);
    assert.equal(ui.screen.app.status.cmd, undefined);
    assert.equal(ui.screen.app.status.result, undefined);
  });

  test(`${mode}: a timed out RFID scan blocks the session until its late reply and a new spool list`, t => {
    const ui = feedScreen(t, mode, 0);
    const blocked = ui.openRfid(0);
    ui.frame({materialDetector1: 0});
    blocked.onConfirm();
    assert.equal(ui.notices.at(-1), 'rfid_occupied');
    assert.equal(ui.commands('refreshBox').length, 0);
    ui.frame({materialDetector1: 1});
    const stale = ui.openRfid(0);
    ui.status.boxsInfo.materialBoxs[0].materials[0].color = '#FF00FF';
    ui.frame(ui.status, 92);
    stale.onConfirm();
    assert.equal(ui.commands('refreshBox').length, 0);
    ui.openRfid(0).onConfirm();
    if (mode === 'bridge') {
      const request = ui.commands('refreshBox')[0];
      ui.screen.onPluginMessage({type: 'rfid_refresh_sent', tag: request.tag, cfsRequestId: request.cfsRequestId});
    }
    t.mock.timers.tick(20000);
    assert.equal(ui.rfidButton(0)['aria-busy'], null);
    assert.equal(ui.notices.at(-1), 'rfid_unconfirmed');
    const reads = ui.commands('boxsInfo').length;
    ui.screen.refreshSlots();
    assert.equal(ui.commands('boxsInfo').length, reads + 1);
    ui.frame(ui.status);
    ui.assertBar(true, 'rfid_unconfirmed');
    assert.equal(ui.openRfid(0), null);
    assert.equal(ui.screen.materialEditorReason({boxId: 1, slotId: 0}), 'rfid_unconfirmed');
    assert.equal(ui.commands('refreshBox').length, 1);
    ui.frame({...ui.status, cmd: 'refreshBox', result: {code: 23}});
    ui.assertBar(true, 'rfid_wait_slots');
    ui.frame({boxsInfo: {materialBoxs: [null]}});
    assert.equal(ui.screen.rfidLockReason(), 'rfid_wait_slots');
    ui.frame(ui.status);
    assert.equal(ui.rfidButton(0)['aria-disabled'], null);
    ui.openRfid(0).onConfirm();
    ui.link('offline');
    ui.connect('another-printer.test');
    const notices = ui.notices.length;
    t.mock.timers.tick(20000);
    assert.equal(ui.rfidButton(0)['aria-disabled'], null);
    assert.equal(ui.notices.length, notices);
  });
}

test('an external holder that reports a string box type and selection blocks an RFID scan', t => {
  const ui = feedScreen(t, 'direct', 0);
  const external = ui.status.boxsInfo.materialBoxs[1];
  external.type = '1';
  external.materials[0].selected = '1';
  ui.frame({...ui.status, materialDetector1: '1'});
  assert.equal(P.view(ui.screen.app.status).rfidBlock, 'rfid_occupied');
  assert.equal(ui.openRfid(0), null);
  assert.equal(ui.commands('refreshBox').length, 0);
});

test('a bridge refusal clears RFID pending only when it identifies the current scan', t => {
  const ui = feedScreen(t, 'bridge', 0);
  ui.openRfid(0).onConfirm();
  const request = ui.commands('refreshBox')[0];
  const refusal = {type: 'rejected', tag: request.tag, request: 'resourceControl', code: 'rfid_occupied'};
  ui.screen.onPluginMessage({...refusal, cfsRequestId: request.cfsRequestId + 1});
  assert.equal(ui.rfidButton(0)['aria-busy'], 'true');
  ui.screen.onPluginMessage({...refusal, cfsRequestId: request.cfsRequestId});
  assert.equal(ui.rfidButton(0)['aria-busy'], null);
  assert.equal(ui.notices.at(-1), 'rfid_occupied');
});

test('the spool holder checks its filament detector and type again before dispatch', t => {
  const ui = feedScreen(t, 'direct', 0);
  ui.screen.app.slot = 'external:0:0';
  const load = ui.open();
  const unload = ui.open(false);
  ui.frame({materialDetector1: 1});
  load.onConfirm();
  assert.equal(ui.notices.at(-1), 'feed_rack_insert');
  unload.onConfirm();
  assert.equal(ui.notices.at(-1), 'feed_rack_no_filament');
  assert.equal(ui.commands().length, 0);
  ui.frame({materialDetector1: 0});
  ui.status.boxsInfo.materialBoxs[1].materials[0].type = '';
  ui.frame(ui.status);
  ui.assertBar(true, 'feed_rack_set_type');
  assert.equal(ui.commands().length, 0);
});

test('estimates consumed grams from the planned length and weight of the same job', () => {
  const status = {state: 1, printFileName: 'part.gcode', usedMaterialLength: 3000};
  const path = '/usr/data/printer_data/gcodes/part.gcode';
  const files = P.files({retGcodeFileInfo2: [{path, materialUsed: '4000, 2000', filamentWeight: '16, 4'}]});
  assert.equal(P.view(status, files).filamentUsedGrams, 10);
  assert.equal(P.view({...status, printFileName: 'unrelated.gcode'}, files).filamentUsedGrams, null);
  assert.equal(P.view(status, files.concat([{...files[0], path: '/usr/data/printer_data/gcodes/elsewhere/part.gcode'}])).filamentUsedGrams, null);
  assert.equal(P.view({...status, printFileName: path}, files).filamentUsedGrams, 10);
  assert.equal(P.view({...status, printFileName: '/usr/data/printer_data/gcodes/other/part.gcode'}, files).filamentUsedGrams, null);
  assert.equal(P.view({...status, filePath: '/usr/data/printer_data/gcodes/other/part.gcode'}, files).filamentUsedGrams, null);
  assert.equal(P.view(status, null, P.plannedFilament(6000, 18)).filamentUsedGrams, 9);
  assert.equal(P.view(status).filamentUsedGrams, null);
});

test('keeps the reading through completion and drops it on a new job without telemetry', () => {
  const status = {state: 1, printFileName: 'part.gcode', usedMaterialLength: 3000};
  P.mergeStatus(status, {printId: 'first', printStartTime: 42, printFileName: '/usr/data/printer_data/gcodes/part.gcode'});
  assert.equal(P.view(status).filamentUsed, 3000);
  P.mergeStatus(status, {state: 2});
  assert.equal(P.view(status).filamentUsed, 3000);
  P.mergeStatus(status, {state: 1, printId: 'next', printStartTime: 72});
  assert.equal(P.view(status).filamentUsed, null);
  P.mergeStatus(status, {state: 1, printId: 'third', printStartTime: 102, usedMaterialLength: 12});
  assert.equal(P.view(status).filamentUsed, 12);
  const nested = {state: 1, printFileName: 'part.gcode', filePath: '/printer_data/gcodes/first/part.gcode', usedMaterialLength: 700};
  P.mergeStatus(nested, {filePath: '/printer_data/gcodes/second/part.gcode'});
  assert.equal(P.view(nested).filamentUsed, null);
});

test('a numeric Creality key and its full code resolve to the same fault', () => {
  const labels = P.faultLabels(require('./creality_connect_locales/en.json'));
  const decode = (key) => P.view({err: {errcode: 200, key}}).fault;
  assert.deepEqual(decode('2851'), {code: 200, key: 2851});
  assert.deepEqual(decode(' fr2851 '), {code: 200, key: 'FR2851'});
  assert.equal(labels[decode(2851).key], 'fr2851');
  assert.equal(labels[decode('FR2851').key], 'fr2851');
  assert.equal(labels[121], 'fr0121');
  assert.equal(labels[decode('ZZ2851').key], undefined);
  assert.equal(labels[decode(9999).key], undefined);
  assert.equal(labels[decode(null).key], undefined);
  assert.equal(P.view({err: {errcode: 0, key: 2851}}).fault, null);
});

test('a number shared by different firmware messages uses the wording for the bare key', () => {
  const entries = require('./creality_connect_locales/en.json');
  const labels = P.faultLabels(entries);
  assert.equal(labels[504], '504');
  assert.equal(labels.AC0504, 'ac0504');
  assert.equal(labels.AL0504, 'al0504');
  const reversed = P.faultLabels(Object.fromEntries(Object.entries(entries).reverse()));
  assert.equal(reversed[504], labels[504]);
});

test('a real idle K1C with a CFS reads as idle, with its temperatures and camera', () => {
  const view = P.view(realStatus());
  assert.equal(view.state, 'idle');
  assert.equal(view.job, null);
  assert.equal(view.model, 'K1C 2025_CFS-C');
  assert.equal(view.hostname, 'K1C-0000');
  // The printer sends temperatures as text; the last message lowered the chamber to 24.
  assert.deepEqual(view.nozzle, { current: 25, target: 0, max: 300 });
  assert.deepEqual(view.bed, { current: 24, target: 0, max: 100 });
  assert.deepEqual(view.chamber, { current: 24 });
  assert.equal(view.light, true);
  assert.equal(view.camera, 'webrtc');
  assert.equal(view.cfsConnected, true);
  assert.equal(view.fault, null);
  assert.equal(view.selfTest, 0);
  assert.equal(view.canStart, true);
  assert.equal(view.canStop, false);
});

test('the state codes of the K1 family', () => {
  const job = { printFileName: '/usr/data/printer_data/gcodes/benchy.gcode' };
  const state = (extra) => P.view(realStatus(Object.assign({}, job, extra))).state;
  assert.equal(state({ state: 1 }), 'printing');
  assert.equal(state({ state: 5 }), 'paused');
  assert.equal(state({ state: 2 }), 'finished');
  assert.equal(state({ state: 3 }), 'failed');
  assert.equal(state({ state: 4 }), 'cancelled');
  assert.equal(state({ state: 9 }), 'preparing');
  assert.equal(state({ state: 77 }), 'unknown');
  // Some firmware keeps state 1 and raises a pause flag instead.
  assert.equal(state({ state: 1, pause: 1 }), 'paused');
});

test('a running job carries its name, progress and times; a finished one has no time left', () => {
  const running = P.view(realStatus({
    state: 1, printFileName: '/usr/data/printer_data/gcodes/benchy.gcode', printProgress: 41,
    layer: 58, TotalLayer: 140, printJobTime: 1260, printLeftTime: 1740,
  }));
  assert.deepEqual(running.job, {
    name: 'benchy.gcode', progress: 41, layer: 58, totalLayers: 140, elapsed: 1260, remaining: 1740,
  });
  assert.equal(running.canPause, true);
  assert.equal(running.canStart, false);
  const finished = P.view(realStatus({
    state: 2, printFileName: '/usr/data/printer_data/gcodes/benchy.gcode', printProgress: 100,
    printLeftTime: 0,
  }));
  assert.equal(finished.job.remaining, null);
  assert.equal(finished.canStart, true);
});

test('a printer without a chamber sensor, a light or a camera shows none of them', () => {
  const status = realStatus({ video: 0 });
  ['boxTemp', 'lightSw', 'webrtcSupport', 'cfsConnect', 'caseFanPct', 'auxiliaryFanPct', 'fanCase', 'fanAuxiliary']
    .forEach((key) => delete status[key]);
  const view = P.view(status);
  assert.equal(view.chamber, null);
  assert.equal(view.light, null);
  assert.equal(view.camera, null);
  assert.equal(view.cfsConnected, null);
  assert.deepEqual(view.fans, [{ id: 'model', percent: 0, on: false }]);
});

test('a camera that is switched off is not offered, whatever the printer supports', () => {
  // Seen on one K1C: video 1 with its camera page on port 8000, video 0 with nothing there.
  assert.equal(P.view(realStatus({ video: 0, webrtcSupport: 1 })).camera, null);
  assert.equal(P.view(realStatus({ video: 1, webrtcSupport: 0 })).camera, 'mjpeg');
});

const printing = JSON.parse(fs.readFileSync(
  path.join(__dirname, 'fixtures', 'k1c_2025_cfs_printing.json'), 'utf8'));

test('a real K1C in the middle of a print: job, times, fans and speed', () => {
  const status = {};
  P.mergeStatus(status, printing.status);
  printing.deltas.forEach((delta) => P.mergeStatus(status, delta));
  const view = P.view(status);
  assert.equal(view.state, 'printing');
  assert.deepEqual(view.job, {
    name: 'sample_part_PLA_1h17m46s.gcode', progress: 45, layer: 9, totalLayers: 43,
    elapsed: 2524, remaining: 2977,
  });
  assert.deepEqual(view.bed, { current: 49, target: 50, max: 100 });
  assert.equal(view.nozzle.target, 220);
  assert.deepEqual(view.chamber, { current: 37 });
  assert.deepEqual(view.fans, [
    { id: 'model', percent: 100, on: true }, { id: 'case', percent: 0, on: false },
    { id: 'auxiliary', percent: 80, on: true },
  ]);
  assert.equal(view.speed, 125);
  assert.equal(view.flow, 100);
  assert.deepEqual(view.homed, { x: true, y: true, z: true });
  assert.equal(view.position.z, 1);
  assert.equal(view.canMove, false, 'the head is not moved under a running print');
  assert.equal(view.camera, null);
  assert.equal(view.selfTest, 0);
  assert.equal(view.canPause, true);
  assert.equal(view.canStart, false);
});

test('the slots a real K1C lists: plain colours, the spool holder, the CFS climate', () => {
  // The capture ends after the second CFS slot, so only what it holds is asserted.
  const boxes = P.boxes(printing.boxsInfo);
  assert.equal(boxes.length, 2);
  assert.deepEqual(boxes[0], { kind: 'external', number: 0, boxId: 0, slots: [{
    id: 0, present: true, material: 'TPU', name: 'CR-TPU', vendor: 'Creality', color: '#9CFF4F',
    percent: 100, active: false, editStatus: 1, minTemp: 210, maxTemp: 240, pressure: 0,
  }] });
  assert.equal(boxes[1].kind, 'cfs');
  assert.equal(boxes[1].temperature, 28);
  assert.equal(boxes[1].humidity, 29);
  assert.deepEqual(boxes[1].slots[0], {
    id: 0, present: true, material: 'PLA', name: 'Hyper PLA', vendor: 'Creality', color: '#FFFFFF',
    percent: 100, active: false, editStatus: 1, minTemp: 190, maxTemp: 240, pressure: 0.05,
  });
  assert.equal(boxes[1].slots[1].color, '#010101');
});

test('spool edits keep the intent separate from the full firmware record', () => {
  const status = {state: 0, boxsInfo: JSON.parse(JSON.stringify(printing.boxsInfo))};
  const raw = status.boxsInfo.materialBoxs[1].materials[0];
  const slot = P.materialSlot(status, 1, 0);
  const input = {type: 'PLA', name: 'Hyper PLA', vendor: 'Creality', color: '#3287FA',
                 minTemp: '190', maxTemp: '240', pressure: '0.05'};
  assert.equal(P.materialEditReason(status, 1, 0), '');
  const patch = P.materialPatch(slot, input, status);
  assert.deepEqual(patch, {color: '#3287fa'});
  assert.deepEqual(P.requests.editMaterial(1, 0, patch), {
    method: 'set', params: {modifyMaterial: {boxId: 1, id: 0, color: '#3287fa'}},
  });
  assert.deepEqual(P.materialWriteRequest(1, 0, {...patch, rfid: 'forged'}, status), {
    method: 'set', params: {modifyMaterial: {
      boxId: 1, id: 0, color: '#03287fa', rfid: '01001', type: 'PLA', vendor: 'Creality', name: 'Hyper PLA',
      minTemp: 190 + 1e-8, maxTemp: 240 + 1e-8, pressure: 0.05,
    }},
  });
  assert.equal(P.materialMatches(slot, patch), false);
  raw.color = '#3287fa';
  assert.equal(P.materialMatches(P.materialSlot(status, 1, 0), patch), true);
  raw.color = '#03287fa';
  raw.maxTemp += 1e-8;
  assert.equal(P.materialMatches(P.materialSlot(status, 1, 0), {...patch, maxTemp: 240}), true);
  assert.equal(P.materialPatch(slot, {...input, minTemp: '245'}, status), null);
  assert.equal(P.materialEditReason({...status, feedState: 1}, 1, 0), 'slot_edit_busy');
  raw.editStatus = 0;
  assert.equal(P.materialWriteRequest(1, 0, patch, status), null);
  assert.equal(P.materialEditReason(status, 1, 0), 'slot_edit_locked');
  assert.equal(P.materialEditReason({...status, state: 5}, 1, 0), 'slot_edit_busy');
  delete raw.editStatus;
  assert.equal(P.materialEditReason(status, 1, 0), 'slot_edit_unavailable');
});

test('a spool can keep its existing custom material while changing colour', () => {
  const status = {state: 0, boxsInfo: JSON.parse(JSON.stringify(printing.boxsInfo))};
  status.boxsInfo.materialBoxs[1].materials[0].type = '材質';
  const slot = P.materialSlot(status, 1, 0);
  const patch = P.materialPatch(slot, {type: '材質', name: slot.name, vendor: slot.vendor, color: '#3287fa',
    minTemp: '190', maxTemp: '240', pressure: '0.05'}, status);
  assert.deepEqual(patch, {color: '#3287fa'});
  assert.equal(P.materialWriteRequest(1, 0, patch, status).params.modifyMaterial.type, '材質');
});

test('sequential colour edits keep echoed boundary temperatures and genuine fractional temperatures', () => {
  const status = {state: 0, boxsInfo: JSON.parse(JSON.stringify(printing.boxsInfo))};
  const raw = status.boxsInfo.materialBoxs[1].materials[0];
  for (const [minTemp, maxTemp, wireMin, wireMax] of [[190, 350, 190 + 1e-8, 350 + 1e-8], [195.25, 240.75, 195.25, 240.75]]) {
    Object.assign(raw, {minTemp, maxTemp});
    for (const color of ['#012345', '#3287fa']) {
      const slot = P.materialSlot(status, 1, 0);
      assert.equal(slot.minTemp, minTemp);
      assert.equal(slot.maxTemp, maxTemp);
      const patch = P.materialPatch(slot, {type: slot.material, name: slot.name, vendor: slot.vendor,
        color, minTemp: String(slot.minTemp), maxTemp: String(slot.maxTemp), pressure: String(slot.pressure)}, status);
      assert.deepEqual(patch, {color});
      const wire = P.materialWriteRequest(1, 0, patch, status).params.modifyMaterial;
      assert.equal(wire.minTemp, wireMin);
      assert.equal(wire.maxTemp, wireMax);
      Object.assign(raw, {minTemp: wire.minTemp, maxTemp: wire.maxTemp, color: wire.color});
    }
  }
});

test('a list of filament profiles meant for another program is not kept as status', () => {
  const status = P.mergeStatus({}, { retMaterials: [{ kvParam: {} }], nozzleTemp: '25' });
  assert.deepEqual(status, { nozzleTemp: '25' });
});

test('model codes of the K2 platform get their names', () => {
  assert.equal(P.view({ model: 'F008' }).model, 'K2 Plus');
  assert.equal(P.view({ model: 'F001' }).model, 'Ender-3 V3');
});

test('nothing received yet is not a known printer', () => {
  assert.equal(P.view({}).known, false);
  assert.equal(P.view(null).state, 'unknown');
});

test('an error the printer reports is passed on, a zero code is not', () => {
  assert.equal(P.view({ err: { errcode: 0, key: 0 } }).fault, null);
  assert.deepEqual(P.view({ err: { errcode: 500, key: 121 } }).fault, { code: 500, key: 121 });
});

const SELECTED = { materialBoxs: [
  { id: 0, state: 0, type: 1, materials: [
    { id: 0, vendor: 'Generic', type: 'ABS', name: 'Generic ABS', color: '#0000000', percent: 100, state: 1, selected: 0 },
  ] },
  { id: 1, state: 1, type: 0, temp: 27, humidity: 39, materials: [
    { id: 0, vendor: 'Generic', type: 'PETG', name: 'Generic PETG', color: '#07a92ac', percent: 64, state: 1, selected: 0 },
    { id: 1, vendor: 'Creality', type: 'PLA', name: 'Hyper PLA', color: '#0ba552a', percent: 81, state: 1, selected: 1 },
    { id: 3, vendor: '', type: '', name: '', color: '', percent: 0, state: 0, selected: 0 },
  ] },
  { id: 2, state: 0, type: 0, materials: [] },
] };

test('CFS slots: colours lose the leading digit, the selected slot feeds, gaps stay empty', () => {
  const boxes = P.boxes(SELECTED);
  assert.equal(boxes.length, 2, 'a listed CFS that is not connected is not shown');
  assert.equal(boxes[0].kind, 'external');
  assert.equal(boxes[0].slots[0].color, '#000000');
  const cfs = boxes[1];
  assert.equal(cfs.number, 1);
  assert.equal(cfs.temperature, 27);
  assert.equal(cfs.humidity, 39);
  assert.equal(cfs.slots.length, 4);
  assert.deepEqual(cfs.slots[0], {
    id: 0, present: true, material: 'PETG', name: 'Generic PETG', vendor: 'Generic',
    color: '#7A92AC', percent: 64, active: false,
    editStatus: null, minTemp: null, maxTemp: null, pressure: null,
  });
  assert.equal(cfs.slots[1].active, true);
  assert.equal(cfs.slots[2].present, false, 'a slot the printer did not list');
  assert.equal(cfs.slots[3].present, false, 'a slot the printer lists as empty');
});

test('older K2 Plus firmware marks the feeding spool with state 1 among loaded ones', () => {
  const boxes = P.boxes({ materialBoxs: [
    { id: 1, state: 1, type: 0, materials: [
      { id: 0, vendor: 'Creality', type: 'PLA', color: '#0ffffff', state: 2 },
      { id: 1, vendor: 'Creality', type: 'PLA', color: '#0101820', state: 1 },
    ] },
  ] });
  assert.equal(boxes[0].slots[0].active, false);
  assert.equal(boxes[0].slots[1].active, true);
});

test('firmware that marks no feeding slot leaves it unknown instead of guessing', () => {
  const boxes = P.boxes({ materialBoxs: [
    { id: 1, state: 1, type: 0, materials: [{ id: 0, vendor: 'Creality', type: 'PLA', color: '#0ffffff', state: 1 }] },
  ] });
  assert.equal(boxes[0].slots[0].active, null);
});

test('an empty spool holder and a broken answer give no boxes', () => {
  assert.deepEqual(P.boxes({ materialBoxs: [{ id: 0, state: 0, type: 1, materials: [{ id: 0, state: 0 }] }] }), []);
  assert.deepEqual(P.boxes(null), []);
  assert.deepEqual(P.boxes({ materialBoxs: 'x' }), []);
});

test('the file list of the K1 family', () => {
  const list = P.files({ retGcodeFileInfo: { fileInfo:
    '/usr/data/printer_data/gcodes:benchy.gcode:1482113:1795000000:0:0;' +
    '/usr/data/printer_data/gcodes:Bracket v2.gcode:6204880:1795003600:0:0;' +
    '/etc:passwd:1:1;' } });
  assert.deepEqual(list, [
    { name: 'benchy.gcode', path: '/usr/data/printer_data/gcodes/benchy.gcode', size: 1482113 },
    { name: 'Bracket v2.gcode', path: '/usr/data/printer_data/gcodes/Bracket v2.gcode', size: 6204880 },
  ]);
});

test('a K1 file name may hold the characters the list is divided by', () => {
  const list = P.files({ retGcodeFileInfo: { fileInfo:
    '/usr/data/printer_data/gcodes:part;v2: final.gcode:120:1795000000:0:0;' +
    '/usr/data/printer_data/gcodes: spaced .gcode:7:1795000000:0:0;' +
    '/usr/data/printer_data/gcodes:no size.gcode' } });
  assert.deepEqual(list, [
    { name: ' spaced .gcode', path: '/usr/data/printer_data/gcodes/ spaced .gcode', size: 7 },
    { name: 'no size.gcode', path: '/usr/data/printer_data/gcodes/no size.gcode', size: null },
    { name: 'part;v2: final.gcode', path: '/usr/data/printer_data/gcodes/part;v2: final.gcode', size: 120 },
  ]);
});

test('the file list of the K2 family', () => {
  const list = P.files({ retGcodeFileInfo2: [
    { path: '/mnt/UDISK/printer_data/gcodes/cube.gcode', file_size: 311702 },
    { path: '/mnt/UDISK/printer_data/gcodes/../../etc/x.gcode' },
    { name: 'no path' },
  ] });
  assert.deepEqual(list, [{ name: 'cube.gcode', path: '/mnt/UDISK/printer_data/gcodes/cube.gcode', size: 311702 }]);
  assert.equal(P.files({ nozzleTemp: '25' }), null, 'a status message is not a file list');
});

test('printer thumbnails are preferred, with a safe same-host fallback', () => {
  const path = '/usr/data/printer_data/gcodes/model sample.gcode';
  const [newFile, unsafe] = P.files({retGcodeFileInfo2: [
    {path, thumbnail: '/downloads/humbnail/001%20sample.png', preview: '/downloads/defData/001.jpg'},
    {path: '/usr/data/printer_data/gcodes/unsafe.gcode', thumbnail: 'https://example.com/remote.png',
      preview: '/downloads/defData/%2e%2e/escape.png'}
  ]});
  assert.deepEqual(P.picturePaths(newFile), [
    '/downloads/humbnail/001%20sample.png', '/downloads/defData/001.jpg', '/downloads/humbnail/model%20sample.png'
  ]);
  assert.deepEqual(P.picturePaths(unsafe), ['/downloads/humbnail/unsafe.png']);
  const [oldFile] = P.files({retGcodeFileInfo: {fileInfo:
    '/usr/data/printer_data/gcodes:model sample.gcode:123:1795000000:0:0:/usr/data/humbnail/b47.png;'
  }});
  assert.deepEqual(P.picturePaths(oldFile), ['/downloads/humbnail/b47.png', '/downloads/humbnail/model%20sample.png']);
});

test('each sensor has its own measured range and keeps fractional peaks and dips', () => {
  const samples = [
    P.temperatureSample({nozzleTemp: 220.4, bedTemp0: 49, boxTemp: 36.1}, 100),
    P.temperatureSample({nozzleTemp: 218.5, bedTemp0: 51, boxTemp: 35.9}, 300),
    P.temperatureSample({}, 500)
  ];
  assert.deepEqual(P.temperatureRange(samples, 'nozzle'), [208.5, 230.4]);
  assert.deepEqual(P.temperatureRange(samples, 'bed'), [39, 61]);
  assert.deepEqual(P.temperatureRange(samples, 'chamber'), [25.9, 46.1]);
  assert.equal(P.temperatureRange(samples.slice(2), 'chamber'), null);
});

test('upload names: spaces become underscores, only G-code, nothing a path could hide in', () => {
  assert.equal(P.uploadName('my part.gcode'), 'my_part.gcode');
  assert.equal(P.uploadName('C:\\prints\\Кубик.GCODE'), 'Кубик.GCODE');
  assert.equal(P.uploadName('model.stl'), null);
  assert.equal(P.uploadName('a<b.gcode'), null);
  assert.equal(P.uploadName('x'.repeat(200) + '.gcode'), null);
});

test('the requests the screen sends', () => {
  assert.deepEqual(P.requests.slots(), { method: 'get', params: { boxsInfo: 1 } });
  assert.deepEqual(P.requests.files(), { method: 'get', params: { reqGcodeFile: 1 } });
  assert.deepEqual(P.requests.pause(), { method: 'set', params: { pause: 1 } });
  assert.deepEqual(P.requests.resume(), { method: 'set', params: { pause: 0 } });
  assert.deepEqual(P.requests.stop(), { method: 'set', params: { stop: 1 } });
  assert.deepEqual(P.requests.light(false), { method: 'set', params: { lightSw: 0 } });
  assert.deepEqual(P.requests.nozzle(215), { method: 'set', params: { nozzleTempControl: 215 } });
  assert.deepEqual(P.requests.bed(60), { method: 'set', params: { bedTempControl: { num: 0, val: 60 } } });
  assert.deepEqual(P.requests.start('/usr/data/printer_data/gcodes/benchy.gcode'),
    { method: 'set', params: { opGcodeFile: 'printprt:/usr/data/printer_data/gcodes/benchy.gcode' } });
  // A printer that reports its calibration setting gets it repeated with the start.
  assert.deepEqual(P.requests.start('/usr/data/printer_data/gcodes/benchy.gcode', 0),
    { method: 'set', params: { opGcodeFile: 'printprt:/usr/data/printer_data/gcodes/benchy.gcode', enableSelfTest: 0 } });
});

// The end of a file as OrcaSlicer writes it: its settings as comments.
const SLICED = [
  'G1 X10 Y10 E0.5', 'M104 S0',
  '; CONFIG_BLOCK_START',
  '; filament_colour = #7A92AC;#FF0000;#FFFFFF',
  '; filament_settings_id = "Generic PETG";"Hyper PLA";"Generic ABS"',
  '; filament_type = PETG;PLA;ABS',
  '; CONFIG_BLOCK_END', '',
].join('\r\n');

test('the filaments a sliced file was made for are read from its settings comments', () => {
  assert.deepEqual(P.gcodeFilaments(SLICED), [
    { index: 0, type: 'PETG', color: '#7A92AC' },
    { index: 1, type: 'PLA', color: '#FF0000' },
    { index: 2, type: 'ABS', color: '#FFFFFF' },
  ]);
  assert.deepEqual(P.gcodeFilaments('; filament_colour = "#00ff00"\n; filament_type = PLA\n'),
    [{ index: 0, type: 'PLA', color: '#00FF00' }],
    'a file that names no materials still names its colours');
  assert.equal(P.gcodeFilaments('G28\nG1 X1\n'), null, 'a file without settings');
  assert.equal(P.gcodeFilaments('; filament_colour = "#00ff00"\n'), null, 'a file without a material type');
  assert.equal(P.gcodeFilaments('; filament_colour = red;#00FF00\n'), null, 'a colour that cannot be read');
  assert.equal(P.gcodeFilaments('; filament_colour = ' + Array(18).join('#000000;') + '#000000\n'), null,
    'more filaments than a printer can be told about');
  assert.equal(P.gcodeFilaments(null), null);
});

test('only loaded CFS slots can feed a filament; the spool holder and empty slots cannot', () => {
  const slots = P.cfsSlots(P.boxes(SELECTED));
  assert.deepEqual(slots, [
    { key: '1:0', boxId: 1, boxNumber: 1, id: 0, letter: 'A', type: 'PETG', name: 'Generic PETG', color: '#7A92AC' },
    { key: '1:1', boxId: 1, boxNumber: 1, id: 1, letter: 'B', type: 'PLA', name: 'Hyper PLA', color: '#BA552A' },
  ]);
  assert.deepEqual(P.cfsSlots([]), []);
  assert.deepEqual(P.cfsSlots(null), []);
});

test('the slots a real K1C with a CFS offers for a print', () => {
  // The capture ends after the second CFS slot; the TPU on the spool holder is not offered.
  const slots = P.cfsSlots(P.boxes(printing.boxsInfo));
  assert.deepEqual(slots.map((slot) => [slot.key, slot.letter, slot.type, slot.color]), [
    ['1:0', 'A', 'PLA', '#FFFFFF'],
    ['1:1', 'B', slots[1].type, '#010101'],
  ]);
});

test('the slot offered first: the same material in the nearest colour, else the slot in the same place', () => {
  const slots = [
    { key: '1:0', type: 'PLA', color: '#FFFFFF' },
    { key: '1:1', type: 'PETG', color: '#FF0000' },
    { key: '1:2', type: 'PLA', color: '#F01010' },
  ];
  assert.equal(P.defaultSlot({ index: 0, type: 'PLA', color: '#FF0000' }, slots).key, '1:2');
  assert.equal(P.defaultSlot({ index: 0, type: 'pla', color: '#FEFEFE' }, slots).key, '1:0');
  assert.equal(P.defaultSlot({ index: 1, type: 'ABS', color: '#FFFFFF' }, slots).key, '1:1', 'no such material');
  assert.equal(P.defaultSlot({ index: 7, type: '', color: '#FFFFFF' }, slots).key, '1:2', 'more filaments than slots');
  assert.equal(P.defaultSlot({ index: 0, type: 'PLA', color: '#FFFFFF' }, []), null);
});

test('a print through the CFS: each filament of the file by its place, then the start', () => {
  const path = '/usr/data/printer_data/gcodes/two_colours.gcode';
  const slots = P.cfsSlots(P.boxes(SELECTED));
  const filaments = [{ index: 0, type: 'ABS', color: '#000000' }, { index: 4, type: 'PLA', color: '#ABCDEF' },
    { index: 8, type: 'PETG', color: '#EEFF00' }];
  assert.deepEqual(P.requests.colorMatch(path, filaments, [slots[1], slots[0], slots[1]]),
    { method: 'set', params: { colorMatch: {
    path: path,
    list: [
      { id: 'T1A', type: 'ABS', color: '#000000', boxId: 1, materialId: 1 },
      { id: 'T2A', type: 'PLA', color: '#abcdef', boxId: 1, materialId: 0 },
      { id: 'T3A', type: 'PETG', color: '#eeff00', boxId: 1, materialId: 1 },
    ],
  } } });
  assert.deepEqual(P.requests.multiColorPrint(path, 1),
    { method: 'set', params: { multiColorPrint: { gcode: path, enableSelfTest: 1 } } });
  assert.deepEqual(P.requests.multiColorPrint(path, null),
    { method: 'set', params: { multiColorPrint: { gcode: path, enableSelfTest: 0 } } });
});

test('moving, homing, fans, speed, feeding: the requests of the Creality Print device page', () => {
  assert.deepEqual(P.requests.move('x', -10), { method: 'set', params: { setPosition: 'X-10 F3000' } });
  assert.deepEqual(P.requests.move('z', 0.1), { method: 'set', params: { setPosition: 'Z0.1 F600' } });
  assert.deepEqual(P.requests.home('xy'), { method: 'set', params: { autohome: 'X Y' } });
  assert.deepEqual(P.requests.home('z'), { method: 'set', params: { autohome: 'Z' } });
  assert.deepEqual(P.requests.fanSwitch('model', true), { method: 'set', params: { fan: 1 } });
  assert.deepEqual(P.requests.fanSwitch('case', false), { method: 'set', params: { fanCase: 0 } });
  // The case fan is P1 and the auxiliary P2, as Creality Print numbers them.
  assert.deepEqual(P.requests.fanSpeed('auxiliary', 80), { method: 'set', params: { gcodeCmd: 'M106 P2 S204' } });
  assert.deepEqual(P.requests.fanSpeed('case', 100), { method: 'set', params: { gcodeCmd: 'M106 P1 S255' } });
  assert.deepEqual(P.requests.speed(125), { method: 'set', params: { setFeedratePct: 125 } });
  assert.deepEqual(P.requests.feed(1, 2, false), { method: 'set', params: { feedInOrOut: { boxId: 1, materialId: 2, isFeed: 0 } } });
  assert.deepEqual(P.requests.deleteFile('/usr/data/printer_data/gcodes/a.gcode'),
    { method: 'set', params: { opGcodeFile: 'deleteprt:/usr/data/printer_data/gcodes/a.gcode' } });
  assert.deepEqual(P.SPEED_MODES.map((mode) => mode.percent), [25, 50, 100, 125, 150, 200]);
  assert.deepEqual(P.requests.speed(200), { method: 'set', params: { setFeedratePct: 200 } });
});

test('position and homed axes as a K1C writes them', () => {
  const view = P.view(realStatus({ curPosition: 'X:147 Y:25 Z:01', autohome: 'X:1 Y:1 Z:0' }));
  assert.deepEqual(view.position, { x: 147, y: 25, z: 1 });
  assert.deepEqual(view.homed, { x: true, y: true, z: false });
  assert.equal(view.canMove, true);
  assert.equal(P.view(realStatus({ curPosition: 'garbage' })).position, null);
});

test('past prints and timelapses are answers, not status', () => {
  const past = P.history({ historyList: [
    { id: 2, filename: '/usr/data/printer_data/gcodes/old.gcode', starttime: 1794900000, usagetime: 5400, printfinish: 0 },
    { id: 3, filename: '/usr/data/printer_data/gcodes/cube.gcode', starttime: 1795000000, usagetime: 1260, printfinish: 1 },
  ] });
  assert.deepEqual(past.map((entry) => [entry.name, entry.result, entry.duration]),
    [['cube.gcode', 'finished', 1260], ['old.gcode', 'failed', 5400]]);
  assert.deepEqual(P.timelapses({ elapseVideoList: [] }), []);
  const video = P.timelapses({ elapseVideoList: [
    { name: 'print.gcode', video: 'archive/print.mp4', starttime: 1795000000 },
    { name: 'unsafe.gcode', video: '../private.mp4' },
  ] });
  assert.deepEqual(video.map((entry) => [entry.name, entry.file, entry.videoPath]), [
    ['print.gcode', 'print.mp4', 'archive/print.mp4'],
    ['unsafe.gcode', 'private.mp4', ''],
  ]);
  assert.equal(P.history({ state: 1 }), null);
  const status = {};
  P.mergeStatus(status, { historyList: [], elapseVideoList: [], state: 0 });
  assert.deepEqual(Object.keys(status), ['state']);
  assert.equal(P.thumbnailPath('/usr/data/printer_data/gcodes/my part.gcode'), '/downloads/humbnail/my%20part.png');
});

test('the console lets through only its list, by the same cases as the plugin', () => {
  const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'console_commands.json'), 'utf8')).cases;
  for (const entry of cases) {
    const status = Object.assign({ state: entry.state === undefined ? 0 : entry.state }, entry.limits || {});
    const result = P.consoleCommand(entry.line, status);
    if ('expect' in entry) assert.deepEqual(result, { command: entry.expect }, entry.line);
    else assert.deepEqual(result, { refused: entry.refused }, entry.line);
  }
  assert.deepEqual(P.requests.gcode('G28'), { method: 'set', params: { gcodeCmd: 'G28' } });
  // The panels' own fan speeds pass the console's rules too.
  assert.deepEqual(P.consoleCommand(P.requests.fanSpeed('auxiliary', 80).params.gcodeCmd, { state: 1 }), { command: 'M106 P2 S204' });
});

test('the heartbeat is recognised and answered with the text the firmware expects', () => {
  assert.equal(P.isHeartbeat({ ModeCode: 'heart_beat' }), true);
  assert.equal(P.isHeartbeat({ state: 1 }), false);
  assert.equal(P.HEARTBEAT_REPLY, 'ok');
});

test('firmware that encrypts its camera is told apart from a camera that is off or open', () => {
  const encrypted = {video: 1, webrtcSupport: 1, features: ['videoInfo.videoEncryption', 'printSettings.filamentRemaining']};
  assert.equal(P.view(realStatus(encrypted)).camera, 'encrypted');
  assert.equal(P.view(realStatus({...encrypted, video: 0})).camera, null);
  assert.equal(P.view(realStatus({features: ['printSettings.filamentRemaining']})).camera, 'webrtc');
  assert.equal(P.view(realStatus({features: 'videoInfo.videoEncryption'})).camera, 'webrtc');
});

test('an own camera address is kept only as a plain http(s) address for the custom mode', (t) => {
  const {screen} = feedScreen(t, 'bridge');
  const good = 'http://192.168.1.10:1984/api/stream.mjpeg?src=k2';
  assert.equal(screen.customCameraUrl(good), good);
  assert.equal(screen.customCameraUrl('https://cam.example/stream'), 'https://cam.example/stream');
  for (const bad of ['', 'ftp://cam.example/', 'javascript:alert(1)', 'http://user:pw@cam.example/',
    'http://user@cam.example/', 'http://cam.example/a b', 'http://cam.example/#x', 'http://cam.example:0/',
    '//cam.example/', 'http://', 'http://' + 'a'.repeat(2050), 'http://cam.example/\u0000', null, 42]) {
    assert.equal(screen.customCameraUrl(bad), '', String(bad).slice(0, 40));
  }
  screen.app.host = 'printer.test';
  screen.app.httpPort = 80;
  const address = screen.addressText();
  screen.app.connections = {[address]: {cameraMode: 'custom', cameraUrl: good}};
  assert.equal(screen.printerOptions().cameraMode, 'custom');
  assert.equal(screen.printerOptions().cameraUrl, good);
  screen.app.connections = {[address]: {cameraMode: 'custom', cameraUrl: 'http://user@cam.example/'}};
  assert.equal(screen.printerOptions().cameraMode, 'auto');
  assert.equal(screen.printerOptions().cameraUrl, undefined);
});
