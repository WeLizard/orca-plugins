'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const panels = fs.readFileSync(path.join(__dirname, 'creality_connect_ui/panels.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
const offer = [
  'v=0', 'm=video 9 UDP/TLS/RTP/SAVPF 96 45 104 105 106', 'a=ice-ufrag:test', 'a=mid:0',
  'a=rtpmap:96 VP8/90000', 'a=rtpmap:45 H264/90000', 'a=rtpmap:104 H264/90000',
  'a=fmtp:104 packetization-mode=1', 'a=rtcp-fb:104 nack pli', 'a=rtcp-fb:* transport-cc',
  'a=rtpmap:105 rtx/90000', 'a=fmtp:105 apt=104', 'a=rtpmap:106 H264/90000', ''
].join('\r\n');

function eventTarget() {
  const events = new Map();
  return {
    addEventListener(name, handler) {
      if (!events.has(name)) events.set(name, new Set());
      events.get(name).add(handler);
    },
    removeEventListener(name, handler) { events.get(name)?.delete(handler); },
    emit(name) { for (const handler of events.get(name) || []) handler({ type: name }); },
    count(name) { return events.get(name)?.size || 0; },
  };
}

function element(tag, attrs = {}, children = []) {
  const classes = new Set((attrs.class || '').split(' '));
  const styles = new Map();
  const el = {
    tag, ...attrs, ...eventTarget(), dataset: {}, isConnected: true,
    rect: { width: 640, height: 360 }, getBoundingClientRect() { return this.rect; },
    style: { setProperty: (name, value) => styles.set(name, value), getPropertyValue: name => styles.get(name) },
    classList: { add: name => classes.add(name), remove: name => classes.delete(name), contains: name => classes.has(name),
      toggle: (name, value) => value ? classes.add(name) : classes.delete(name) },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
    closest(selector) { return classes.has(selector.slice(1)) ? this : this.parentElement?.closest(selector); },
    replaceChildren(...items) {
      this.children = items.filter(item => item && typeof item === 'object');
      for (const item of this.children) item.parentElement = this;
    },
    replaceWith(item) {
      const parent = this.parentElement;
      parent.replaceChildren(...parent.children.map(child => child === this ? item : child));
    },
    find(predicate) {
      return predicate(this) ? this : this.children.map(child => child.find(predicate)).find(Boolean);
    },
    click() { if (!this.disabled && !this.hidden) this.onclick?.(); },
  };
  el.replaceChildren(...[].concat(children));
  return el;
}

function player(t, directFetch, deferStart = false, fixture = {}) {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  const peers = [], messages = [], states = [];
  const timers = new Set(), observers = new Set();
  const resizeObservers = new Set(), prompts = [];
  const winEvents = eventTarget(), docEvents = eventTarget();
  const doc = { ...docEvents, hidden: false, getElementById: () => ({}) };
  let now = 0;
  const video = {
    readyState: 0, videoWidth: 0,
    _cameraMark() {}, _cameraRetryNotice() {},
    _cameraState(state, reason) { states.push([state, reason]); }
  };
  class Peer {
    constructor(config) {
      assert.equal(config.iceServers.length, 0);
      peers.push(this);
    }
    addTransceiver(kind, { direction }) {
      assert.equal(kind, 'video');
      assert.equal(direction, 'sendrecv');
    }
    async createOffer() {
      const sdp = typeof fixture.offer === 'function' ? fixture.offer(peers.indexOf(this)) : fixture.offer || offer;
      return { type: 'offer', sdp };
    }
    async setLocalDescription(offer) { this.localDescription = offer; }
    async setRemoteDescription(answer) {
      if (this.rejectRemote) throw new Error('unusable SDP');
      this.answer = answer;
    }
    async getStats() {
      this.polls = (this.polls || 0) + 1;
      if (this.readStats) return this.readStats();
      return this.stats || [{ type: 'inbound-rtp', kind: 'video', bytesReceived: this.bytes || 0 }];
    }
    close() {
      this.closeCalls = (this.closeCalls || 0) + 1;
      this.closed = true;
      this.connectionState = 'closed';
      this.signalingState = 'closed';
    }
    complete() {
      this.iceGatheringState = 'complete';
      this.onicegatheringstatechange?.();
      this.onicecandidate?.({ candidate: null });
    }
  }
  const context = {
    window: {
      ...winEvents,
      location: { pathname: '/device/' + '0'.repeat(32) },
      setTimeout(callback, ms) {
        const handle = setTimeout(() => { timers.delete(handle); callback(); }, ms);
        timers.add(handle);
        return handle;
      },
      clearTimeout(handle) { timers.delete(handle); clearTimeout(handle); },
      setInterval(callback, ms) { const handle = setInterval(callback, ms); timers.add(handle); return handle; },
      clearInterval(handle) { timers.delete(handle); clearInterval(handle); },
      RTCPeerConnection: Peer
    },
    document: doc, BOOT: { locale: 'en', version: '0.0.1', build: '0123456789', deviceCamera: fixture.device },
    XMLHttpRequest: fixture.XMLHttpRequest, ICONS: {}, t: key => key,
    performance: { now: () => now },
    h: element, icon: () => element('svg'), pad2: n => String(n).padStart(2, '0'),
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe() { observers.add(this); }
      disconnect() { observers.delete(this); }
    },
    ResizeObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(target) { this.target = target; resizeObservers.add(this); }
      disconnect() { resizeObservers.delete(this); }
    },
    app: { mode: directFetch || fixture.device ? 'direct' : 'bridge', tag: 1, host: 'printer.example', status: {} },
    bridge: { post: message => messages.push(message) },
    fetch: directFetch, urlHost: host => host, addressText: () => context.app.host,
    parseAddress: value => /^[a-z.]+$/.test(value) ? { host: value } : null,
    printerOptions: () => ({ webrtcPort: fixture.webrtcPort || 8000, mjpegPort: 8080, cameraMode: 'auto', ...fixture.options }),
    openAdvanced: () => prompts.push('advanced'),
    toast() {}, confirm: options => prompts.push(options), btoa, atob
  };
  vm.runInNewContext(panels, context);
  context.render = function () {};
  const status = { parentElement: {}, closest: () => ({ classList: { remove() {} } }) };
  if (!deferStart) context.connectCamera(video, status, {});
  async function answer(sdp = 'answer', metadata = {}) {
    await flush();
    peers.at(-1).complete();
    const requestId = messages.at(-1).requestId;
    context.handleCameraAnswer({ requestId, sdp, ...metadata });
    await flush();
  }
  async function tick(ms) { now += ms; t.mock.timers.tick(ms); await flush(); }
  function visibility(hidden, elapsed = 0) { now += elapsed; doc.hidden = hidden; docEvents.emit('visibilitychange'); }
  function unmount(frame) {
    frame.isConnected = false;
    for (const observer of observers) observer.callback();
  }
  return { context, peers, messages, states, video, status, answer, tick, visibility, unmount,
    timers, observers, resizeObservers, prompts, docEvents, winEvents };
}

