'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const P = require('./creality_connect_ui/protocol.js');
const wire = require('./fixtures/creality_lan_catalog_source_fixture.json');
const status = require('./fixtures/k1c_2025_cfs_printing.json');
const clean = value => JSON.parse(JSON.stringify(value));

test('direct catalog normalization drops unsupported fields, bounds input and keeps different ranges', () => {
  const fragment = {base: {...wire[0].base, name: 'Single bound', minTemp: '215.00000001', maxTemp: '240.5'}};
  const reversed = {base: {...wire[0].base, name: 'Invalid bounds', minTemp: 300, maxTemp: 200}};
  const profiles = P.filamentCatalog([...wire, ...wire, fragment, reversed], 'printer', true);
  assert.deepEqual(profiles.map(p => [p.name, p.minTemp, p.maxTemp]), [
    ['Hyper PLA', 190, 240], ['Hyper PLA', 200, 250], ['Workshop PETG', 220, 265],
    ['Single bound', 215, null], ['Invalid bounds', null, null],
  ]);
  assert.ok(profiles.every(item => item.source === 'printer' &&
    Object.keys(item).sort().join() === 'maxTemp,minTemp,name,source,type,vendor'));
  assert.equal(P.filamentCatalog({Creality: wire}, 'printer', true), null);
  assert.deepEqual(P.filamentCatalog([...Array(512).fill(null), ...wire], 'printer', true), []);
  for (const name of ['A'.repeat(61), 'Bad\nname']) {
    assert.deepEqual(P.filamentCatalog([{base: {name, meterialType: 'PLA'}}], 'printer', true), []);
  }
  assert.deepEqual(P.filamentCatalog(profiles, 'orca', false), []);
});

class Element {
  constructor(tag, attrs, children) {
    this.tag = tag;
    this.children = [].concat(children || []);
    this.events = attrs || {};
    this.value = this.events.value ?? '';
    this.hidden = Boolean(this.events.hidden);
    this.validity = {valid: true};
  }
  set value(value) { this.inputValue = String(value); }
  get value() { return this.inputValue; }
  set textContent(value) { this.text = value; this.children = []; }
  appendChild(child) { this.children.push(child); }
  setAttribute() {}
  focus() {}
}

