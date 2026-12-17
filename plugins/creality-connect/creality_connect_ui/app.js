/*
 * The device screen of Creality Connect.
 *
 * It runs in two places and behaves the same in both:
 *   "bridge" - the plugin's own tab in OrcaSlicer. The plugin keeps the
 *              printer's channel open and passes its messages to this page.
 *   "direct" - the same page saved as a file and opened by OrcaSlicer's Device
 *              tab. There is no plugin behind it, so the page opens the channel
 *              itself.
 * What the messages mean is in protocol.js. A command with a lasting effect -
 * a start, pause, stop, heating, feeding filament, deleting a file - goes
 * through confirm() first; switches, sliders and the move buttons act at once,
 * as they do in Creality Print, Mainsail and Fluidd.
 *
 * The page script is this file followed by panels.js, the three look_*.js
 * files and start.js, put together inside one function by the plugin.
 */


  var P = CCProtocol;
  var BOOT = JSON.parse(document.getElementById('cc-boot').textContent);
  var FAULT_LABELS = P.faultLabels(BOOT.strings);
  var THEMES = ['creality', 'mainsail', 'fluidd'];
  var SLOT_POLL_MS = 15000;
  var ALIVE_MS = 20000;
  var HIDDEN_CLOSE_MS = 60000;
  var RETRY_MS = [2000, 4000, 8000, 15000];
  var DEFAULT_PORTS = { wsPort: 9999, webrtcPort: 8000, mjpegPort: 8080, moonrakerPort: 7125 };
  var CAMERA_MODES = ['auto', 'webrtc', 'mjpeg', 'custom'];
  var CAMERA_URL_MAX = 2048;
  var nextProbeId = 0;
  var probeListener = null;

  var app = {
    mode: BOOT.mode === 'direct' ? 'direct' : 'bridge',
    theme: THEMES.indexOf(BOOT.theme) === -1 ? 'creality' : BOOT.theme,
    host: '',
    httpPort: 80,
    printerName: '',
    link: 'idle',
    reason: '',
    status: {},
    files: null,
    resourceRevisions: {},
    currentJobFiles: null,
    filamentPlan: null,
    printers: BOOT.mode === 'direct' ? [] : null,
    devicePage: '',
    deviceLinkAttempted: false,
    deviceStatus: '',
    connections: BOOT.connections || {},
    previous: null,
    cameraOn: false,
    cameraSelection: null,
    uploading: null,
    connectError: '',
    tag: 0,
    // What the looks remember while the page is open.
    page: 'dashboard',
    crTab: 'xyz',
    step: 10,
    slot: '',
    slotRefresh: 0,
    folded: {},
    chart: [],
    history: null,
    historyComplete: false,
    historyQuery: '',
    historyResult: 'all',
    historyOrder: 'newest',
    timelapses: null,
    asked: {},
    consoleLog: [],
    consoleCount: 0,
    consoleHistory: [],
    consoleRecall: 0
  };
  var pendingUpload = null;
  var uploadAbort = null;
  var printerConnection = 0;
  var printerCatalog = null;
  var historyReadTimer = 0;
  var historyDelete = null;
  var historyDialog = false;
  var filamentJobKey = '';
  var filamentRequest = 0;
  var filamentAsked = false;
  var filamentFileWait = 0;
  var pendingControls = {};
  var CONTROL_CONFIRM_MS = 3000;
  var pendingFeed = null;
  var pendingRfid = null;
  var nextCfsRequest = 0;
  var FEED_CONFIRM_MS = 10000;
  var RFID_REPLY_MS = 20000;
  var exclusionDialog = null;
  var exclusionRequest = null;
  var EXCLUSION_TIMEOUT_MS = 6500;
  var uploadRun = 0;
  var UPLOAD_LIMIT_MS = 20 * 60 * 1000;
  // A slicer writes its settings as comments at the end of the file; older ones at the start.
  var GCODE_SETTINGS_BYTES = 1024 * 1024;
  var painted = {};
  var paintQueued = false;
  var toastTimer = 0;

  // ---- small tools -----------------------------------------------------

  function t(key, values) {
    var template = Object.prototype.hasOwnProperty.call(BOOT.strings, key) ? BOOT.strings[key] : key;
    return template.replace(/\{(\w+)\}/g, function (whole, name) {
      return values && values[name] !== undefined && values[name] !== null ? String(values[name]) : whole;
    });
  }

  // Builds an element. Text always goes in as text, never as markup: file and
  // filament names come from the printer.
  function h(tag, attrs, kids) {
    var el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      var value = attrs[key];
      if (value === null || value === undefined || value === false) return;
      if (key === 'class') el.className = value;
      else if (key === 'text') el.textContent = value;
      else if (key === 'vars') Object.keys(value).forEach(function (name) { el.style.setProperty(name, value[name]); });
      else if (key.slice(0, 2) === 'on') el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? '' : value);
    });
    [].concat(kids === undefined || kids === null ? [] : kids).forEach(function (kid) {
      if (kid === null || kid === undefined || kid === false) return;
      el.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid);
    });
    return el;
  }

  var ICONS = {
    job: '<path d="M5 3h10l4 4v14H5z" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M8 12h8M8 16h5" stroke="currentColor" stroke-width="1.8"/>',
    heat: '<path d="M12 3v10.2a4 4 0 1 1-3 0V6a3 3 0 0 1 3-3z" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="10.5" cy="17" r="1.6" fill="currentColor"/>',
    climateHeat: '<path d="M9 13.6V5a3 3 0 0 1 6 0v8.6a5 5 0 1 1-6 0Z" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linejoin="round"/><path d="M12 8v9" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/><circle cx="12" cy="18" r="2" fill="currentColor"/>',
    droplet: '<path d="M12 2.5C9.6 6 5 10.4 5 15a7 7 0 0 0 14 0c0-4.6-4.6-9-7-12.5Z" fill="currentColor"/><path d="M8.2 15.4a4 4 0 0 0 3.5 3.5" fill="none" stroke="var(--head)" stroke-width="1.7" stroke-linecap="round"/>',
    spool: '<circle cx="12" cy="12" r="8.2" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="12" cy="12" r="2.6" fill="none" stroke="currentColor" stroke-width="1.8"/>',
    pencil: '<path d="m5 15-.8 4.8 4.8-.8L19 9l-4-4-10 10Zm8-8 4 4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    files: '<path d="M3 6h7l2 2h9v11H3z" fill="none" stroke="currentColor" stroke-width="1.8"/>',
    camera: '<rect x="3" y="7" width="13" height="10" rx="2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M16 11l5-3v8l-5-3z" fill="none" stroke="currentColor" stroke-width="1.8"/>'
  };

  function icon(name) {
    var holder = h('span', { class: 'ico', 'aria-hidden': 'true' });
    holder.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20">' + ICONS[name] + '</svg>';
    return holder;
  }

  function duration(seconds) {
    var minutes = Math.max(1, Math.round(seconds / 60));
    var hours = Math.floor(minutes / 60);
    return hours ? t('time_hm', { h: hours, m: minutes % 60 }) : t('time_m', { m: minutes });
  }

  function fileSize(bytes) {
    if (bytes >= 1048576) return t('size_mb', { value: (bytes / 1048576).toFixed(1) });
    return t('size_kb', { value: Math.max(1, Math.round(bytes / 1024)) });
  }

  // "192.168.1.20", "http://k1c.local/", "192.168.1.20:8080" or "[fe80::1]".
  // A port is where uploads go, as in OrcaSlicer's own setting; the channel's is fixed.
  function parseAddress(value) {
    var raw = String(value || '').trim().replace(/^https?:\/\//i, '').replace(/\/$/, '');
    var match = /^\[([0-9a-f:.]+)\](?::(\d{1,5}))?$/i.exec(raw) ||
      /^([a-z0-9](?:[a-z0-9._-]*[a-z0-9])?)(?::(\d{1,5}))?$/i.exec(raw);
    if (!match || match[1].length > 253) return null;
    var port = match[2] ? Number(match[2]) : 80;
    if (port < 1 || port > 65535) return null;
    return { host: match[1].toLowerCase(), httpPort: port };
  }

  function urlHost(host) { return host.indexOf(':') === -1 ? host : '[' + host + ']'; }

  function addressText() {
    return urlHost(app.host) + (app.httpPort === 80 ? '' : ':' + app.httpPort);
  }

  function printerLabel(view) {
    return app.printerName || (view && view.hostname) || app.host;
  }

  function remember(key, value) {
    try { window.localStorage.setItem(key, value); } catch (error) { /* storage is off */ }
  }

  function recall(key) {
    try { return window.localStorage.getItem(key) || ''; } catch (error) { return ''; }
  }

  function toast(message, tone) {
    var el = document.getElementById('toast');
    el.textContent = message;
    el.dataset.tone = tone || '';
    el.hidden = false;
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { el.hidden = true; }, 5000);
  }

  // ---- the printer's channel ---------------------------------------------

  var bridge = {
    post: function (message) {
      // The code proves the message comes from this page and not from a frame inside it.
      message.code = BOOT.code;
      window.orca.postMessage(message);
    },
    connect: function () {
      // A new tag: whatever the previous connection still sends is no longer for this screen.
      app.tag += 1;
      bridge.post({ type: 'connect', address: addressText(), name: app.printerName, tag: app.tag });
    },
    disconnect: function () { app.tag += 1; bridge.post({ type: 'disconnect', tag: app.tag }); },
    send: function (request, expectedJob, cfsRequestId) {
      var message = { type: 'request', payload: request };
      var params = request.params;
      if (request.method === 'set' || params.reqMaterials === 1) message.tag = app.tag;
      var resource = params.feedInOrOut || params.refreshBox ? 'slots' : params.opGcodeFile || params.colorMatch || params.multiColorPrint ? 'files' : null;
      if (resource) {
        message.resourceRevision = app.resourceRevisions[resource];
      }
      if (resource === 'slots') message.cfsRequestId = cfsRequestId;
      if (expectedJob) {
        message.tag = app.tag;
        message[request.params.excludeObjects ? 'expectedObjectJob' : 'expectedJob'] = expectedJob;
      }
      bridge.post(message);
      return true;
    }
  };

  var direct = (function () {
    var socket = null;
    var wanted = false;
    var attempt = 0;
    var retryTimer = 0;
    var hiddenTimer = 0;

    function open() {
      window.clearTimeout(retryTimer);
      if (!wanted || socket) return;
      var opened = false;
      var mine;
      setLink('connecting', '');
      try {
        mine = socket = new WebSocket('ws://' + urlHost(app.host) + ':' + printerOptions().wsPort + '/');
      } catch (error) {
        setLink('offline', 'connect_failed');
        return;
      }
      mine.onopen = function () {
        if (socket !== mine) return;
        opened = true;
        attempt = 0;
        setLink('online', '');
      };
      mine.onmessage = function (event) {
        if (socket !== mine || typeof event.data !== 'string' || event.data === P.HEARTBEAT_REPLY) return;
        var message;
        try { message = JSON.parse(event.data); } catch (error) { return; }
        if (P.isHeartbeat(message)) mine.send(P.HEARTBEAT_REPLY);
        else onPrinterMessage(message);
      };
      mine.onclose = function () {
        if (socket !== mine) return;
        socket = null;
        if (!wanted) return;
        setLink('offline', opened ? 'closed' : 'connect_failed');
        if (!document.hidden) {
          retryTimer = window.setTimeout(open, RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)]);
          attempt += 1;
        }
      };
    }

    function close() {
      window.clearTimeout(retryTimer);
      var old = socket;
      socket = null;
      if (old) old.close();
    }

    document.addEventListener('visibilitychange', function () {
      window.clearTimeout(hiddenTimer);
      if (app.mode !== 'direct' || !wanted) return;
      // A screen nobody looks at holds no connection.
      if (document.hidden) hiddenTimer = window.setTimeout(function () { close(); setLink('offline', 'closed'); }, HIDDEN_CLOSE_MS);
      else { attempt = 0; open(); }
    });

    return {
      connect: function () { wanted = true; attempt = 0; close(); open(); },
      disconnect: function () { wanted = false; close(); },
      send: function (request) {
        if (!socket || socket.readyState !== 1) return false;
        socket.send(JSON.stringify(request));
        return true;
      }
    };
  })();

  var channel = app.mode === 'direct' ? direct : bridge;

  function isCurrentPrinter(connection) { return app.link === 'online' && connection === printerConnection; }

  function clearPrinterCatalog() {
    if (printerCatalog) window.clearTimeout(printerCatalog.timer);
    printerCatalog = null;
  }

  function readPrinterCatalog(retry) {
    if (!isCurrentPrinter(printerConnection)) return;
    if (printerCatalog && (!retry || printerCatalog.state !== 'unavailable')) return;
    var read = printerCatalog = { connection: printerConnection, tag: app.tag, state: 'loading', profiles: [] };
    function unavailable() {
      if (printerCatalog !== read || !isCurrentPrinter(read.connection)) return;
      read.state = 'unavailable';
      updateFilamentChoices();
    }
    if (channel.send(P.requests.filamentCatalog()) === false) unavailable();
    else read.timer = window.setTimeout(unavailable, 6500);
  }

  function receivePrinterCatalog(raw, fromWire) {
    var read = printerCatalog;
    if (!read || read.state !== 'loading' || read.tag !== app.tag || !isCurrentPrinter(read.connection)) return;
    window.clearTimeout(read.timer);
    var profiles = P.filamentCatalog(raw, 'printer', fromWire);
    read.state = profiles && profiles.length ? 'ready' : 'unavailable';
    read.profiles = profiles || [];
    updateFilamentChoices();
  }

  function send(request, expectedJob, cfsRequestId) {
    if (app.link !== 'online' || channel.send(request, expectedJob, cfsRequestId) === false) {
      toast(t('not_connected'), 'bad');
      return false;
    }
    return true;
  }

  function feedPendingLabel() {
    return pendingFeed ? (pendingFeed.load ? 'feed_wait_load' : 'feed_wait_unload') : '';
  }

  function finishFeed(key) {
    if (!pendingFeed) return;
    window.clearTimeout(pendingFeed.timeout);
    pendingFeed = null;
    if (key) toast(t(key), 'bad');
    render();
  }

  function feedTargetIsCurrent(connection, boxId, slotId, identity) {
    return isCurrentPrinter(connection) && identity && P.feedSlotIdentity(app.status, boxId, slotId) === identity;
  }

  function sendFeed(connection, boxId, slotId, identity, load) {
    // Check again at dispatch for both the bridge and the saved Device page.
    var block = P.externalFeedBlock(app.status, boxId, slotId, load);
    if (block || pendingFeed || pendingRfid || !P.view(app.status).canFeed || !feedTargetIsCurrent(connection, boxId, slotId, identity)) {
      toast(t(block || 'state_changed'), 'bad');
      return;
    }
    var slot = P.materialSlot(app.status, boxId, slotId);
    var feed = pendingFeed = {
      id: ++nextCfsRequest, connection: connection, boxId: boxId, slotId: slotId, identity: identity,
      load: load, state: app.status.feedState, active: slot.active,
      timeout: window.setTimeout(function () {
        if (pendingFeed === feed) finishFeed(isCurrentPrinter(connection) ? 'feed_unconfirmed' : '');
      }, FEED_CONFIRM_MS)
    };
    try {
      if (send(P.requests.feed(boxId, slotId, load), null, feed.id)) {
        window.setTimeout(function () { if (isCurrentPrinter(connection)) send(P.requests.slots()); }, 1500);
      } else finishFeed();
    } catch (error) {
      finishFeed('not_connected');
    }
    render();
  }

  function updateFeed(message) {
    var feed = pendingFeed;
    if (!feed || !isCurrentPrinter(feed.connection)) return;
    // An unchanged idle frame may have been sent before the command reached the printer.
    if (message && Number.isInteger(message.feedState) && message.feedState !== feed.state &&
        (feed.state !== undefined || !P.feedStateAllowsMotion(message))) {
      finishFeed();
      return;
    }
    // Legacy firmware can report a changed feeding mark without any feedState.
    if ('feedState' in app.status || !P.hasSpoolList(message) || typeof feed.active !== 'boolean') return;
    var current = P.materialSlot(app.status, feed.boxId, feed.slotId);
    if (current && current.active !== feed.active && current.active === feed.load &&
        feedTargetIsCurrent(feed.connection, feed.boxId, feed.slotId, feed.identity)) finishFeed();
  }

  function rfidPendingKey() {
    return pendingRfid && !pendingRfid.unconfirmed && !pendingRfid.awaitingSlots ? pendingRfid.boxId + ':' + pendingRfid.slotId : '';
  }

  function rfidLockReason() {
    if (!pendingRfid) return '';
    if (pendingRfid.awaitingSlots) return 'rfid_wait_slots';
    return pendingRfid.unconfirmed ? 'rfid_unconfirmed' : 'rfid_preloading';
  }

  function rfidActionBlock(view, online) {
    if (!online) return 'not_connected';
    return rfidLockReason() || feedPendingLabel() || view.rfidBlock ||
      (app.mode === 'bridge' && !Number.isSafeInteger(app.resourceRevisions.slots) ? 'rfid_unavailable' : '');
  }

  function rfidTargetIsCurrent(connection, boxId, slotId, identity, revision) {
    return isCurrentPrinter(connection) && identity && P.rfidSlotIdentity(app.status, boxId, slotId) === identity &&
      (app.mode === 'direct' || (Number.isSafeInteger(revision) && revision === app.resourceRevisions.slots));
  }

  function finishRfid(key, tone) {
    if (!pendingRfid) return;
    window.clearTimeout(pendingRfid.timeout);
    pendingRfid = null;
    if (key) toast(t(key), tone);
    updateMaterialEditor();
    render();
  }

  function sendRfid(connection, boxId, slotId, identity, revision) {
    var block = rfidActionBlock(P.view(app.status), isCurrentPrinter(connection));
    if (block || !rfidTargetIsCurrent(connection, boxId, slotId, identity, revision)) {
      toast(t(block || 'state_changed'), 'bad');
      return;
    }
    var scan = pendingRfid = {
      id: ++nextCfsRequest, connection: connection, boxId: boxId, slotId: slotId, sent: app.mode === 'direct',
      timeout: window.setTimeout(function () {
        if (pendingRfid !== scan || !isCurrentPrinter(connection)) return;
        // LAN replies have no request ID. Keep the interlock even after the spinner stops.
        scan.unconfirmed = true;
        toast(t('rfid_unconfirmed'), 'bad');
        updateMaterialEditor();
        render();
      }, RFID_REPLY_MS)
    };
    try {
      if (!send(P.requests.refreshRfid(boxId, slotId), null, scan.id)) finishRfid();
    } catch (error) {
      finishRfid('not_connected', 'bad');
    }
    render();
  }

  function updateRfid(message) {
    var scan = pendingRfid;
    if (!scan || !scan.sent || !isCurrentPrinter(scan.connection)) return;
    var code = P.rfidReplyCode(message);
    if (code === -1) {
      if (scan.awaitingSlots) scan.unconfirmed = true;
      scan.awaitingSlots = false;
    } else if (code !== null) {
      if (scan.awaitingSlots) return;
      window.clearTimeout(scan.timeout);
      scan.awaitingSlots = true;
      toast(t('rfid_reply'));
      send(P.requests.slots());
    } else if (scan.awaitingSlots && P.hasRfidSpoolList(message) && !P.view(app.status).rfidPreloading) {
      finishRfid();
    }
  }

  // Display the input immediately while waiting for the printer's own status.
  // A delayed status from before the command must not flip the control back.
  function sendControl(request, field, value, tolerance) {
    if (!send(request)) return;
    clearControl(field);
    pendingControls[field] = {
      value: value, tolerance: tolerance || 0,
      timer: window.setTimeout(function () { clearControl(field); render(); }, CONTROL_CONFIRM_MS)
    };
    render();
  }

  function clearControl(field) {
    if (!pendingControls[field]) return;
    window.clearTimeout(pendingControls[field].timer);
    delete pendingControls[field];
  }

  function confirmControls(message) {
    Object.keys(pendingControls).forEach(function (field) {
      var expected = pendingControls[field];
      var value = message[field];
      if ((typeof value === 'number' || (typeof value === 'string' && value.trim())) &&
          Math.abs(Number(value) - expected.value) <= expected.tolerance) clearControl(field);
    });
  }

  function controlView() {
    var keys = Object.keys(pendingControls);
    var shown = keys.length ? Object.assign({}, app.status) : app.status;
    keys.forEach(function (field) { shown[field] = pendingControls[field].value; });
    var view = P.view(shown, app.currentJobFiles, app.filamentPlan);
    updateCameraView(view);
    return view;
  }

  function refreshFilamentMetadata() {
    var key = app.link === 'online' ? P.filamentJobKey(app.status) : '';
    if (key !== filamentJobKey) {
      window.clearTimeout(filamentFileWait);
      filamentFileWait = 0;
      filamentJobKey = key;
      filamentAsked = false;
      app.currentJobFiles = null;
      app.filamentPlan = null;
      // A later job can overwrite an older file with the same name.
      if (key && app.files !== null) channel.send(P.requests.files());
    }
    if (!key || app.mode !== 'bridge' || filamentAsked || !(Number(app.status.usedMaterialLength) > 0)
        || P.fileFilamentPlan(app.status, app.currentJobFiles)) return;
    function ask() {
      if (key !== filamentJobKey || app.link !== 'online' || filamentAsked
          || P.fileFilamentPlan(app.status, app.currentJobFiles)) return;
      filamentAsked = true;
      bridge.post({
        type: 'read_filament_metadata', tag: app.tag, requestId: ++filamentRequest,
        job: [app.status.printFileName, app.status.filePath, app.status.printId, app.status.printStartTime]
      });
    }
    // Give the current file list a turn before reading G-code from older firmware.
    if (app.currentJobFiles !== null) ask();
    else if (!filamentFileWait) filamentFileWait = window.setTimeout(ask, 1000);
  }

  function finishHistoryRead() {
    window.clearTimeout(historyReadTimer);
    historyReadTimer = 0;
  }

  function readHistory() {
    if (historyReadTimer || !send(P.requests.history())) return false;
    app.historyComplete = false;
    historyReadTimer = window.setTimeout(function () { finishHistoryRead(); render(); }, 5000);
    render();
    return true;
  }

  function finishHistoryDelete(key, tone) {
    if (!historyDelete) return;
    window.clearTimeout(historyDelete.delay);
    window.clearTimeout(historyDelete.timeout);
    historyDelete = null;
    if (key) toast(t(key), tone);
    render();
  }

  function historyDeleteSent() {
    if (!historyDelete || historyDelete.delay || historyDelete.read) return;
    historyDelete.delay = window.setTimeout(function () {
      historyDelete.read = readHistory();
      if (!historyDelete.read) finishHistoryDelete('history_delete_unconfirmed', 'bad');
    }, 800);
  }

  function setLink(state, reason) {
    var cameOnline = state === 'online' && app.link !== 'online';
    app.link = state;
    app.reason = reason || '';
    if (state !== 'online') {
      clearPrinterCatalog();
      Object.keys(pendingControls).forEach(clearControl);
      finishFeed();
      finishRfid();
      finishSlotRefresh();
      if (materialEditor) closeDialog();
      if (historyDialog) closeDialog();
      finishHistoryRead();
      finishHistoryDelete('history_delete_unconfirmed', 'bad');
      if (app.uploading) finishUpload('upload_unconfirmed', 'bad');
    }
    if (cameOnline) {
      printerConnection += 1;
      // The printer sends its whole status again; nothing of the last connection is kept.
      app.status = {};
      app.files = null;
      app.resourceRevisions = {};
      app.history = null;
      app.historyComplete = false;
      app.timelapses = null;
      app.asked = {};
      channel.send(P.requests.slots());
      channel.send(P.requests.files());
    }
    refreshFilamentMetadata();
    updateExclusion();
    render();
  }

  function onPrinterMessage(message, revisions) {
    if (app.mode === 'direct' && message && Object.prototype.hasOwnProperty.call(message, 'retMaterials')) {
      receivePrinterCatalog(message.retMaterials, true);
    }
    var list = P.files(message);
    var past = P.history(message);
    var videos = P.timelapses(message);
    if (list) {
      app.files = list;
      if (revisions) app.resourceRevisions.files = revisions.files;
      if (filamentJobKey) app.currentJobFiles = list;
      checkUpload();
    }
    if (message && Object.prototype.hasOwnProperty.call(message, 'historyList')) {
      if (past) app.history = past;
      app.historyComplete = P.completeHistory(message, past);
      finishHistoryRead();
      if (historyDelete && historyDelete.read && app.historyComplete &&
          P.historyRemovalConfirmed(historyDelete.before, past, historyDelete.id)) {
        finishHistoryDelete('history_deleted', 'good');
      }
    }
    if (videos) app.timelapses = videos;
    if (!list && !past && !videos) {
      P.mergeStatus(app.status, message);
      if (message && typeof message === 'object') confirmControls(message);
    }
    if (P.hasSpoolList(message)) {
      if (revisions) app.resourceRevisions.slots = revisions.slots;
      if (app.slotRefresh) finishSlotRefresh('slots_refreshed');
    }
    updateFeed(message);
    updateRfid(message);
    updateMaterialEditor(message);
    refreshFilamentMetadata();
    updateExclusion(message);
    render();
  }

  function forgetLists() {
    printerConnection += 1;
    clearPrinterCatalog();
    finishFeed();
    finishRfid();
    finishSlotRefresh();
    if (materialEditor) closeDialog();
    if (exclusionDialog) closeDialog();
    if (historyDialog) closeDialog();
    finishExclusion();
    finishHistoryRead();
    finishHistoryDelete();
    Object.keys(pendingControls).forEach(clearControl);
    app.files = null;
    app.cameraSelection = null;
    app.resourceRevisions = {};
    app.history = null;
    app.historyComplete = false;
    app.timelapses = null;
    app.asked = {};
    app.chart = [];
    app.slot = '';
    app.consoleLog = [];
    app.consoleHistory = [];
    app.consoleRecall = 0;
    refreshFilamentMetadata();
  }

  function connectTo(address, name) {
    if (BOOT.deviceCamera) {
      var target = parseAddress(BOOT.deviceCamera.address);
      if (!target || target.host !== address.host || target.httpPort !== address.httpPort) return;
    }
    app.devicePage = '';
    app.deviceLinkAttempted = false;
    app.deviceStatus = '';
    app.host = address.host;
    app.httpPort = address.httpPort;
    app.printerName = name || '';
    app.status = {};
    forgetLists();
    app.cameraOn = false;
    app.connectError = '';
    forgetUpload();
    app.link = 'connecting';
    app.reason = '';
    if (app.mode === 'direct') remember('cc-address', addressText());
    channel.connect();
    render();
  }

  // The printer just left stays offered on the connect screen, one click to return.
  function leavePrinter() {
    if (BOOT.deviceCamera) return;
    app.previous = { address: { host: app.host, httpPort: app.httpPort }, name: app.printerName, label: addressText() };
    channel.disconnect();
    if (app.mode === 'direct') remember('cc-address', '');
    forgetUpload();
    app.host = '';
    app.devicePage = '';
    app.deviceLinkAttempted = false;
    app.deviceStatus = '';
    app.link = 'idle';
    app.status = {};
    forgetLists();
    render();
  }

  window.setInterval(function () {
    if (app.link === 'online' && !document.hidden && !app.slotRefresh) channel.send(P.requests.slots());
  }, SLOT_POLL_MS);

  function refreshSlots() {
    if (app.slotRefresh) return;
    app.slotRefresh = window.setTimeout(function () { finishSlotRefresh('slots_refresh_timeout', 'bad'); }, 7000);
    if (!send(P.requests.slots())) finishSlotRefresh();
    render();
  }

  function finishSlotRefresh(key, tone) {
    if (!app.slotRefresh) return;
    window.clearTimeout(app.slotRefresh);
    app.slotRefresh = 0;
    if (key) toast(t(key), tone);
    render();
  }

  // ---- messages from the plugin (bridge only) ------------------------------

  function onPluginMessage(message) {
    if (!message || typeof message !== 'object') return;
    if (message.type === 'boot') {
      app.printers = Array.isArray(message.printers) ? message.printers : [];
      app.devicePage = typeof message.devicePage === 'string' ? message.devicePage : '';
      app.deviceStatus = message.deviceStatus || '';
      app.connections = message.connections || {};
      if (THEMES.indexOf(message.theme) !== -1) app.theme = message.theme;
      var address = message.address ? parseAddress(message.address) : null;
      if (address) {
        app.host = address.host;
        app.httpPort = address.httpPort;
        app.printerName = message.name || '';
      }
      render();
    } else if (message.tag !== app.tag) {
      // From a connection this screen has already left.
    } else if (message.type === 'device_link') {
      app.devicePage = typeof message.devicePage === 'string' ? message.devicePage : '';
      app.deviceStatus = message.deviceStatus || '';
      app.deviceLinkAttempted = true;
      openSettings();
    } else if (message.type === 'filament_choices') {
      updateFilamentChoices(message.requestId, message.choices);
    } else if (message.type === 'link') {
      setLink(message.state, message.reason);
    } else if (message.type === 'snapshot') {
      app.status = message.status && typeof message.status === 'object' ? message.status : {};
      confirmControls(app.status);
      updateFeed(app.status);
      refreshFilamentMetadata();
      updateExclusion();
      updateMaterialEditor();
      render();
    } else if (message.type === 'frame') {
      if (Object.prototype.hasOwnProperty.call(message, 'filamentCatalog')) {
        receivePrinterCatalog(message.filamentCatalog, false);
      }
      onPrinterMessage(message.data, message.resourceRevisions);
    } else if (message.type === 'camera_answer') {
      handleCameraAnswer(message);
    } else if (message.type === 'connection_options') {
      app.connections = message.connections || {};
      if (typeof message.devicePage === 'string') app.devicePage = message.devicePage;
      app.cameraOn = false;
      render();
    } else if (message.type === 'probe_connection') {
      if (probeListener) probeListener(message);
    } else if (message.type === 'filament_metadata') {
      if (filamentAsked && message.requestId === filamentRequest) {
        app.filamentPlan = message.plan && P.plannedFilament(message.plan.mm, message.plan.grams);
        render();
      }
    } else if (message.type === 'timelapse_download') {
      if (message.result === 'saved' && typeof message.path === 'string') {
        confirm({
          title: t('timelapse_download_success'),
          cancelText: t('btn_close'),
          body: h('p', { class: 'timelapse-saved-path', text: message.path })
        });
      } else if (message.result !== 'cancelled') {
        toast(t('timelapse_download_failed'), 'bad');
      }
    } else if (message.type === 'history_delete_sent') {
      if (historyDelete && message.id === historyDelete.id) historyDeleteSent();
    } else if (message.type === 'rfid_refresh_sent') {
      if (pendingRfid && message.cfsRequestId === pendingRfid.id && isCurrentPrinter(pendingRfid.connection)) pendingRfid.sent = true;
    } else if (message.type === 'bad_address') {
      app.host = '';
      app.link = 'idle';
      app.connectError = t('connect_bad_address');
      render();
    } else if (message.type === 'rejected') {
      if (message.code === 'not_connected') Object.keys(pendingControls).forEach(clearControl);
      if (message.request === 'resourceControl' && message.cfsRequestId !== undefined) {
        var reason = message.code === 'feed_busy' ? 'feed_in_progress' :
          ['not_connected', 'rfid_preloading', 'rfid_busy', 'rfid_occupied', 'rfid_unavailable',
            'feed_rack_insert', 'feed_rack_no_filament', 'feed_rack_set_type'].includes(message.code) ? message.code : 'state_changed';
        if (pendingFeed && message.cfsRequestId === pendingFeed.id) finishFeed(reason);
        if (pendingRfid && message.cfsRequestId === pendingRfid.id) {
          finishRfid(reason, 'bad');
        }
      } else if (message.request === 'deleteHistory') {
        finishHistoryDelete('history_delete_unconfirmed', 'bad');
      } else if (message.request === 'jobControl' || message.request === 'resourceControl') {
        toast(t(message.code === 'not_connected' ? 'not_connected' : 'state_changed'), 'bad');
      } else if (message.request !== 'modifyMaterial' || !rejectMaterialEdit(message.code)) {
        toast(t(message.code === 'not_connected' ? 'not_connected' : 'rejected'), 'bad');
      }
      render();
    }
  }

  // ---- confirmations -----------------------------------------------------

  var closeDialog = function () {};

  function confirm(options) {
    var veil = document.getElementById('veil');
    var returnTo = document.activeElement;
    function close() {
      if (typeof options.onClose === 'function') options.onClose();
      veil.hidden = true;
      veil.textContent = '';
      document.removeEventListener('keydown', onKey);
      if (returnTo && returnTo.focus) returnTo.focus();
    }
    function onKey(event) { if (event.key === 'Escape') close(); }
    function accept() { if (options.onConfirm() !== false) close(); }
    var cancel = h('button', { class: 'btn', type: 'button', text: options.cancelText || t('btn_cancel'), onclick: close });
    var ok = options.onConfirm
      ? h('button', { class: 'btn ' + (options.tone || 'primary'), type: 'button', text: options.action, onclick: accept })
      : null;
    var body = [h('h2', { text: options.title })];
    (options.lines || []).forEach(function (line) { if (line) body.push(h('p', { text: line })); });
    if (options.body) body.push(options.body);
    body.push(h('div', { class: 'dialog-actions' }, [cancel, ok]));
    closeDialog();
    closeDialog = close;
    veil.textContent = '';
    veil.appendChild(h('form', {
      class: 'dialog' + (options.wide ? ' wide' : '') + (options.dialogClass ? ' ' + options.dialogClass : ''), role: 'dialog', 'aria-modal': 'true', novalidate: true,
      onsubmit: function (event) { event.preventDefault(); if (options.submits) accept(); }
    }, body));
    veil.onclick = function (event) { if (event.target === veil) close(); };
    veil.hidden = false;
    document.addEventListener('keydown', onKey);
    (options.focus || cancel).focus();
    return ok;
  }

  function askStart(file) {
    var connection = printerConnection;
    var view = P.view(app.status);
    var throughCfs = view.boxes.some(function (box) { return box.kind === 'cfs'; });
    confirm({
      title: t('confirm_start_title'),
      lines: [t('confirm_start_text', { name: file.name, printer: printerLabel(view) }),
              throughCfs ? t('confirm_start_cfs') : ''],
      action: t('btn_confirm_start'),
      onConfirm: function () {
        // The printer may have started something else while the question was open.
        var now = P.view(app.status);
        if (!now.canStart || !isCurrentPrinter(connection) || !P.fileStillListed(app.files, file)) { toast(t('state_changed'), 'bad'); return; }
        send(P.requests.start(file.path, now.selfTest));
      }
    });
  }

  function askJob(kind) {
    var view = P.view(app.status);
    var job = P.activePrintJobKey(app.status);
    var connection = printerConnection;
    var name = view.job ? view.job.name : '';
    var spec = {
      pause: { title: 'confirm_pause_title', action: 'btn_pause', request: P.requests.pause, can: 'canPause' },
      resume: { title: 'confirm_resume_title', action: 'btn_resume', request: P.requests.resume, can: 'canResume' },
      stop: { title: 'confirm_stop_title', action: 'btn_confirm_stop', request: P.requests.stop, tone: 'danger',
              can: 'canStop', line: t('confirm_stop_text', { name: name }) }
    }[kind];
    confirm({
      title: t(spec.title),
      lines: [spec.line || name],
      action: t(spec.action),
      tone: spec.tone,
      onConfirm: function () {
        if (!job || printerConnection !== connection || P.activePrintJobKey(app.status) !== job || !P.view(app.status)[spec.can]) {
          toast(t('state_changed'), 'bad');
          return;
        }
        send(spec.request(), JSON.parse(job));
      }
    });
  }

  function finishExclusion(key, tone) {
    if (!exclusionRequest) return;
    window.clearTimeout(exclusionRequest.timer);
    exclusionRequest = null;
    if (key) toast(t(key), tone);
    render();
  }

  function updateExclusion(message) {
    if (exclusionDialog) exclusionDialog(message);
    if (!exclusionRequest) return;
    if (app.link !== 'online') finishExclusion();
    else if (P.exclusionJobKey(app.status) !== exclusionRequest.job) finishExclusion('exclude_unconfirmed', 'bad');
    else if (Array.isArray(app.status.excluded_objects) && app.status.excluded_objects.indexOf(exclusionRequest.name) !== -1) {
      finishExclusion('exclude_confirmed');
    }
  }

  function askExcludeObject() {
    var job = P.exclusionJobKey(app.status);
    if (!job || app.link !== 'online' || exclusionRequest) return;
    var received = false;
    var timedOut = false;
    var lastInputs = null;
    var labels = { current: 'exclude_current', excluded: 'exclude_excluded', last: 'exclude_last' };
    var note = h('p', { role: 'status', text: t('exclude_loading') });
    var svgNamespace = 'http://www.w3.org/2000/svg';
    var map = document.createElementNS(svgNamespace, 'svg');
    map.setAttribute('class', 'exclude-map');
    map.setAttribute('aria-hidden', 'true');
    map.setAttribute('hidden', '');
    var shapes = [];
    var selectedName = '';
    var rows = [];
    var choices = h('div', { class: 'exclude-choices', role: 'group', 'aria-label': t('exclude_choose') });
    var noGeometry = h('p', { class: 'exclude-no-geometry', text: t('exclude_no_geometry'), hidden: true });
    var selectedNote = h('p', { class: 'exclude-selection', role: 'status', text: t('exclude_pick_hint') });
    var layout = h('div', { class: 'exclude-layout' }, [
      h('div', { class: 'exclude-plan' }, [map, noGeometry]), choices
    ]);
    var ok = confirm({
      title: t('btn_exclude_object'),
      lines: [t('exclude_help')],
      body: h('div', {}, [note, layout, selectedNote]),
      wide: true,
      dialogClass: 'exclude-dialog',
      action: t('btn_exclude'),
      tone: 'danger',
      onClose: function () {
        window.clearTimeout(timer);
        exclusionDialog = null;
      },
      onConfirm: function () {
        var name = selectedName;
        var options = currentOptions();
        if (!options || !options.some(function (row) { return row.name === name && row.state === 'available'; })) {
          toast(t('state_changed'), 'bad');
          refresh();
          return false;
        }
        if (!send(P.requests.excludeObject(name), JSON.parse(job))) return false;
        exclusionRequest = { name: name, job: job, timer: window.setTimeout(function () {
          finishExclusion('exclude_unconfirmed', 'bad');
        }, EXCLUSION_TIMEOUT_MS) };
        render();
        return true;
      }
    });
    ok.disabled = true;
    function selectShape() {
      ok.disabled = !selectedName;
      selectedNote.textContent = selectedName ? t('exclude_selected', { name: selectedName }) : t(shapes.length ? 'exclude_pick_hint' : 'exclude_choose');
      shapes.forEach(function (item) {
        item.shape.classList.toggle('selected', item.name === selectedName);
        if (item.shape.getAttribute('role') === 'button') item.shape.setAttribute('aria-pressed', String(item.name === selectedName));
      });
      rows.forEach(function (item) {
        item.button.classList.toggle('selected', item.name === selectedName);
        item.button.setAttribute('aria-pressed', String(item.name === selectedName));
      });
    }
    function choose(name) {
      var options = currentOptions();
      if (!options || !options.some(function (row) { return row.name === name && row.state === 'available'; })) return;
      selectedName = name;
      selectShape();
    }
    function svg(tag, attributes, text) {
      var element = document.createElementNS(svgNamespace, tag);
      Object.keys(attributes || {}).forEach(function (key) { element.setAttribute(key, attributes[key]); });
      if (text !== undefined) element.textContent = text;
      return element;
    }
    function drawShapes(options) {
      map.replaceChildren();
      shapes = [];
      var plotted = (options || []).filter(function (row) { return row.polygon || row.center; });
      map.toggleAttribute('hidden', !plotted.length);
      noGeometry.hidden = !options || Boolean(plotted.length);
      layout.classList.toggle('without-map', !plotted.length);
      if (!plotted.length) return;
      var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
      plotted.forEach(function (row) {
        (row.polygon || [row.center]).forEach(function (point) {
          var x = point[0], y = point[1];
          minX = Math.min(minX, x);
          maxX = Math.max(maxX, x);
          minY = Math.min(minY, y);
          maxY = Math.max(maxY, y);
        });
      });
      var padding = Math.max(5, Math.max(maxX - minX, maxY - minY) * 0.12);
      minX = Math.floor(Math.min(0, minX - padding) / 10) * 10;
      minY = Math.floor(Math.min(0, minY - padding) / 10) * 10;
      maxX = Math.ceil((maxX + padding) / 10) * 10;
      maxY = Math.ceil((maxY + padding) / 10) * 10;
      var bedX = Number(app.status.bedSize_x), bedY = Number(app.status.bedSize_y);
      if (Number.isFinite(bedX) && Number.isFinite(bedY) && bedX > 0 && bedY > 0 && bedX <= 10000 && bedY <= 10000) {
        minX = Math.min(0, minX);minY = Math.min(0, minY);
        maxX = Math.max(bedX, maxX - padding);maxY = Math.max(bedY, maxY - padding);
      }
      var x0 = 40, y0 = 20, extent = 320;
      var scale = extent / Math.max(maxX - minX, maxY - minY, 1);
      function x(v) { return x0 + (v - minX) * scale; }
      function y(v) { return y0 + extent - (v - minY) * scale; }
      map.setAttribute('viewBox', '0 0 384 384');
      map.removeAttribute('aria-hidden');
      map.setAttribute('role', 'group');
      map.setAttribute('aria-label', t('exclude_plan'));
      var gridWidth = (maxX - minX) * scale, gridHeight = (maxY - minY) * scale;
      map.appendChild(svg('rect', { x: x0, y: y0 + extent - gridHeight, width: gridWidth, height: gridHeight, class: 'exclude-grid-border' }));
      var step = Math.max(10, Math.ceil(Math.max(maxX - minX, maxY - minY) / 5 / 10) * 10);
      for (var gx = Math.ceil(minX / step) * step; gx <= maxX; gx += step) {
        map.appendChild(svg('line', { x1: x(gx), x2: x(gx), y1: y0 + extent - gridHeight, y2: y0 + extent, class: 'exclude-grid-line' }));
        map.appendChild(svg('text', { x: x(gx), y: y0 + extent + 18, class: 'exclude-axis-label', 'text-anchor': 'middle' }, String(gx)));
      }
      for (var gy = Math.ceil(minY / step) * step; gy <= maxY; gy += step) {
        map.appendChild(svg('line', { x1: x0, x2: x0 + gridWidth, y1: y(gy), y2: y(gy), class: 'exclude-grid-line' }));
        map.appendChild(svg('text', { x: x0 - 8, y: y(gy) + 4, class: 'exclude-axis-label', 'text-anchor': 'end' }, String(gy)));
      }
      map.appendChild(svg('text', { x: x0 + extent, y: 380, class: 'exclude-axis-label', 'text-anchor': 'end' }, 'X · mm'));
      map.appendChild(svg('text', { x: 8, y: 12, class: 'exclude-axis-label' }, 'Y · mm'));
      plotted.forEach(function (row) {
        var shape = svg('g', { class: 'exclude-object ' + row.state });
        shape.appendChild(svg('title', {}, row.name));
        var cx, cy;
        if (row.polygon) {
          shape.appendChild(svg('polygon', { class: 'exclude-shape', points: row.polygon.map(function (p) { return x(p[0]) + ',' + y(p[1]); }).join(' ') }));
          var pointsX = row.polygon.map(function (p) { return p[0]; });
          var pointsY = row.polygon.map(function (p) { return p[1]; });
          cx = (Math.min.apply(null, pointsX) + Math.max.apply(null, pointsX)) / 2;
          cy = (Math.min.apply(null, pointsY) + Math.max.apply(null, pointsY)) / 2;
        }
        if (row.center && (!row.polygon || (row.center[0] >= Math.min.apply(null, pointsX) && row.center[0] <= Math.max.apply(null, pointsX) &&
            row.center[1] >= Math.min.apply(null, pointsY) && row.center[1] <= Math.max.apply(null, pointsY)))) {
          cx = row.center[0]; cy = row.center[1];
        }
        // A centre-only marker is a UI pin, not an invented object outline.
        if (!row.polygon) shape.appendChild(svg('circle', { cx: x(cx), cy: y(cy), r: 12, class: 'exclude-shape exclude-pin' }));
        var index = options.indexOf(row) + 1;
        shape.appendChild(svg('text', { x: x(cx), y: y(cy) + 4, class: 'exclude-object-label', 'text-anchor': 'middle' }, String(index)));
        if (row.state === 'available') {
          shape.setAttribute('role', 'button');shape.setAttribute('tabindex', '0');shape.setAttribute('aria-label', row.name);
          shape.addEventListener('click', function () { choose(row.name); });
          shape.addEventListener('keydown', function (event) {
            if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); choose(row.name); }
          });
        }
        map.appendChild(shape);
        shapes.push({ name: row.name, shape: shape });
      });
    }
    function currentOptions() {
      return received && app.link === 'online' && P.exclusionJobKey(app.status) === job ? P.exclusionOptions(app.status) : null;
    }
    function refresh(message) {
      if (message && Object.prototype.hasOwnProperty.call(message, 'objects')) received = true;
      var current = app.link === 'online' && P.exclusionJobKey(app.status) === job;
      var inputs = [current, received, timedOut, app.status.objects, app.status.current_object, app.status.excluded_objects, app.status.bedSize_x, app.status.bedSize_y];
      if (lastInputs && inputs.every(function (value, index) { return value === lastInputs[index]; })) return;
      lastInputs = inputs;
      var options = currentOptions();
      var status = timedOut ? 'exclude_no_reply' : 'exclude_loading';
      if (!current) status = 'state_changed';
      else if (options) {
        window.clearTimeout(timer);
        status = options.some(function (row) { return row.state === 'available'; }) ? 'exclude_choose' : 'exclude_no_choice';
      }
      note.textContent = t(status);
      layout.hidden = !options || !options.length;
      selectedNote.hidden = !options || !options.length;
      var previous = selectedName;
      selectedName = (options || []).some(function (row) { return row.name === previous && row.state === 'available'; }) ? previous : '';
      choices.replaceChildren();
      rows = [];
      (options || []).forEach(function (row, index) {
        var suffix = labels[row.state];
        var button = h('button', { class: 'exclude-choice ' + row.state, type: 'button', disabled: Boolean(suffix),
          onclick: function () { choose(row.name); } }, [
          h('span', { class: 'exclude-number', text: String(index + 1) }),
          h('span', { class: 'exclude-choice-text' }, [h('b', { text: row.name }),
            h('small', { text: suffix ? t(suffix) : row.center && !row.polygon ? t('exclude_center_only') : t('exclude_available') })])
        ]);
        choices.appendChild(button);
        rows.push({ name: row.name, button: button });
      });
      drawShapes(options);
      selectShape();
    }
    exclusionDialog = refresh;
    var timer = window.setTimeout(function () {
      timedOut = true;
      refresh();
    }, EXCLUSION_TIMEOUT_MS);
    if (!send(P.requests.printObjects())) { timedOut = true; refresh(); }
  }

  // A heater target; ``value`` is what was typed in place, the dialog shows it for a last look.
  function askHeat(kind, value) {
    var view = P.view(app.status);
    var heater = view[kind];
    if (!heater) return;
    var typed = value === undefined ? String(heater.target || 0) : String(value).trim();
    var input = h('input', {
      class: 'field temp-in', type: 'number', inputmode: 'numeric', min: '0', max: String(heater.max),
      step: '1', value: typed, 'aria-label': t('heat_field')
    });
    var problem = h('p', { class: 'error', hidden: true, text: t('heat_bad', { max: heater.max }) });
    confirm({
      title: t(kind === 'nozzle' ? 'confirm_nozzle_title' : 'confirm_bed_title'),
      lines: [t('heat_range', { max: heater.max })],
      body: h('div', {}, [h('label', { class: 'inline' }, [h('span', { text: t('heat_field') }), input]), problem]),
      action: t('btn_confirm_apply'),
      focus: input,
      submits: true,
      onConfirm: function () {
        var target = Number(input.value);
        if (input.value.trim() === '' || Math.floor(target) !== target || target < 0 || target > heater.max) {
          problem.hidden = false;
          return false;
        }
        send(P.requests[kind](target));
        return true;
      }
    });
    input.select();
  }

  // ---- upload ------------------------------------------------------------

  function askUpload(file) {
    var name = P.uploadName(file.name);
    if (!name || !file.size) { toast(t('upload_bad_file'), 'bad'); return; }
    if (app.uploading) return;
    var connection = printerConnection;
    var selection = ++uploadRun;
    readFilaments(file).then(function (filaments) {
      if (uploadRun === selection && printerConnection === connection && app.link === 'online') showUploadDialog(file, name, filaments);
    });
  }

  // The filaments the file was sliced for, read from its settings comments; null when it has none.
  function readFilaments(file) {
    function part(blob) {
      return typeof blob.text === 'function' ? blob.text() : Promise.resolve('');
    }
    return part(file.slice(Math.max(0, file.size - GCODE_SETTINGS_BYTES))).then(function (tail) {
      var found = P.gcodeFilaments(tail);
      if (found || file.size <= GCODE_SETTINGS_BYTES) return found;
      return part(file.slice(0, GCODE_SETTINGS_BYTES)).then(P.gcodeFilaments);
    }).catch(function () { return null; });
  }

  function swatch(shade) {
    return h('span', { class: 'dot', vars: { '--paint': shade || 'transparent' } });
  }

  function slotLabel(slot) {
    var kind = slot.name && slot.name !== slot.type ? slot.type + ' ' + slot.name : slot.type;
    return 'CFS ' + slot.boxNumber + ' · ' + slot.letter + (kind ? ' · ' + kind : '');
  }

  /*
   * One question for the whole upload: where the file goes, what happens after
   * it, and for a print through the CFS which slot feeds each filament of the
   * file. Nothing is sent before the answer.
   */
  function showUploadDialog(file, name, filaments) {
    var connection = printerConnection;
    var view = P.view(app.status);
    var slots = P.cfsSlots(view.boxes);
    var canCfs = view.canStart && Boolean(filaments) && slots.length > 0;
    var choices = [['only', 'upload_only']];
    if (canCfs) choices.push(['cfs', 'upload_print_cfs']);
    if (view.canStart) choices.push(['holder', 'upload_print_holder']);

    var after = h('select', { class: 'field', 'aria-label': t('upload_after_label') },
      choices.map(function (choice) { return h('option', { value: choice[0], text: t(choice[1]) }); }));
    var pickers = [];
    var rows = (canCfs ? filaments : []).map(function (filament) {
      var first = P.defaultSlot(filament, slots);
      var shown = swatch(first.color);
      var picker = h('select', {
        class: 'field', 'aria-label': String(filament.index + 1),
        onchange: function () { shown.style.setProperty('--paint', slots[picker.selectedIndex].color); }
      }, slots.map(function (slot) {
        return h('option', { value: slot.key, selected: slot.key === first.key, text: slotLabel(slot) });
      }));
      pickers.push(picker);
      return h('div', { class: 'map-row' }, [
        swatch(filament.color),
        h('span', { class: 'map-name', text: (filament.index + 1) + (filament.type ? ' · ' + filament.type : '') }),
        h('span', { class: 'map-arrow', 'aria-hidden': 'true', text: '→' }),
        picker, shown
      ]);
    });
    var mapping = h('div', { class: 'map', hidden: true }, [h('p', { text: t('map_title') }), h('div', { class: 'map-rows' }, rows)]);
    var selfTest = h('input', { type: 'checkbox', checked: view.selfTest === 1 });
    var selfTestRow = h('label', { class: 'inline check', hidden: true }, [selfTest, h('span', { text: t('self_test_label') })]);
    var ok = null;
    function update() {
      mapping.hidden = after.value !== 'cfs';
      selfTestRow.hidden = after.value === 'only' || view.selfTest === null;
      if (ok) ok.textContent = t(after.value === 'only' ? 'btn_confirm_upload' : 'btn_confirm_upload_print');
    }
    after.addEventListener('change', update);

    ok = confirm({
      title: t('confirm_upload_title'),
      lines: [
        t('confirm_upload_text', { name: name, size: fileSize(file.size), printer: printerLabel(view) }),
        // Why a print through the CFS is not among the choices, when that is the file's doing.
        view.canStart && slots.length && !filaments ? t('map_no_filaments') : ''
      ],
      body: h('div', {}, [
        choices.length > 1 ? h('label', { class: 'inline' }, [h('span', { text: t('upload_after_label') }), after]) : null,
        mapping, selfTestRow
      ]),
      wide: canCfs,
      action: t('btn_confirm_upload'),
      onConfirm: function () {
        if (printerConnection !== connection) { toast(t('state_changed'), 'bad'); return; }
        upload(file, name, {
          after: after.value,
          filaments: filaments,
          chosen: pickers.map(function (picker) { return slots[picker.selectedIndex]; }),
          selfTest: view.selfTest === null ? null : (selfTest.checked ? 1 : 0)
        });
      }
    });
    update();
  }

  // What was chosen for after the upload, once the printer lists the file.
  function startUploaded(plan, listed) {
    if (!plan || plan.after === 'only') return;
    var now = P.view(app.status);
    // The printer may have started something else, or a spool may have been changed, meanwhile.
    if (!now.canStart) { toast(t('state_changed'), 'bad'); return; }
    if (plan.after === 'holder') {
      send(P.requests.start(listed.path, plan.selfTest));
      return;
    }
    var loaded = P.cfsSlots(now.boxes);
    var unchanged = plan.chosen.every(function (slot) {
      return loaded.some(function (entry) {
        return entry.key === slot.key && entry.type === slot.type && entry.color === slot.color;
      });
    });
    if (!unchanged) { toast(t('cfs_changed'), 'bad'); return; }
    if (send(P.requests.colorMatch(listed.path, plan.filaments, plan.chosen))) {
      send(P.requests.multiColorPrint(listed.path, plan.selfTest));
    }
  }

  /*
   * The page hands the file to the printer itself, the way a browser posts a
   * form. The printer's answer cannot be read from here, so the upload counts
   * only when the printer lists the file with the size that was sent.
   */
  function upload(file, name, plan) {
    if (app.link !== 'online') { toast(t('not_connected'), 'bad'); return; }
    var form = new FormData();
    form.append('file', file, name);
    var before = app.files;
    var run = uploadRun += 1;
    var cancel = new AbortController();
    uploadAbort = cancel;
    var limit = window.setTimeout(function () { cancel.abort(); }, UPLOAD_LIMIT_MS);
    app.uploading = name;
    render();
    window.fetch('http://' + addressText() + '/upload/' + encodeURIComponent(name), {
      method: 'POST', mode: 'no-cors', body: form, signal: cancel.signal
    }).then(function (response) {
      window.clearTimeout(limit);
      if (run !== uploadRun) return;
      uploadAbort = null;
      if (!response.ok && response.type !== 'opaque') { finishUpload('upload_failed', 'bad'); return; }
      // The printer may never answer the question about its files: stop waiting then.
      pendingUpload = {
        name: name, size: file.size, tries: 6, before: before, plan: plan, readable: response.ok,
        timer: window.setTimeout(function () { finishUpload('upload_unconfirmed', 'bad'); }, 12000)
      };
      if (channel.send(P.requests.files()) === false) finishUpload('upload_not_listed', 'bad');
    }, function () {
      window.clearTimeout(limit);
      if (run === uploadRun) {
        uploadAbort = null;
        finishUpload('upload_failed', 'bad');
      }
    });
  }

  function finishUpload(key, tone) {
    var name = app.uploading;
    forgetUpload();
    toast(t(key, { name: name }), tone);
    render();
  }

  // Ends the wait for an upload without a word, when the printer it went to is left.
  function forgetUpload() {
    uploadRun += 1;
    if (uploadAbort) uploadAbort.abort();
    uploadAbort = null;
    if (pendingUpload) window.clearTimeout(pendingUpload.timer);
    pendingUpload = null;
    app.uploading = null;
  }

  function checkUpload() {
    var request = pendingUpload;
    if (!request) return;
    var listed = P.listedUpload(app.files, request.name, request.size, request.before, request.readable);
    if (listed) {
      finishUpload('upload_done', '');
      startUploaded(request.plan, listed);
      return;
    }
    request.tries -= 1;
    if (request.tries <= 0) {
      finishUpload(P.findFile(app.files, request.name) ? 'upload_unconfirmed' : 'upload_not_listed', 'bad');
      return;
    }
    // A printer can answer before it has indexed a file it just received.
    window.setTimeout(function () { if (pendingUpload === request) channel.send(P.requests.files()); }, 700);
  }

  // ---- the Device tab address (bridge only) --------------------------------

  function copyField(field) {
    var done = function () { toast(t('copied'), ''); };
    var fallback = function () {
      field.focus();
      field.select();
      try {
        if (document.execCommand('copy')) { done(); return; }
      } catch (error) { /* Keep the address selected for manual copying. */ }
      toast(t('copy_manually'), 'bad');
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(field.value).then(done, fallback);
    } else {
      fallback();
    }
  }

  function setTheme(name) {
    app.theme = name;
    if (app.mode === 'bridge') bridge.post({ type: 'theme', value: app.theme });
    else remember('cc-theme', app.theme);
    render();
  }

  // The look, printer selection, and local address for OrcaSlicer's Printer tab.
  function requestDeviceLink(newPort) {
    closeDialog();
    bridge.post({ type: 'device_link', tag: app.tag, newPort: newPort === true });
  }

  function replaceDevicePort() {
    closeDialog();
    confirm({
      title: t('settings_tab_new_address_title'), action: t('settings_tab_new_address'),
      lines: [t('settings_tab_new_address_text')],
      onConfirm: function () { requestDeviceLink(true); }
    });
  }

  function openSettings() {
    var select = h('select', { class: 'field', 'aria-label': t('theme_label'), onchange: function () { setTheme(select.value); } },
      THEMES.map(function (name) { return h('option', { value: name, selected: name === app.theme, text: t('theme_' + name) }); }));
    var view = P.view(app.status);
    var printer = app.host
      ? [h('div', { class: 'settings-value' }, [h('b', { text: printerLabel(view) }), h('span', { text: addressText() })]),
         h('div', { class: 'inline' }, [
           BOOT.deviceCamera ? null : h('button', { class: 'btn', type: 'button', text: t('btn_change_printer'),
             onclick: function () { closeDialog(); leavePrinter(); } }),
           h('button', { class: 'btn', type: 'button', text: t('advanced_title'), onclick: openAdvanced })
         ])]
      : [h('div', { class: 'settings-value', text: t('settings_no_printer') })];
    var tab;
    if (app.mode === 'bridge' && app.devicePage) {
      var address = app.devicePage;
      var field = h('input', { class: 'field address', type: 'text', readonly: true, value: address, 'aria-label': t('tab_title'),
                               onfocus: function () { field.select(); } });
      tab = [h('p', { text: t('tab_text') }),
             h('div', { class: 'inline' }, [field, h('button', { class: 'btn primary', type: 'button', text: t('btn_copy'), onclick: function () { copyField(field); } })]),
             h('p', { class: 'settings-note', text: t('settings_tab_connection_fields') }),
             h('p', { class: 'settings-note', text: app.host ? t('settings_tab_no_bridge') : t('settings_tab_no_printer') })];
    } else if (app.mode === 'direct') {
      tab = [h('p', { text: t('settings_tab_here') })];
    } else if (app.host) {
      var tried = app.deviceLinkAttempted || Boolean(app.deviceStatus);
      var hint = app.deviceStatus === 'port_busy' ? 'settings_tab_port_busy' :
        app.deviceStatus === 'permission' ? 'settings_tab_permission' : tried ? 'settings_tab_unavailable' : 'tab_text';
      tab = [h('p', { text: t(hint) }), h('div', { class: 'inline' }, [
        h('button', { type: 'button', class: 'btn', text: t(tried ? 'btn_retry' : 'settings_tab_create'),
          onclick: function () { requestDeviceLink(false); } }),
        app.deviceStatus === 'port_busy'
          ? h('button', { type: 'button', class: 'btn', text: t('settings_tab_new_address'), onclick: replaceDevicePort })
          : null
      ])];
    } else {
      tab = [h('p', { text: t('settings_tab_no_printer') })];
    }
    confirm({
      title: t('settings_title'), wide: true, cancelText: t('btn_close'),
      body: h('div', { class: 'settings' }, [
        h('section', {}, [h('h3', { text: t('theme_label') }), select]),
        h('section', {}, [h('h3', { text: t('settings_printer') })].concat(printer)),
        h('section', {}, [h('h3', { text: t('tab_title') })].concat(tab)),
        h('p', { class: 'settings-note', text: t('settings_version', { version: [BOOT.version, BOOT.build].filter(Boolean).join(' · ') }) })
      ])
    });
  }

  function printerOptions() {
    var address = addressText();
    var stored = app.host && Object.prototype.hasOwnProperty.call(app.connections, address) ? app.connections[address] : null;
    if (app.mode === 'direct' && app.host && !BOOT.deviceCamera) {
      try { stored = JSON.parse(recall('cc-connection-' + address)) || stored; } catch (error) { /* old page storage */ }
    }
    var options = Object.assign({ cameraMode: 'auto' }, DEFAULT_PORTS);
    if (stored) {
      Object.keys(DEFAULT_PORTS).forEach(function (key) {
        if (Number.isInteger(stored[key]) && stored[key] > 0 && stored[key] <= 65535) options[key] = stored[key];
      });
      var url = customCameraUrl(stored.cameraUrl);
      if (stored.cameraMode === 'custom') {
        if (url) { options.cameraMode = 'custom'; options.cameraUrl = url; }
      } else if (CAMERA_MODES.indexOf(stored.cameraMode) !== -1) options.cameraMode = stored.cameraMode;
    }
    return options;
  }

  // The owner's own stream for this printer, shown as an image. The same rule as
  // custom_camera_url in the plugin: http(s), a host, no credentials, no spaces.
  function customCameraUrl(value) {
    if (typeof value !== 'string' || !value.length || value.length > CAMERA_URL_MAX ||
        /[\u0000-\u0020\u007f]/.test(value) || !/^https?:\/\/[^/?#]+/i.test(value) || value.indexOf('#') !== -1) return '';
    var url;
    try { url = new URL(value); } catch (error) { return ''; }
    if ((url.protocol !== 'http:' && url.protocol !== 'https:') || !url.hostname ||
        url.port === '0' || url.username || url.password || /^[^/?#]*@/.test(value.replace(/^https?:\/\//i, ''))) return '';
    return value;
  }

  function openAdvanced() {
    if (!app.host) return;
    var selected = addressText();
    var current = printerOptions();
    var fields = {};
    var controls = [['wsPort', 'advanced_ws'], ['webrtcPort', 'advanced_webrtc'],
                    ['mjpegPort', 'advanced_mjpeg'], ['moonrakerPort', 'advanced_moonraker']];
    if (BOOT.deviceCamera) {
      var modes = { auto: t('advanced_camera_auto'), webrtc: 'WebRTC', mjpeg: 'MJPEG', custom: t('advanced_camera_custom') };
      var rows = [[t('advanced_camera_mode'), modes[current.cameraMode]]]
        .concat(current.cameraMode === 'custom' ? [[t('advanced_camera_url'), current.cameraUrl]] : [])
        .concat(controls.map(function (pair) {
          return [t(pair[1]), String(current[pair[0]])];
        }));
      confirm({
        title: t('advanced_title'), cancelText: t('btn_close'),
        lines: [t('advanced_device_readonly'), t('advanced_http_current', { port: app.httpPort })],
        body: h('div', { class: 'advanced-settings' }, rows.map(function (row) {
          return h('div', { class: 'advanced-row' }, [h('span', { text: row[0] }), h('span', { text: row[1] })]);
        }))
      });
      return;
    }
    var mode = h('select', { class: 'field', 'aria-label': t('advanced_camera_mode') }, [
      h('option', { value: 'auto', text: t('advanced_camera_auto'), selected: current.cameraMode === 'auto' }),
      h('option', { value: 'webrtc', text: 'WebRTC', selected: current.cameraMode === 'webrtc' }),
      h('option', { value: 'mjpeg', text: 'MJPEG', selected: current.cameraMode === 'mjpeg' }),
      h('option', { value: 'custom', text: t('advanced_camera_custom'), selected: current.cameraMode === 'custom' })
    ]);
    var cameraUrl = h('input', { class: 'field advanced-url', type: 'url', inputmode: 'url', spellcheck: 'false',
      autocomplete: 'off', maxlength: String(CAMERA_URL_MAX), value: current.cameraUrl || '',
      placeholder: 'http://192.168.1.10:1984/api/stream.mjpeg?src=k2', 'aria-label': t('advanced_camera_url') });
    var cameraUrlRow = h('label', { class: 'advanced-row advanced-url-row' }, [
      h('span', { text: t('advanced_camera_url') }), cameraUrl,
      h('small', { class: 'advanced-hint', text: t('advanced_camera_url_hint') })
    ]);
    function showUrlRow() { cameraUrlRow.hidden = mode.value !== 'custom'; }
    mode.onchange = showUrlRow;
    showUrlRow();
    function portField(pair) {
      var key = pair[0], label = t(pair[1]);
      fields[key] = h('input', { class: 'field advanced-port', type: 'number', min: '1', max: '65535',
        inputmode: 'numeric', value: String(current[key]), 'aria-label': label });
      return h('label', { class: 'advanced-row' }, [h('span', { text: label }), fields[key]]);
    }
    var note = h('p', { role: 'status', class: 'advanced-result', hidden: true });
    var timer;
    function values() {
      var result = { cameraMode: mode.value };
      if (mode.value === 'custom') {
        var url = customCameraUrl(cameraUrl.value.trim());
        if (!url) {
          cameraUrl.focus();
          note.hidden = false;
          note.textContent = t('advanced_bad_camera_url');
          return null;
        }
        result.cameraUrl = url;
      }
      for (var key of Object.keys(fields)) {
        var value = Number(fields[key].value);
        if (!Number.isInteger(value) || value < 1 || value > 65535) {
          fields[key].focus();
          note.hidden = false;
          note.textContent = t('advanced_bad_port');
          return null;
        }
        result[key] = value;
      }
      return result;
    }
    function showResult(result) {
      note.hidden = false;
      if (!result) { note.textContent = t('advanced_probe_failed'); return; }
      var labels = { ws: 'advanced_ws', http: 'advanced_http', webrtc: 'advanced_webrtc',
                     mjpeg: 'advanced_mjpeg', moonraker: 'advanced_moonraker' };
      var states = { ok: 'advanced_probe_ok', reachable: 'advanced_probe_port', unknown: 'advanced_probe_unknown',
                     unreachable: 'advanced_probe_unreachable' };
      note.replaceChildren.apply(note, Object.keys(labels).map(function (key) {
        return h('span', { text: t(labels[key]) + ' · ' + (typeof result[key] === 'number' ?
          'HTTP ' + result[key] : t(states[result[key]] || 'advanced_probe_unknown')) });
      }));
    }
    var probe = h('button', { class: 'btn', type: 'button', text: t('advanced_probe'), onclick: function () {
      var options = values();
      if (!options || addressText() !== selected) return;
      var id = ++nextProbeId;
      probe.disabled = true;
      note.hidden = false;
      note.textContent = t('link_connecting');
      probeListener = function (message) {
        if (message.requestId !== id) return;
        window.clearTimeout(timer);
        probe.disabled = false;
        probeListener = null;
        showResult(message.result);
      };
      timer = window.setTimeout(function () { probeListener({ requestId: id }); }, 5500);
      bridge.post({ type: 'probe_connection', tag: app.tag, requestId: id, options: options });
    } });
    confirm({
      title: t('advanced_title'), action: t('advanced_apply'),
      lines: [t('advanced_description'), t('advanced_http_current', { port: app.httpPort })],
      body: h('div', { class: 'advanced-settings' }, [
        h('label', { class: 'advanced-row' }, [h('span', { text: t('advanced_camera_mode') }), mode]), cameraUrlRow
      ].concat(controls.map(portField), [app.mode === 'bridge' ? probe : null, note])),
      onClose: function () { window.clearTimeout(timer); probeListener = null; },
      onConfirm: function () {
        var options = values();
        if (!options || addressText() !== selected) return false;
        if (app.mode === 'bridge') bridge.post({ type: 'connection_options', tag: app.tag, options: options });
        else {
          remember('cc-connection-' + selected, JSON.stringify(options));
          app.cameraOn = false;
          if (current.wsPort !== options.wsPort) {
            setLink('connecting');
            channel.connect();
          }
          render();
        }
        return true;
      }
    });
  }