test('the complete first browser offer preserves the late LAN candidate and H.264 alternate uses a single original payload', async t => {
  const p = player(t);
  await flush();
  const peer = p.peers[0];
  peer.onicecandidate({ candidate: { protocol: 'udp', type: 'host' } });
  await p.tick(2400);
  assert.equal(p.messages.length, 0);
  const candidate = 'a=candidate:1 1 udp 10 192.0.2.1 53912 typ host\r\n';
  peer.localDescription.sdp += candidate;
  await p.answer();
  assert.equal(p.messages.length, 1);
  assert.equal(p.messages[0].sdp, offer + candidate);
  peer.iceConnectionState = 'failed';
  peer.oniceconnectionstatechange();
  await flush();
  p.peers[1].localDescription.sdp += candidate;
  await p.answer();
  assert.equal(p.messages.length, 2);
  const sent = p.messages[1].sdp;
  assert.match(sent, /m=video 9 UDP\/TLS\/RTP\/SAVPF 104\r\n/);
  assert.match(sent, /a=rtpmap:104 H264\/90000/);
  assert.match(sent, /a=fmtp:104 packetization-mode=1/);
  assert.match(sent, /a=rtcp-fb:104 nack pli/);
  assert.match(sent, /a=rtcp-fb:\* transport-cc/);
  assert.match(sent, /a=ice-ufrag:test/);
  assert.match(sent, /a=candidate:1 1 udp/);
  assert.doesNotMatch(sent, /a=(rtpmap|rtcp-fb|fmtp):(96|45|105|106) /);
  assert.equal(p.peers[1].localDescription.sdp.startsWith(offer), true);
  const vp8 = 'v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 VP8/90000\r\n';
  assert.equal(p.context.crealityCameraOffer(vp8), vp8);
  await p.tick(4000);
  assert.equal(p.peers[1].closed, undefined);
  p.context.resetCameraConnection(p.video);
});

test('Device HTTP uses same-origin XHR and renews only a known expired key', async t => {
  const calls = [];
  class Xhr {
    open(method, path) { this.method = method; this.path = path; this.headers = {}; }
    setRequestHeader(name, value) { this.headers[name] = value; }
    abort() { this.aborted = true; }
    send(body) { this.body = JSON.parse(body); calls.push(this); }
    reply(status, data) { this.status = status; this.responseText = JSON.stringify(data); this.onload(); }
  }
  const key = 'a'.repeat(48);
  const p = player(t, undefined, false, { device: { key, address: 'printer.example' }, XMLHttpRequest: Xhr });
  await flush();
  p.peers[0].complete();
  await flush();
  assert.equal(calls[0].method, 'POST');
  assert.match(calls[0].path, /^\/device\/0{32}\/camera$/);
  assert.deepEqual(calls[0].headers, { 'Content-Type': 'application/json', 'X-Creality-Camera-Key': key });
  assert.deepEqual(calls[0].body, { sdp: offer, routeCandidate: false });
  assert.equal(p.video._cameraAttempt.mode, 'bridge');
  calls[0].reply(409, {});
  assert.match(calls[1].path, /\/camera-key$/);
  assert.deepEqual(calls[1].body, {});
  const renewed = 'b'.repeat(48);
  calls[1].reply(200, { key: renewed });
  assert.equal(calls[2].headers['X-Creality-Camera-Key'], renewed);
  calls[2].onerror();
  await flush();
  assert.equal(calls.length, 3, 'lost exchange is not automatically repeated');
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
});

test('Device HTTP never signals its camera while showing another printer', async t => {
  class Xhr { constructor() { assert.fail('printer mismatch must not signal the camera'); } }
  const p = player(t, undefined, false, {
    device: { key: 'a'.repeat(48), address: 'other.example' }, XMLHttpRequest: Xhr
  });
  await flush();
  p.peers[0].complete();
  await flush();
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
});

test('a connected camera without video retries once, then reports the media failure', async t => {
  const p = player(t);
  for (let i = 0; i < 2; i++) {
    await p.answer();
    const peer = p.peers[i];
    if (i === 1) assert.equal(p.messages[1].sdp, p.context.crealityCameraOffer(offer));
    peer.iceConnectionState = 'connected';
    peer.oniceconnectionstatechange();
    await p.tick(8000);
    await p.tick(12000);
    assert.equal(peer.closed, true);
  }
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_no_frames']);
  await p.tick(70000);
  assert.equal(p.peers.length, 2);
});