function ui(t, mode) {
  t.mock.timers.enable({apis: ['setTimeout', 'setInterval']});
  let socket;
  let dialog;
  const sent = [];
  const screen = vm.createContext({
    CCProtocol: P,
    document: {getElementById: () => ({textContent: JSON.stringify({mode, locale: 'en', strings: {}})}), addEventListener() {}},
    window: {setTimeout, clearTimeout, setInterval, addEventListener() {}, orca: {postMessage: message => sent.push(message)}},
    WebSocket: class {
      constructor() { socket = this; this.readyState = 1; }
      send(data) { sent.push(JSON.parse(data)); }
      close() { this.readyState = 3; }
    },
  });
  for (const file of ['app.js', 'panels.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, 'creality_connect_ui', file), 'utf8'), screen);
  }
  Object.assign(screen, {
    render() {}, toast() {}, h: (tag, attrs, children) => new Element(tag, attrs, children),
    confirm: options => { dialog = options; return {disabled: false}; },
    closeDialog: () => { if (dialog) dialog.onClose(); dialog = null; },
  });
  function link(state) {
    if (mode === 'direct') state === 'online' ? socket.onopen() : socket.onclose();
    else bridge({type: 'link', state});
  }
  function bridge(message, tag = screen.app.tag) { screen.onPluginMessage({...message, tag}); }
  function frame(data) {
    if (mode === 'direct') socket.onmessage({data: JSON.stringify(data)});
    else bridge({type: 'frame', data});
  }
  function start(host = 'first.test') {
    screen.connectTo({host, httpPort: 80}, '');
    link('online');
    frame({boxsInfo: status.boxsInfo, state: 0});
  }
  function open() {
    const box = P.boxes(screen.app.status.boxsInfo).find(box => box.boxId === 1);
    const slot = box.slots[0];
    screen.openMaterialEditor(box, slot);
    return screen.materialEditor;
  }
  return {
    screen, sent, bridge, frame, start, open, link, socket: () => socket, close: () => screen.closeDialog(),
    reads: () => sent.filter(m => (m.payload || m).params?.reqMaterials === 1),
  };
}

test('bridge editor deduplicates reads, keeps draft on replies and applies explicit profile only to fields', t => {
  const env = ui(t, 'bridge');
  env.start();
  env.open();
  env.close();
  const editor = env.open();
  const original = {color: editor.controls.color.value, pressure: editor.controls.pressure.value};
  editor.controls.vendor.value = 'Typed while loading';
  editor.controls.name.value = 'Custom draft';
  assert.equal(env.reads().length, 1);
  assert.equal(env.reads()[0].tag, env.screen.app.tag);

  const choices = [{source: 'orca', vendor: 'Example Orca', type: 'PETG', name: 'Orca PETG', minTemp: 210, maxTemp: 260}];
  const printer = P.filamentCatalog(wire, 'printer', true);
  env.bridge({type: 'filament_choices', requestId: editor.choicesRequest - 1, choices});
  env.bridge({type: 'frame', data: {}, filamentCatalog: printer}, env.screen.app.tag - 1);
  assert.equal(editor.profiles.size, 0);
  env.bridge({type: 'filament_choices', requestId: editor.choicesRequest, choices});
  env.bridge({type: 'frame', data: {}, filamentCatalog: printer});
  assert.equal(editor.controls.vendor.value, 'Typed while loading');
  assert.equal(editor.controls.name.value, 'Custom draft');
  assert.equal(editor.profileChoice.value, '');
  assert.deepEqual(editor.profileChoice.children.map(child => child.events.label), [
    undefined, 'slot_catalog_printer', 'slot_catalog_orca',
  ]);
  const variants = editor.profileChoice.children[1].children.filter(o => o.events.text.includes('Hyper PLA'));
  assert.equal(variants.length, 2);
  assert.notEqual(variants[0].events.text, variants[1].events.text);
  editor.profileChoice.value = variants[1].value;
  editor.profileChoice.events.onchange();
  assert.deepEqual([editor.controls.vendor.value, editor.controls.type.value, editor.controls.name.value,
    editor.controls.minTemp.value, editor.controls.maxTemp.value], ['Creality', 'PLA', 'Hyper PLA', '200', '250']);
  assert.deepEqual(clean({color: editor.controls.color.value, pressure: editor.controls.pressure.value}), original);
  assert.equal(env.sent.filter(m => m.payload?.method === 'set').length, 0);
  env.close();
  assert.equal(env.open().profiles.size, 3);
  assert.equal(env.reads().length, 1);
});

test('editor first loads catalogs when printing ends and copies only a writable range bound', t => {
  const env = ui(t, 'bridge');
  env.start();
  env.frame({state: 1});
  const editor = env.open();
  assert.equal(editor.fields.disabled, true);
  assert.equal(env.reads().length, 0);
  assert.equal(env.sent.filter(m => m.type === 'filament_choices').length, 0);
  env.frame({state: 0});
  assert.equal(editor.fields.disabled, false);
  assert.equal(env.reads().length, 1);
  const request = env.sent.find(m => m.type === 'filament_choices');
  assert.equal(typeof request.requestId, 'number');
  env.frame({state: 1});
  env.frame({state: 0});
  assert.equal(env.reads().length, 1);
  assert.equal(env.sent.filter(m => m.type === 'filament_choices').length, 1);
  env.bridge({type: 'filament_choices', requestId: request.requestId, choices: [
    {source: 'orca', type: 'TPU', vendor: 'Orca', name: 'Late flexible filament', minTemp: null, maxTemp: null},
  ]});
  const typeField = editor.fields.children.find(child => child.children.includes(editor.controls.type));
  assert.ok(typeField.children[1].children.some(option => option.value === 'TPU'));
  const originalMaximum = editor.controls.maxTemp.value;
  const catalog = P.filamentCatalog([{base: {...wire[0].base, name: 'Single bound',
    minTemp: 215 + 1e-8, maxTemp: 240.5}}], 'printer', true);
  env.bridge({type: 'frame', data: {}, filamentCatalog: catalog});
  editor.profileChoice.value = editor.profileChoice.children[1].children[0].value;
  editor.profileChoice.events.onchange();
  assert.equal(editor.controls.maxTemp.value, originalMaximum);
  const draft = Object.fromEntries(Object.entries(editor.controls).map(([key, input]) => [key, input.value]));
  const slot = P.materialSlot(env.screen.app.status, editor.boxId, editor.slotId);
  assert.deepEqual(P.materialPatch(slot, draft, env.screen.app.status), {name: 'Single bound', minTemp: 215});
});

test('only Other opens the manual type field and catalog replies preserve its draft', t => {
  const env = ui(t, 'bridge');
  env.start();
  const editor = env.open();
  const input = editor.controls.type;
  const typeField = editor.fields.children.find(child => child.children.includes(input));
  const select = typeField.children[1];
  const originalType = input.value;
  assert.equal(select.tag, 'select');
  assert.equal(select.value, originalType);
  assert.equal(input.hidden, true);

  select.value = '';
  select.events.onchange();
  assert.equal(input.hidden, false);
  assert.equal(input.value, originalType);
  input.value = 'PA';
  input.events.oninput({target: input});
  env.bridge({type: 'filament_choices', requestId: editor.choicesRequest, choices: [
    {source: 'orca', type: 'PA', vendor: 'Orca', name: 'PA profile', minTemp: null, maxTemp: null},
  ]});
  assert.equal(select.value, '');
  assert.equal(input.hidden, false);
  assert.equal(input.value, 'PA');
  const patch = () => {
    const draft = Object.fromEntries(Object.entries(editor.controls).map(([key, control]) => [key, control.value]));
    return P.materialPatch(P.materialSlot(env.screen.app.status, editor.boxId, editor.slotId), draft, env.screen.app.status);
  };
  assert.deepEqual(patch(), {type: 'PA'});

  select.value = originalType;
  select.events.onchange();
  assert.equal(input.hidden, true);
  assert.equal(input.value, originalType);
  assert.deepEqual(patch(), {});
  select.value = '';
  select.events.onchange();
  assert.equal(input.value, 'PA');
  editor.profileChoice.value = editor.profileChoice.children[1].children[0].value;
  editor.profileChoice.events.onchange();
  assert.equal(select.value, 'PA');
  assert.equal(input.hidden, true);
  assert.deepEqual(patch(), {vendor: 'Orca', type: 'PA', name: 'PA profile'});
  assert.equal(env.sent.some(message => message.payload?.method === 'set'), false);
});

test('direct editor timeouts require a manual retry and a new connection starts without the old catalog', t => {
  const env = ui(t, 'direct');
  env.start();
  let editor = env.open();
  assert.equal(env.reads().length, 1);
  t.mock.timers.tick(6500);
  assert.equal(editor.catalogRetry.hidden, false);
  assert.equal(editor.profileChoice.children.length, 1);
  editor.controls.name.value = 'My manual draft';
  env.frame({retMaterials: wire});
  assert.equal(editor.profiles.size, 0);
  editor.catalogRetry.events.onclick();
  editor.catalogRetry.events.onclick();
  assert.equal(env.reads().length, 2);
  env.frame({retMaterials: wire});
  assert.equal(editor.controls.name.value, 'My manual draft');
  assert.equal(editor.profiles.size, 3);
  assert.deepEqual(editor.profileChoice.children.map(child => child.events.label), [undefined, 'slot_catalog_printer']);
  assert.equal(env.sent.some(m => m.type === 'filament_choices'), false);
  assert.equal(Object.hasOwn(env.screen.app.status, 'retMaterials'), false);
  const firstSocket = env.socket();
  env.start('second.test');
  editor = env.open();
  assert.equal(editor.profiles.size, 0);
  firstSocket.onmessage({data: JSON.stringify({retMaterials: wire})});
  assert.equal(editor.profiles.size, 0);
  env.frame({retMaterials: []});
  assert.equal(editor.catalogRetry.hidden, false);
  assert.equal(env.reads().length, 3);
});