test('late video packets keep the peer alive until a frame is available', async t => {
  const p = player(t);
  await p.answer('answer', { canRouteCandidate: true });
  const peer = p.peers[0];
  peer.iceConnectionState = 'connected';
  await p.tick(8000);
  peer.bytes = 2048;
  await p.tick(500);
  await p.tick(12000);
  assert.equal(peer.closed, undefined);
  p.video.videoWidth = 640;
  p.video.readyState = 2;
  p.video.onloadeddata();
  await p.tick(70000);
  assert.equal(p.peers.length, 1);
  assert.deepEqual(p.states.at(-1), ['playing', undefined]);
  peer.iceConnectionState = 'failed';
  peer.oniceconnectionstatechange();
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_ice_failed']);
  assert.equal(p.messages.length, 1, 'a shown frame disables every automatic alternate');
});

test('packets without a displayable frame get a distinct final error', async t => {
  const p = player(t);
  for (let i = 0; i < 2; i++) {
    await p.answer('answer', { canRouteCandidate: true });
    p.peers[i].iceConnectionState = 'connected';
    p.peers[i].bytes = 2000;
    await p.tick(500);
    await p.tick(8000);
    await p.tick(12000);
    assert.equal(p.peers[i].closed, undefined);
    await p.tick(48000);
  }
  assert.equal(p.peers.length, 2);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_decode_failed']);
  assert.equal(p.messages[1].routeCandidate, false);
  assert.equal(p.messages[1].sdp, p.context.crealityCameraOffer(offer));
});

test('an expired gathering or a closed player cannot dispatch a late offer', async t => {
  const p = player(t);
  await flush();
  const late = p.peers[0].onicecandidate;
  await p.tick(12000);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_ice_failed']);
  late({ candidate: null });
  assert.equal(p.messages.length, 0);
});

test('an explicit bridge rejection retries the single H.264 alternate once', async t => {
  const p = player(t);
  await flush();
  p.peers[0].complete();
  assert.equal(p.messages[0].sdp, offer);
  p.context.handleCameraAnswer({ requestId: p.messages[0].requestId, canRouteCandidate: true, offerRejected: true });
  await flush();
  p.peers[1].complete();
  assert.equal(p.messages[1].sdp, p.context.crealityCameraOffer(offer));
  assert.equal(p.messages[1].routeCandidate, false);
  p.context.handleCameraAnswer({ requestId: p.messages[1].requestId, offerRejected: true });
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
  assert.equal(p.peers.length, 2);
});

test('an absent bridge answer cannot start a second HTTP exchange', async t => {
  const p = player(t);
  await flush();
  p.peers[0].complete();
  await p.tick(18000);
  p.context.handleCameraAnswer({ requestId: p.messages[0].requestId, offerRejected: true });
  assert.equal(p.peers.length, 1);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
});

test('a busy bridge fails without renegotiating', async t => {
  const p = player(t);
  await flush();
  p.peers[0].complete();
  p.context.handleCameraAnswer({ requestId: p.messages[0].requestId });
  assert.equal(p.peers.length, 1);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
});

test('a browser offer without H.264 cannot retry the same SDP after a reply', async t => {
  const vp8 = 'v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 VP8/90000\r\n';
  const p = player(t, undefined, false, { offer: vp8 });
  await flush();
  p.peers[0].complete();
  p.context.handleCameraAnswer({ requestId: p.messages[0].requestId, offerRejected: true });
  assert.equal(p.messages.length, 1);
  assert.equal(p.messages[0].sdp, vp8);
  assert.equal(p.peers.length, 1);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
});

test('an offer already limited to H.264 cannot be retried just because line endings differ', async t => {
  const h264 = 'v=0\nm=video 9 UDP/TLS/RTP/SAVPF 104\na=rtpmap:104 H264/90000\n';
  const p = player(t, undefined, false, { offer: h264 });
  await p.answer();
  p.peers[0].iceConnectionState = 'failed';
  p.peers[0].oniceconnectionstatechange();
  assert.equal(p.messages.length, 1);
  assert.equal(p.peers.length, 1);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_ice_failed']);
});

test('a second browser peer that loses H.264 sends no duplicate full offer', async t => {
  const vp8 = 'v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 VP8/90000\r\n';
  const p = player(t, undefined, false, { offer: index => index ? vp8 : offer });
  await flush();
  p.peers[0].complete();
  p.context.handleCameraAnswer({ requestId: p.messages[0].requestId, offerRejected: true });
  await flush();
  p.peers[1].complete();
  assert.equal(p.messages.length, 1);
  assert.equal(JSON.parse(p.context.cameraDiagnosticText(p.video)).offerMode, null);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_signaling_failed']);
});

test('direct transport rejection with no readable response never retries', async t => {
  let calls = 0;
  const p = player(t, async () => { calls++; throw new TypeError('blocked before a readable reply'); });
  await flush();
  p.peers[0].complete();
  await flush();
  assert.equal(calls, 1);
  assert.equal(p.peers.length, 1);
  assert.deepEqual(p.states.at(-1), ['failed', 'camera_direct_failed']);
});

test('a bridge with an accepted answer and no video uses one full route alternate after ICE failure', async t => {
  const p = player(t);
  await p.answer('answer', { canRouteCandidate: true, routeCandidateApplied: false });
  assert.equal(p.messages[0].sdp, offer);
  assert.equal(p.messages[0].routeCandidate, false);
  p.peers[0].iceConnectionState = 'failed';
  p.peers[0].oniceconnectionstatechange();
  await p.answer('answer', { canRouteCandidate: true, routeCandidateApplied: true });
  assert.equal(p.messages[1].sdp, offer);
  assert.equal(p.messages[1].routeCandidate, true);
  assert.equal(p.peers[1].localDescription.sdp, offer);
  p.peers[1].iceConnectionState = 'failed';
  p.peers[1].oniceconnectionstatechange();
  await p.tick(60_000);
  const report = JSON.parse(p.context.cameraDiagnosticText(p.video));
  assert.equal(report.offerMode, 'routed-full');
  assert.equal(report.routeCandidateApplied, true);
  assert.equal(report.previousFailure.offerMode, 'unmodified');
  assert.equal(p.peers.length, 2);
  assert.equal(p.messages.length, 2);
});

test('a skipped route after no video packets does not claim a sent offer or start another attempt', async t => {
  const p = player(t);
  await p.answer('answer', { canRouteCandidate: true });
  const first = p.peers[0];
  first.iceConnectionState = 'connected';
  first.stats = [{ type: 'transport', bytesReceived: 90000 }, { type: 'inbound-rtp', kind: 'audio', packetsReceived: 100 }];
  await p.tick(8000);
  await p.tick(12000);
  p.peers[1].complete();
  assert.equal(p.messages[1].routeCandidate, true);
  p.context.handleCameraAnswer({ requestId: p.messages[1].requestId, canRouteCandidate: false,
    routeCandidateApplied: false, routeCandidateSkipped: true });
  const report = JSON.parse(p.context.cameraDiagnosticText(p.video));
  assert.equal(report.attempt, 2);
  assert.equal(report.failure, 'camera_no_frames');
  assert.equal(report.offerMode, null);
  assert.equal(report.timingsMs.offer, undefined);
  assert.equal(report.routeCandidateSkipped, true);
  assert.equal(report.previousFailure.offerMode, 'unmodified');
  await p.tick(60_000);
  assert.equal(p.messages.length, 2);
});

test('a response rejected by setRemoteDescription can only try the H.264 alternate', async t => {
  const p = player(t);
  p.peers[0].rejectRemote = true;
  await p.answer('rejected description', { canRouteCandidate: true });
  await flush();
  p.peers[1].complete();
  assert.equal(p.messages[1].routeCandidate, false);
  assert.equal(p.messages[1].sdp, p.context.crealityCameraOffer(offer));
  p.context.resetCameraConnection(p.video);
});

test('received video frames alone rule out candidate rewriting even if packet and byte counters are missing', async t => {
  const p = player(t);
  await p.answer('answer', { canRouteCandidate: true });
  const peer = p.peers[0];
  peer.stats = [{ type: 'inbound-rtp', kind: 'video', framesReceived: 1 }];
  await p.tick(500);
  peer.iceConnectionState = 'failed';
  peer.oniceconnectionstatechange();
  await flush();
  p.peers[1].complete();
  assert.equal(p.messages[1].routeCandidate, false);
  assert.equal(p.messages[1].sdp, p.context.crealityCameraOffer(offer));
  p.context.resetCameraConnection(p.video);
});

test('failed report preserves the pre-close RTC sample and exports only allowlisted diagnostics', async t => {
  const p = player(t);
  const answerSdp = [
    'v=0', 'c=IN IP4 203.0.113.41', 'a=ice-pwd:answer-secret', 'a=ssrc:722222 cname:private-track',
    'm=video 53912 UDP/TLS/RTP/SAVPF 104 0 105 100 999', 'a=rtpmap:104 H264/90000',
    'a=fmtp:104 profile-level-id=42e01f;packetization-mode=1;sprop-parameter-sets=secret-video',
    'a=rtpmap:105 evil-codec/90000', 'm=audio 9 UDP/TLS/RTP/SAVPF 100', 'a=rtpmap:100 Opus/48000/2', ''
  ].join('\r\n');
  await p.answer(answerSdp);
  const peer = p.peers[0];
  peer.signalingState = 'stable';
  peer.connectionState = 'connected';
  peer.iceConnectionState = 'connected';
  peer.oniceconnectionstatechange();
  peer.stats = new Map([
    ['inbound', { type: 'inbound-rtp', kind: 'video', transportId: 'private-transport-id', codecId: 'private-codec-id',
      bytesReceived: 2048, packetsReceived: 12, framesReceived: 4, framesDecoded: 2, keyFramesDecoded: 1, ssrc: 722222 }],
    ['private-transport-id', { type: 'transport', dtlsState: 'connected', selectedCandidatePairId: 'private-pair-id' }],
    ['private-pair-id', { type: 'candidate-pair', localCandidateId: 'private-local-id', remoteCandidateId: 'private-remote-id' }],
    ['private-local-id', { type: 'local-candidate', candidateType: 'host', protocol: 'udp', address: '203.0.113.15', port: 53912 }],
    ['private-remote-id', { type: 'remote-candidate', candidateType: 'srflx', protocol: 'udp', ip: '203.0.113.18', port: 53913 }],
    ['private-codec-id', { type: 'codec', mimeType: 'video/H264', payloadType: 104,
      sdpFmtpLine: 'profile-level-id=42001f;packetization-mode=0;private-fmtp=203.0.113.17' }],
  ]);
  p.video.readyState = 1;
  p.video.videoHeight = 0;
  await p.tick(500);
  await p.tick(250);
  peer.iceConnectionState = 'failed';
  peer.oniceconnectionstatechange();
  assert.equal(peer.closed, true);
  assert.equal(peer.signalingState, 'closed');
  const text = p.context.cameraDiagnosticText(p.video);
  const report = JSON.parse(text);
  assert.equal(report.attempt, 1);
  assert.equal(report.buildId, '0123456789');
  assert.equal(report.mode, 'bridge');
  assert.equal(report.offerMode, 'unmodified');
  assert.equal(report.failure, 'camera_ice_failed');
  assert.equal(report.signalingState, 'stable');
  assert.equal(report.connectionState, 'connected');
  assert.equal(report.iceConnectionState, 'failed');
  assert.equal(report.iceGatheringState, 'complete');
  assert.equal(report.dtlsState, 'connected');
  assert.equal(report.statsAgeMs, 250);
  assert.equal(report.timingsMs.bytes, 500);
  assert.deepEqual(report.video, { readyState: 1, width: 0, height: 0 });
  assert.deepEqual(report.selectedCandidatePair, {
    local: { candidateType: 'host', protocol: 'udp' }, remote: { candidateType: 'srflx', protocol: 'udp' },
  });
  assert.deepEqual(report.inboundVideo, { packetsReceived: 12, bytesReceived: 2048, framesReceived: 4, framesDecoded: 2, keyFramesDecoded: 1 });
  assert.deepEqual(report.inboundCodec, { mimeType: 'video/H264', payloadType: 104, sdpFmtpLine: 'profile-level-id=42001f;packetization-mode=0' });
  assert.deepEqual(report.offerVideoCodecs.map(codec => codec.payloadType), [96, 45, 104, 105, 106]);
  assert.deepEqual(report.offerVideoCodecs[2], { mimeType: 'video/H264', payloadType: 104, sdpFmtpLine: 'packetization-mode=1' });
  assert.deepEqual(report.answerVideoCodecs, [
    { mimeType: 'video/H264', payloadType: 104, sdpFmtpLine: 'profile-level-id=42e01f;packetization-mode=1' },
    ...[0, 105, 100].map(payloadType => ({ mimeType: null, payloadType, sdpFmtpLine: null })),
  ]);
  assert.doesNotMatch(text, /203\.0\.113|5391[23]|722222|private-|answer-secret|secret-video|evil-codec|ice-ufrag|Opus|a=|m=video/);
  await p.tick(12000);
  assert.equal(p.peers.length, 2);
  assert.equal(peer.polls, 1);
});

test('late polls of a previous generation cannot replace an archived report or count transport bytes as video', async t => {
  const p = player(t);
  await p.answer();
  const first = p.peers[0];
  let resolveStats;
  first.readStats = () => new Promise(resolve => { resolveStats = resolve; });
  await p.tick(500);
  await p.tick(500);
  assert.equal(first.polls, 1, 'getStats calls cannot overlap');
  first.iceConnectionState = 'failed';
  first.oniceconnectionstatechange();
  const archived = p.context.cameraDiagnosticText(p.video);
  assert.equal(JSON.parse(archived).statsAgeMs, null);
  await p.answer();
  resolveStats([{ type: 'inbound-rtp', kind: 'video', bytesReceived: 9999 }]);
  await flush();
  assert.equal(p.context.cameraDiagnosticText(p.video), archived, 'late stats must leave the last failure unchanged');

  const second = p.peers[1];
  second.iceConnectionState = 'connected';
  second.stats = [{ type: 'transport', bytesReceived: 9999, dtlsState: 'connected' },
    { type: 'inbound-rtp', kind: 'audio', bytesReceived: 9999 },
    { type: 'inbound-rtp', kind: 'video', bytesReceived: 0, packetsReceived: 0 }];
  await p.tick(8000);
  await p.tick(12000);
  const failed = JSON.parse(p.context.cameraDiagnosticText(p.video));
  assert.equal(failed.attempt, 2);
  assert.equal(failed.offerMode, 'h264-only');
  assert.equal(failed.failure, 'camera_no_frames');
  assert.equal(failed.inboundVideo.packetsReceived, 0);
  assert.equal(failed.inboundVideo.framesReceived, null);
  assert.equal(failed.timingsMs.bytes, undefined);
  assert.deepEqual(failed.previousFailure, JSON.parse(archived));
  await p.tick(70000);
  assert.equal(p.messages.length, 2);

  const output = { value: archived, hidden: false };
  p.context.resetCameraDiagnostics(p.video, output);
  p.context.connectCamera(p.video, p.status, {});
  const restarted = JSON.parse(p.context.cameraDiagnosticText(p.video));
  assert.equal(restarted.attempt, 1);
  assert.equal(restarted.failure, null);
  assert.equal(restarted.previousFailure, undefined);
  assert.deepEqual(output, { value: '', hidden: true });
  p.context.resetCameraConnection(p.video);
});

test('clipboard refusal exposes the same read-only diagnostic text selected in the overlay field', async t => {
  const p = player(t);
  let clipboardText;
  const output = { isConnected: true, hidden: true, readOnly: true, focus() { this.focused = true; }, select() { this.selected = true; } };
  await flush();
  p.context.navigator = { clipboard: { async writeText(text) { clipboardText = text; throw new Error('no permission'); } } };
  await p.context.copyCameraDiagnostics(p.video, output);
  assert.equal(output.value, p.context.cameraDiagnosticText(p.video));
  assert.equal(output.value, clipboardText);
  assert.equal(output.hidden, false);
  assert.equal(output.readOnly, true);
  assert.equal(output.focused, true);
  assert.equal(output.selected, true);
  p.context.resetCameraConnection(p.video);
});

test('a late clipboard refusal does not display a previous series after manual restart', async t => {
  const p = player(t);
  let failCopy;
  const output = { isConnected: true, hidden: true, value: '' };
  p.context.navigator = { clipboard: { writeText() { return new Promise((_, reject) => { failCopy = reject; }); } } };
  const copying = p.context.copyCameraDiagnostics(p.video, output);
  p.context.resetCameraDiagnostics(p.video, output);
  failCopy(new Error('clipboard not available'));
  await copying;
  assert.equal(output.hidden, true);
  assert.equal(output.value, '');
  p.context.resetCameraConnection(p.video);
});

test('disposing during getStats ignores the result and stops later polls', async t => {
  const p = player(t);
  await p.answer();
  const peer = p.peers[0];
  let resolveStats;
  peer.readStats = () => new Promise(resolve => { resolveStats = resolve; });
  await p.tick(500);
  p.context.resetCameraConnection(p.video);
  resolveStats([{ type: 'inbound-rtp', kind: 'video', bytesReceived: 321 }]);
  await p.tick(70000);
  assert.equal(p.context.cameraDiagnosticText(p.video), '');
  assert.equal(peer.polls, 1);
  assert.equal(p.messages.length, 1);
});

for (const [label, response] of [['HTTP 415', new Response(null, { status: 415 })],
                                 ['malformed body', new Response('invalid')], ['empty body', new Response('')]]) {
  test('direct signaling retries the H.264 alternate after ' + label, async t => {
    const offers = [];
    const p = player(t, async (url, request) => {
      offers.push(JSON.parse(atob(request.body)).sdp);
      return offers.length === 1 ? response : new Response(JSON.stringify({ type: 'answer', sdp: 'accepted' }));
    });
    await flush();
    p.peers[0].complete();
    await flush();
    assert.equal(p.peers.length, 2);
    const report = JSON.parse(p.context.cameraDiagnosticText(p.video));
    assert.equal(report.mode, 'direct');
    assert.equal(report.attempt, 1);
    assert.equal(report.failure, 'camera_direct_failed');
    assert.equal(report.answerVideoCodecs, null);
    p.peers[1].complete();
    await flush();
    assert.equal(offers[0], offer);
    assert.equal(offers[1], p.context.crealityCameraOffer(offer));
    assert.equal(p.peers[1].answer.sdp, 'accepted');
    p.context.resetCameraConnection(p.video);
  });
}

test('short visibility loss keeps RTC, sustained hiding releases it and a remount waits for manual Resume', async t => {
  const p = player(t, undefined, true);
  const selection = { tag: 1, address: 'printer.example', transport: 'webrtc' };
  p.context.app.cameraSelection = selection;
  p.context.app.cameraOn = true;
  let frame = p.context.cameraPlayer(true, selection);
  await p.answer();
  const video = frame.find(node => node.tag === 'video');
  video.readyState = 2;
  video.videoWidth = 640;
  video.videoHeight = 480;
  video.onloadeddata();
  const first = p.peers[0];

  p.visibility(true);
  await p.tick(59_999);
  p.visibility(false);
  await p.tick(10);
  assert.equal(first.closeCalls, undefined);
  assert.equal(frame.dataset.cameraState, 'playing');
  const temporarilyUnknown = { camera: null };
  p.context.updateCameraView(temporarilyUnknown);
  assert.equal(temporarilyUnknown.camera, 'webrtc');
  assert.equal(first.closeCalls, undefined);

  p.visibility(true);
  await p.tick(60_000);
  assert.equal(first.closeCalls, 1);
  assert.equal(p.peers.length, 1);
  assert.equal(frame.dataset.cameraState, 'suspended');
  assert.equal(frame.find(node => node.classList.contains('camera-status')).textContent, 'camera_suspended');
  const archived = p.context.cameraDiagnosticText(video);
  assert.equal(JSON.parse(archived).video.width, 640);
  p.winEvents.emit('pagehide');
  p.visibility(false);
  p.unmount(frame);
  frame = p.context.cameraPlayer(true, selection);
  assert.equal(p.context.cameraDiagnosticText(frame.find(node => node.tag === 'video')), archived);
  assert.equal(frame.dataset.cameraState, 'suspended');
  assert.equal(first.closeCalls, 1);
  assert.equal(p.peers.length, 1, 'a same-printer remount must not reconnect suspended media');

  const resume = frame.find(node => node.tag === 'button' && node['aria-label'] === 'btn_resume');
  assert.equal(resume.disabled, false);
  resume.click();
  resume.click();
  assert.equal(frame.dataset.cameraState, 'connecting');
  assert.equal(p.peers.length, 2);
  assert.equal(selection.suspended, false);
  p.unmount(frame);
});

test('expired hidden time is enforced on return even if the WebView never ran the timer', async t => {
  const p = player(t, undefined, true);
  const frame = p.context.cameraPlayer(true);
  p.visibility(true);
  p.visibility(false, 60_001);
  assert.equal(frame.dataset.cameraState, 'suspended');
  assert.equal(p.peers[0].closeCalls, 1);
  await p.tick(60_000);
  assert.equal(p.peers.length, 1);
  assert.equal(p.peers[0].closeCalls, 1);
  p.unmount(frame);
});

test('a player remounted in an already hidden document opens no new RTC or MJPEG stream', async t => {
  const p = player(t, undefined, true);
  const selection = {};
  const first = p.context.cameraPlayer(true, selection);
  p.visibility(true);
  p.unmount(first);
  const second = p.context.cameraPlayer(true, selection);
  const image = p.context.cameraPlayer(false);
  assert.equal(p.peers.length, 1);
  assert.equal(p.peers[0].closeCalls, 1);
  assert.equal(second.dataset.cameraState, 'suspended');
  assert.equal(image.dataset.cameraState, 'suspended');
  assert.equal(image.find(node => node.tag === 'img').src, undefined);
  p.visibility(false);
  await p.tick(60_000);
  assert.equal(p.peers.length, 1);
  assert.equal(image.find(node => node.tag === 'img').src, undefined);
  p.unmount(second);
  p.unmount(image);
});

test('pagehide closes RTC immediately, prevents late direct HTTP and repeated mounts release all listeners and timers', async t => {
  const requests = [];
  const p = player(t, async (...args) => { requests.push(args); return new Response(); }, true);
  const baseline = p.timers.size;
  for (let i = 0; i < 4; i++) {
    const frame = p.context.cameraPlayer(true);
    await flush();
    const peer = p.peers.at(-1);
    const late = peer.onicecandidate;
    assert.equal(p.docEvents.count('visibilitychange'), 1);
    assert.equal(p.winEvents.count('pagehide'), 1);
    assert.equal(p.docEvents.count('keydown'), 1);
    p.visibility(true);
    p.winEvents.emit('pagehide');
    p.winEvents.emit('pagehide');
    late({ candidate: null });
    await flush();
    assert.equal(frame.dataset.cameraState, 'suspended');
    assert.equal(peer.closeCalls, 1);
    assert.equal(requests.length, 0);
    p.unmount(frame);
    p.unmount(frame);
    assert.equal(p.timers.size, baseline);
    assert.equal(p.observers.size, 0);
    assert.equal(p.docEvents.count('visibilitychange'), 0);
    assert.equal(p.winEvents.count('pagehide'), 0);
    assert.equal(p.docEvents.count('keydown'), 0);
    p.visibility(false);
  }
});

test('MJPEG pagehide removes the stream source and only manual Resume assigns a new one', async t => {
  const p = player(t, undefined, true);
  const baseline = p.timers.size;
  const frame = p.context.cameraPlayer(false);
  const image = frame.find(node => node.tag === 'img');
  assert.match(image.src, /:8080\/\?action=stream$/);
  image.naturalWidth = 320;
  image.onload();
  assert.equal(frame.dataset.cameraState, 'playing');
  p.winEvents.emit('pagehide');
  assert.equal(image.src, undefined);
  assert.equal(frame.dataset.cameraState, 'suspended');
  assert.equal(image.onload, null);
  p.visibility(false);
  assert.equal(frame.find(node => node.tag === 'img'), image);
  const resume = frame.find(node => node.tag === 'button' && node['aria-label'] === 'btn_resume');
  resume.click();
  const next = frame.find(node => node.tag === 'img');
  assert.notEqual(next, image);
  assert.match(next.src, /:8080\/\?action=stream$/);
  p.unmount(frame);
  assert.equal(next.src, undefined);
  assert.equal(p.timers.size, baseline);
});

test('printer status refresh preserves the active transport while unknown but explicit video=0 clears it', async t => {
  const p = player(t, undefined, true);
  const selection = { tag: 1, address: 'printer.example', transport: 'webrtc', suspended: true,
    failure: { attempt: 1 } };
  p.context.app.cameraOn = true;
  p.context.app.cameraSelection = selection;
  const frame = p.context.cameraPlayer(true, selection);
  const video = frame.find(node => node.tag === 'video');
  assert.equal(JSON.parse(p.context.cameraDiagnosticText(video)).attempt, 1);
  const partial = { camera: 'mjpeg' };
  p.context.app.status = { video: 1 };
  p.context.updateCameraView(partial);
  assert.equal(partial.camera, 'webrtc');
  p.context.app.tag = 2;
  p.context.updateCameraView({ camera: null });
  assert.equal(p.context.cameraDiagnosticText(video), '');
  assert.equal(frame.dataset.cameraState, 'suspended');
  assert.equal(p.peers.length, 0);
  p.context.app.status = { video: 0 };
  const explicitOff = { camera: null };
  p.context.updateCameraView(explicitOff);
  assert.equal(explicitOff.camera, null);
  assert.equal(p.context.app.cameraOn, false);
  assert.equal(p.context.app.cameraSelection, null);
  p.unmount(frame);
});

test('printer player requires consent for the selected address and releases the own peer before loading', async t => {
  const fixture = { webrtcPort: 8261 };
  const p = player(t, undefined, true, fixture);
  const app = p.context.app;
  const view = { camera: 'webrtc' };
  const initial = p.context.cameraScreen(view);
  initial.find(node => node.text === 'camera_native_player').click();
  assert.equal(p.prompts.length, 1);
  assert.equal(p.prompts[0].lines[0], 'camera_native_confirm_text');
  assert.equal(app.cameraOn, undefined);
  assert.equal(initial.find(node => node.tag === 'iframe'), undefined);
  assert.equal(p.peers.length, 0);
  app.host = 'another.example';
  p.prompts[0].onConfirm();
  assert.equal(app.cameraOn, undefined, 'old consent cannot open a different printer');
  app.host = 'printer.example';

  initial.find(node => node.classList.contains('primary')).click();
  const own = p.context.cameraScreen(view);
  p.context.cameraTools(view).find(node => node.text === 'camera_native_player').click();
  assert.equal(app.cameraSelection.player, 'own');
  p.prompts.at(-1).onConfirm();
  assert.equal(app.cameraSelection.player, 'native');
  p.context.updateCameraView(view);
  const frame = p.context.cameraScreen(view);
  assert.equal(frame.find(node => node.tag === 'iframe'), undefined);
  p.unmount(own);
  assert.equal(p.peers[0].closeCalls, 1);

  await p.tick(0);
  const iframe = frame.find(node => node.tag === 'iframe');
  assert.equal(iframe.src, 'http://printer.example:8261/');
  assert.equal(iframe.sandbox, 'allow-scripts allow-same-origin');
  assert.equal(iframe.allow, 'autoplay; fullscreen');
  assert.equal(iframe.referrerpolicy, 'no-referrer');
  assert.equal(frame.dataset.cameraState, 'page');
  iframe.onload();
  assert.equal(iframe.title, 'camera_native_loaded');
  assert.equal(frame.dataset.cameraState, 'page', 'iframe navigation is not a decoded frame');
  assert.equal(p.messages.length, 0, 'printer page never sends an offer through our own player');
  p.unmount(frame);
});

test('MJPEG-only cameras do not offer the printer WebRTC page', t => {
  const p = player(t, undefined, true);
  const view = { camera: 'mjpeg' };
  assert.equal(p.context.cameraScreen(view).find(node => node.text === 'camera_native_player'), undefined);
  p.context.app.cameraOn = true;
  assert.equal(p.context.cameraTools(view).some(node => node.text === 'camera_native_player'), false);
  assert.equal(p.context.cameraTools({ camera: 'webrtc' }).some(node => node.text === 'camera_native_player'), true);
});

test('native viewport changes preserve the iframe, suspension requires manual Resume, and disposal clears watchers', async t => {
  const p = player(t, undefined, true);
  const baseline = p.timers.size;
  const app = p.context.app;
  app.cameraOn = true;
  const selection = app.cameraSelection = { address: app.host, tag: app.tag, port: 8000, player: 'native', transport: 'webrtc' };
  const frame = p.context.nativeCameraPlayer(selection);
  const viewport = frame.find(node => node.classList.contains('camera-native-viewport'));
  const stage = frame.find(node => node.classList.contains('camera-native-stage'));
  const picker = frame.find(node => node.tag === 'select');
  await p.tick(0);
  const original = frame.find(node => node.tag === 'iframe');
  assert.equal(viewport.style.getPropertyValue('--camera-native-width'), '1280px');
  assert.equal(viewport.style.getPropertyValue('--camera-native-height'), '720px');
  assert.equal(viewport.style.getPropertyValue('--camera-native-scale'), '0.5');
  picker.value = '1920';
  picker.onchange();
  assert.equal(selection.nativeWidth, 1920);
  assert.equal(viewport.style.getPropertyValue('--camera-native-height'), '1080px');
  const observer = [...p.resizeObservers][0];
  assert.equal(observer.target, stage);
  observer.callback([{ contentRect: { width: 768, height: 300 } }]);
  assert.equal(Number(viewport.style.getPropertyValue('--camera-native-scale')), 300 / 1080);
  assert.equal(frame.find(node => node.tag === 'iframe'), original);

  p.visibility(true);
  await p.tick(59_999);
  assert.equal(frame.find(node => node.tag === 'iframe'), original);
  await p.tick(1);
  assert.equal(frame.find(node => node.tag === 'iframe'), undefined);
  assert.equal(frame.dataset.cameraState, 'suspended');
  p.visibility(false);
  await p.tick(100);
  assert.equal(frame.find(node => node.tag === 'iframe'), undefined);
  frame.find(node => node['aria-label'] === 'btn_resume').click();
  await p.tick(0);
  const resumed = frame.find(node => node.tag === 'iframe');
  assert.notEqual(resumed, original);
  frame.find(node => node['aria-label'] === 'btn_retry').click();
  await p.tick(0);
  assert.notEqual(frame.find(node => node.tag === 'iframe'), resumed);

  p.winEvents.emit('pagehide');
  assert.equal(frame.find(node => node.tag === 'iframe'), undefined);
  assert.equal(frame.dataset.cameraState, 'suspended');
  frame.find(node => node['aria-label'] === 'btn_resume').click();
  await p.tick(0);
  frame.find(node => node['aria-label'] === 'btn_stop').click();
  assert.equal(frame.dataset.cameraState, 'stopped');
  assert.equal(frame.find(node => node.tag === 'iframe'), undefined);
  frame.find(node => node['aria-label'] === 'camera_native_start').click();
  await p.tick(0);
  frame.find(node => node.text === 'camera_own_player').click();
  assert.equal(frame.find(node => node.tag === 'iframe'), undefined);
  assert.equal(app.cameraSelection.player, 'own');
  assert.equal(app.cameraSelection.nativeWidth, 1920);
  p.unmount(frame);
  assert.equal(p.timers.size, baseline);
  assert.equal(p.resizeObservers.size, 0);
  assert.equal(p.docEvents.count('visibilitychange'), 0);
  assert.equal(p.winEvents.count('pagehide'), 0);
});

test('an encrypted camera is explained, never contacted, and leads to the own-address setting', t => {
  const p = player(t, undefined, true);
  const app = p.context.app;
  app.cameraOn = true;
  app.cameraSelection = { tag: 1, address: 'printer.example', transport: 'webrtc', player: 'own' };
  const view = { camera: 'encrypted' };
  p.context.updateCameraView(view);
  assert.equal(app.cameraOn, false);
  assert.equal(app.cameraSelection, null);
  const screen = p.context.cameraScreen(view);
  for (const key of ['camera_encrypted_title', 'camera_encrypted_text', 'camera_encrypted_custom']) {
    assert.ok(screen.find(node => node.text === key), key);
  }
  assert.equal(screen.find(node => node.tag === 'video' || node.tag === 'img' || node.tag === 'iframe'), undefined);
  assert.equal(screen.find(node => node.text === 'camera_native_player'), undefined);
  assert.equal(p.context.cameraTools(view).length, 0);
  screen.find(node => node.text === 'camera_encrypted_set_url').click();
  assert.deepEqual(p.prompts, ['advanced']);
  assert.equal(p.peers.length, 0);
  assert.equal(p.messages.length, 0);
});

test('the Device tab copy explains an encrypted camera without a settings button it cannot use', t => {
  const p = player(t, undefined, true, { device: { address: 'printer.example', key: '' } });
  const screen = p.context.cameraScreen({ camera: 'encrypted' });
  assert.ok(screen.find(node => node.text === 'camera_encrypted_text'));
  assert.equal(screen.find(node => node.text === 'camera_encrypted_set_url'), undefined);
});

test('an own camera address replaces the printer camera, also on encrypted firmware', t => {
  const url = 'http://192.168.1.10:1984/api/stream.mjpeg?src=k2';
  const p = player(t, undefined, true, { options: { cameraMode: 'custom', cameraUrl: url } });
  const view = { camera: 'encrypted' };
  p.context.updateCameraView(view);
  assert.equal(view.camera, 'custom');
  const start = p.context.cameraScreen(view);
  assert.equal(start.find(node => node.text === 'camera_native_player'), undefined);
  start.find(node => node.classList.contains('primary')).click();
  assert.equal(p.context.app.cameraSelection.transport, 'custom');
  p.context.updateCameraView(view);
  const frame = p.context.cameraScreen(view);
  const image = frame.find(node => node.tag === 'img');
  assert.equal(image.src, url);
  assert.equal(frame.find(node => node.tag === 'video'), undefined);
  assert.equal(p.peers.length, 0);
  p.unmount(frame);
});
