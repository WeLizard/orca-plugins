/*
 * What a Creality printer's status means, and the requests the screen sends.
 *
 * The page reads the printer in two ways (see README): through the plugin, or
 * straight from the page when it is opened on OrcaSlicer's own Device tab. Both
 * hand the same raw messages to this file, so every field is read here once.
 *
 * Sources: OrcaSlicer/OrcaSlicer 808dd7df (CrealityPrint.cpp,
 * CrealityPrintAgent.cpp), two captures from a K1C 2025 with a CFS (idle on
 * 2026-11-22, printing on 2026-11-25), 3dg1luk43/ha_creality_ws 58c00818,
 * DaviBe92/k2-websocket-re bc33fd2b, and the device page of Creality Print
 * itself (CrealityOfficial/CrealityPrint 9c930d8, resources/web/deviceMgr):
 * the commands it sends over the local network for moving, fans, speed, the
 * CFS, history and timelapses. No dependencies; loads in a page and in Node.
 */
var CCProtocol = (function () {
  'use strict';

  // The model value of K2-platform printers is a code; the K1 family names itself.
  var MODEL_NAMES = {
    F001: 'Ender-3 V3',
    F002: 'Ender-3 V3 Plus',
    F003: 'CR-10 SE',
    F004: 'Ender-5 Max',
    F005: 'Ender-3 V3 KE',
    F008: 'K2 Plus',
    F012: 'K2 Pro',
    F016: 'K2 SE',
    F021: 'K2',
    F022: 'SPARKX i7'
  };
  // Observed on the K1 family: 1 printing, 5 paused, 2 finished, 3 failed, 4 cancelled.
  var STATES = { 1: 'printing', 5: 'paused', 2: 'finished', 3: 'failed', 4: 'cancelled' };
  var SLOTS_PER_CFS = 4;
  var MAX_CFS = 4;
  var NOZZLE_LIMIT = 350;
  var BED_LIMIT = 130;

  function number(value) {
    var parsed;
    if (typeof value === 'number') parsed = value;
    else if (typeof value === 'string' && value.trim() !== '') parsed = Number(value.trim());
    else return null;
    return isFinite(parsed) ? parsed : null;
  }

  function integer(value) {
    var parsed = number(value);
    return parsed !== null && Math.floor(parsed) === parsed ? parsed : null;
  }

  function text(value, limit) {
    return typeof value === 'string' ? value.trim().slice(0, limit || 120) : '';
  }

  function within(value, low, high) {
    var parsed = number(value);
    return parsed !== null && parsed >= low && parsed <= high ? parsed : null;
  }

  function isObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  // Request replies do not belong to the printer status snapshot.
  var NOT_STATUS = { retGcodeFileInfo: true, retGcodeFileInfo2: true, retMaterials: true, modifyMaterial: true,
                     historyList: true, elapseVideoList: true };
  var OBJECT_FIELDS = ['objects', 'current_object', 'excluded_objects'];

  function catalogText(value, limit) {
    if (typeof value !== 'string' || /[\x00-\x1f\x7f]/.test(value)) return '';
    value = value.trim();
    return value.length <= limit ? value : '';
  }

  function catalogTemperature(value) {
    if (typeof value === 'string') {
      value = value.trim();
      if (value.length > 24 || !/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(value)) return null;
      value = Number(value);
    }
    if (typeof value !== 'number' || !(value >= 0 && value <= NOZZLE_LIMIT + 1e-8)) return null;
    var whole = Math.round(value);
    return value === whole || value === whole + 1e-8 ? whole : null;
  }

  // Creality Print sends reqMaterials over LAN and reads a flat retMaterials list.
  function filamentCatalog(raw, source, fromWire) {
    if (!Array.isArray(raw)) return null;
    var seen = new Set();
    var profiles = [];
    raw.slice(0, 512).forEach(function (item) {
      if (!isObject(item)) return;
      var record = fromWire ? item.base : item;
      if (!isObject(record) || (!fromWire && record.source !== source)) return;
      var type = catalogText(fromWire ? record.meterialType : record.type, 40);
      var vendor = catalogText(fromWire ? record.brand : record.vendor, 40);
      var name = catalogText(record.name, 60);
      if (!name || !/^[A-Za-z0-9][A-Za-z0-9_. +\-]{0,39}$/.test(type)) return;
      var min = catalogTemperature(record.minTemp);
      var max = catalogTemperature(record.maxTemp);
      if (min !== null && max !== null && min > max) min = max = null;
      var profile = { source: source, type: type, vendor: vendor, name: name, minTemp: min, maxTemp: max };
      var key = JSON.stringify(profile);
      if (!seen.has(key)) {
        seen.add(key);
        profiles.push(profile);
      }
    });
    return profiles;
  }

  // The printer sends its whole status once and then only what changed.
  function mergeStatus(status, message) {
    if (!isObject(message)) return status;
    var rfidReply = rfidReplyCode(message);
    var lastJob = exclusionJobKey(status);
    var newPrint = startsAnotherPrint(status, message);
    if (newPrint) {
      ['usedMaterialLength', 'printId', 'printStartTime'].forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(message, key)) delete status[key];
      });
    }
    var phase = integer(message.state);
    var previousPhase = integer(status.state);
    if (newPrint || (phase === 1 && previousPhase === 5)) {
      ['pause', 'isPaused'].forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(message, key)) delete status[key];
      });
    }
    if ((phase === 9 && previousPhase !== 9 || [1, 5].includes(phase) && [0, 2, 3, 4].includes(previousPhase)) &&
        !Object.prototype.hasOwnProperty.call(message, 'printFileName')) delete status.printFileName;
    Object.keys(message).forEach(function (key) {
      if (message.cmd === 'refreshBox' && (key === 'cmd' || key === 'result')) return;
      if (!NOT_STATUS[key]) status[key] = key === 'excluded_objects' ? excludedObjectNames(message[key]) : message[key];
    });
    if (rfidReply !== null) status.refreshBox = rfidReply;
    var nextJob = exclusionJobKey(status);
    if (!nextJob || nextJob !== lastJob) {
      OBJECT_FIELDS.forEach(function (key) {
        if (!nextJob || !Object.prototype.hasOwnProperty.call(message, key)) delete status[key];
      });
    }
    return status;
  }

  function baseName(path) {
    return text(path, 600).replace(/\\/g, '/').split('/').pop();
  }

  function modelName(status) {
    var model = text(status.model, 60);
    return MODEL_NAMES[model] || model;
  }

  function printerState(status) {
    var code = integer(status.state);
    var paused = code === 5 || integer(status.pause) === 1 || integer(status.isPaused) === 1;
    if (code === 1 && paused) return 'paused';
    if (STATES[code]) return STATES[code];
    if (code === 0) return 'idle';
    // The moment between accepting a job and printing it.
    if (code === 9) return 'preparing';
    return 'unknown';
  }

  function activePrintIdentity(status) {
    var state = typeof status.state === 'string' ? status.state.trim() : status.state;
    var filename = status.printFileName;
    var id = status.printId;
    var rawStart = typeof status.printStartTime === 'string' ? status.printStartTime.trim() : status.printStartTime;
    var started = (typeof rawStart === 'number' || (typeof rawStart === 'string' && /^\d+$/.test(rawStart))) ? Number(rawStart) : null;
    if (!Number.isSafeInteger(started) || started <= 0) started = null;
    if ([1, 5, 9, '1', '5', '9'].indexOf(state) === -1 || typeof filename !== 'string' || !filename.trim()) return null;
    var hasId = typeof id === 'string' && id.trim() && !/^0+$/.test(id.trim());
    if (!hasId && started === null) return null;
    return [filename, typeof id === 'string' ? id : '', started];
  }

  function activePrintJobKey(status) {
    var job = activePrintIdentity(status);
    if (!job) return null;
    var filename = text(job[0], 600).replace(/\\/g, '/');
    var path = text(status.filePath, 600).replace(/\\/g, '/');
    var listedPath = !filename.includes('/') && path.includes('/') && baseName(path) === filename ? path : '';
    return JSON.stringify(job.concat(listedPath));
  }

  function exclusionJobKey(status) {
    return printerState(status) === 'preparing' ? null : activePrintJobKey(status);
  }

  function exclusionOptions(status) {
    if (!exclusionJobKey(status) || typeof status.current_object !== 'string') return null;
    var excludedNames = excludedObjectNames(status.excluded_objects);
    if (excludedNames === null) return null;
    var objects = status.objects;
    if (typeof objects === 'string') {
      try { objects = JSON.parse(objects); } catch (error) { return null; }
    }
    if (!Array.isArray(objects)) return null;
    var names = new Map();
    for (var object of objects) {
      if (!isObject(object) || typeof object.name !== 'string' || !object.name.trim() ||
          /[\x00-\x1f\x7f]/.test(object.name) || names.has(object.name)) return null;
      names.set(object.name, { center: objectPoint(object.center), polygon: objectPolygon(object.polygon) });
    }
    if (status.current_object && !names.has(status.current_object)) return null;
    var excluded = new Set(excludedNames);
    for (var name of excluded) if (!names.has(name)) return null;
    var remaining = names.size - excluded.size;
    return Array.from(names, function (entry) {
      var name = entry[0];
      var row = { name: name, state: excluded.has(name) ? 'excluded' : name === status.current_object ? 'current' :
        remaining < 2 ? 'last' : 'available' };
      if (entry[1].center) row.center = entry[1].center;
      if (entry[1].polygon) row.polygon = entry[1].polygon;
      return row;
    });
  }

  function excludedObjectNames(value) {
    if (typeof value === 'string') {
      try { value = JSON.parse(value); } catch (error) { return null; }
    }
    if (!Array.isArray(value)) return null;
    for (var name of value) {
      if (typeof name !== 'string' || !name.trim() || /[\x00-\x1f\x7f]/.test(name)) return null;
    }
    return value;
  }

  function objectPoint(point) {
    if (!Array.isArray(point) || point.length !== 2 ||
        !Number.isFinite(point[0]) || !Number.isFinite(point[1]) ||
        Math.abs(point[0]) > 10000 || Math.abs(point[1]) > 10000) return null;
    return point;
  }

  function objectPolygon(polygon) {
    if (!Array.isArray(polygon) || polygon.length < 3 || polygon.length > 512) return null;
    for (var point of polygon) if (!objectPoint(point)) return null;
    return polygon;
  }

  function heater(status, currentKey, targetKey, maxKey, ceiling) {
    var current = within(status[currentKey], -50, 600);
    if (current === null) return null;
    var limit = within(status[maxKey], 1, ceiling);
    return {
      current: Math.round(current),
      target: within(status[targetKey], 0, ceiling) === null ? null : Math.round(number(status[targetKey])),
      max: limit === null ? ceiling : Math.round(limit)
    };
  }

  function job(status, state) {
    var name = baseName(status.printFileName);
    if (!name || state === 'idle' || state === 'unknown') return null;
    var running = state === 'printing' || state === 'paused' || state === 'preparing';
    var progress = within(status.printProgress, 0, 100);
    var layer = within(status.layer, 0, 10000000);
    var total = within(status.TotalLayer, 1, 10000000);
    return {
      name: name,
      progress: progress === null ? null : Math.round(progress),
      layer: layer === null ? null : Math.round(layer),
      totalLayers: total === null ? null : Math.round(total),
      elapsed: within(status.printJobTime, 1, 31536000),
      remaining: running ? within(status.printLeftTime, 1, 2592000) : null
    };
  }

  // The pairs in the file list describe the sliced job, in millimetres and grams.
  function filamentTotal(value) {
    var values = typeof value === 'string' ? value.split(',') : [value];
    if (!values.length || values.length > 64) return null;
    var total = 0;
    for (var item of values) {
      if (typeof item === 'string' && !/^\d+(?:\.\d+)?$/.test(item.trim())) return null;
      var amount = within(item, 0, 1e9);
      if (amount === null) return null;
      total += amount;
    }
    return total > 0 && total <= 1e9 ? total : null;
  }

  function plannedFilament(length, weight) {
    var mm = filamentTotal(length);
    var grams = filamentTotal(weight);
    return mm !== null && grams !== null ? { mm: mm, grams: grams } : null;
  }

  function fileFilamentPlan(status, list) {
    var filename = text(status.printFileName, 600).replace(/\\/g, '/');
    var name = baseName(filename);
    var reported = text(status.filePath, 600).replace(/\\/g, '/');
    var path = filename.includes('/') ? filename : (baseName(reported) === name ? reported : filename);
    var root = '/printer_data/gcodes/';
    var same = (list || []).filter(function (file) {
      if (path.charAt(0) === '/') return file.path === path;
      if (path.includes('/')) return file.path.split(root)[1] === path;
      return file.name === name;
    });
    return same.length === 1 ? same[0].filamentPlan || null : null;
  }

  function filamentJobKey(status) {
    var state = printerState(status);
    var name = text(status.printFileName, 600);
    return name && (state === 'printing' || state === 'paused' || state === 'finished' || state === 'failed' || state === 'cancelled')
      ? JSON.stringify([name, text(status.filePath, 600), status.printId || null, status.printStartTime || null]) : '';
  }

  function startsAnotherPrint(status, message) {
    function newValue(old, next) {
      return Boolean(old && next && old !== next);
    }
    function namedId(value) {
      var id = text(value, 120);
      return /^0+$/.test(id) ? '' : id;
    }
    var from = integer(status.state);
    var to = integer(message.state);
    var oldName = text(status.printFileName, 600).replace(/\\/g, '/');
    var nextName = text(message.printFileName, 600).replace(/\\/g, '/');
    var oldPath = text(status.filePath, 600).replace(/\\/g, '/');
    var nextPath = text(message.filePath, 600).replace(/\\/g, '/');
    return to === 0 || (to === 9 && from !== 9) ||
      ((to === 1 || to === 5) && (from === 0 || from === 2 || from === 3 || from === 4)) ||
      newValue(namedId(status.printId), namedId(message.printId)) ||
      newValue(number(status.printStartTime), number(message.printStartTime)) ||
      newValue(baseName(oldName), baseName(nextName)) ||
      (oldName.includes('/') && nextName.includes('/') && oldName !== nextName) ||
      (!oldName.includes('/') && oldPath.includes('/') && nextPath.includes('/') &&
       baseName(oldPath) === oldName && baseName(nextPath) === oldName && oldPath !== nextPath);
  }

  // K2 firmware writes a colour as "#" + one digit + "RRGGBB"; a K1C 2025 writes plain "#rrggbb".
  function color(value) {
    var match = /^#?[0-9a-f]?([0-9a-f]{6})$/i.exec(text(value, 12));
    return match ? '#' + match[1].toUpperCase() : null;
  }

  function slotTemperature(value) {
    var parsed = within(value, 0, NOZZLE_LIMIT + 1e-8);
    if (parsed === null) return null;
    var nearest = Math.round(parsed);
    if (Math.abs(parsed - (nearest + 1e-8)) < 1e-12) parsed = nearest;
    return parsed <= NOZZLE_LIMIT ? parsed : null;
  }

  function slot(material, id, activeRule) {
    var state = isObject(material) ? integer(material.state) : null;
    var entry = { id: id, present: false, material: '', name: '', vendor: '', color: null,
                  percent: null, active: null };
    if (state === null) return entry;
    var kind = text(material.type, 40);
    var vendor = text(material.vendor, 40);
    var shade = color(material.color);
    if (state !== 0) {
      entry.editStatus = integer(material.editStatus);
      entry.minTemp = slotTemperature(material.minTemp);
      entry.maxTemp = slotTemperature(material.maxTemp);
      entry.pressure = within(material.pressure, 0, 2);
    }
    // A slot the printer has filled in says something about its filament.
    entry.present = state !== 0 && Boolean(kind || vendor || shade);
    if (!entry.present) return entry;
    entry.material = kind;
    entry.vendor = vendor;
    entry.name = text(material.name, 60);
    entry.color = shade;
    entry.percent = within(material.percent, 0, 100);
    if (entry.percent !== null) entry.percent = Math.round(entry.percent);
    if (activeRule === 'selected') entry.active = integer(material.selected) === 1;
    else if (activeRule === 'state') entry.active = state === 1;
    return entry;
  }

  /*
   * The boxes of a boxsInfo answer. A CFS holds four slots and up to four are
   * chained; the printer's own spool holder is listed as a box of another type.
   * Which slot feeds: firmware that marks it writes "selected" on each slot.
   * Older K2 Plus firmware tells a feeding spool (state 1) from a loaded one
   * (state 2). Firmware that does neither leaves it unknown.
   */
  function boxes(boxsInfo) {
    var listed = isObject(boxsInfo) && Array.isArray(boxsInfo.materialBoxs)
      ? boxsInfo.materialBoxs.filter(isObject) : [];
    var materials = [];
    listed.forEach(function (box) {
      (Array.isArray(box.materials) ? box.materials : []).forEach(function (material) {
        if (isObject(material)) materials.push(material);
      });
    });
    var activeRule = null;
    if (materials.some(function (m) { return 'selected' in m; })) activeRule = 'selected';
    else if (materials.some(function (m) { return integer(m.state) === 2; })) activeRule = 'state';

    var result = [];
    var cfsNumber = 0;
    var externalSeen = false;
    listed.forEach(function (box) {
      var kind = integer(box.type);
      var byId = {};
      (Array.isArray(box.materials) ? box.materials : []).forEach(function (material) {
        var id = isObject(material) ? integer(material.id) : null;
        if (id !== null) byId[id] = material;
      });
      if (kind === 1) {
        if (externalSeen) return;
        externalSeen = true;
        var external = slot(byId[0], 0, activeRule);
        // An empty spool holder is not worth a line on the screen.
        if (external.present || external.editStatus === 2) {
          result.push({ kind: 'external', number: 0, boxId: integer(box.id), slots: [external] });
        }
      } else if (kind === 0) {
        // A CFS that is listed and not connected has no slots to show.
        if (integer(box.state) !== 1 || cfsNumber >= MAX_CFS) return;
        cfsNumber += 1;
        var slots = [];
        for (var id = 0; id < SLOTS_PER_CFS; id += 1) slots.push(slot(byId[id], id, activeRule));
        result.push({
          kind: 'cfs',
          number: cfsNumber,
          boxId: integer(box.id),
          temperature: within(box.temp, -20, 120),
          humidity: within(box.humidity, 0, 100),
          slots: slots
        });
      }
    });
    return result;
  }

  function materialSlot(status, boxId, slotId) {
    var box = boxes(status.boxsInfo).find(function (item) { return item.boxId === boxId; });
    return box && box.slots.find(function (item) { return item.id === slotId; });
  }

  function feedStateAllowsMotion(status) {
    // Creality Print 9c930d8 allows both actions in these four LAN states.
    return !Object.prototype.hasOwnProperty.call(status, 'feedState') || [0, 3, 14, 100].includes(status.feedState);
  }

  function rfidReplyCode(message) {
    var result = message && message.cmd === 'refreshBox' && message.result;
    return isObject(result) && Number.isSafeInteger(result.code) ? result.code : null;
  }

  function rfidPreloading(status) {
    return status.refreshBox === -1 || status.refreshBox === '-1';
  }

  function hasRfidSpoolList(message) {
    var info = message && message.boxsInfo;
    return isObject(info) && Array.isArray(info.materialBoxs) && info.materialBoxs.every(function (box) {
      return isObject(box) && 'id' in box && 'type' in box && (!('materials' in box) ||
        Array.isArray(box.materials) && box.materials.every(isObject));
    });
  }

  function rfidStatusBlock(status, canMove) {
    if (rfidPreloading(status)) return 'rfid_preloading';
    if (!canMove || !feedStateAllowsMotion(status) || [1, '1', true].includes(status.materialStatus)) return 'rfid_busy';
    var listed = status.boxsInfo && status.boxsInfo.materialBoxs;
    if (status.materialDetector1 === 0 || status.materialDetector1 === '0' ||
        Array.isArray(listed) && listed.some(function (box) {
          return isObject(box) && [0, 1, '0', '1'].includes(box.type) && Array.isArray(box.materials) && box.materials.some(function (slot) {
            return isObject(slot) && [1, '1', true].includes(slot.selected);
          });
        })) return 'rfid_occupied';
    return '';
  }

  function materialEditReason(status, boxId, slotId) {
    if ([0, 2, 3, 4].indexOf(integer(status.state)) === -1) return 'slot_edit_busy';
    if (rfidPreloading(status)) return 'rfid_preloading';
    if ('feedState' in status && [0, 3, 14].indexOf(integer(status.feedState)) === -1) return 'slot_edit_busy';
    var slot = materialSlot(status, boxId, slotId);
    if (!slot || !Number.isInteger(boxId) || boxId < 0 || boxId > MAX_CFS) return 'slot_edit_unavailable';
    if (slot.editStatus === 0) return 'slot_edit_locked';
    if (slot.editStatus !== 1 && slot.editStatus !== 2) return 'slot_edit_unavailable';
    return '';
  }

  var MATERIAL_FIELDS = { vendor: 'vendor', type: 'material', name: 'name', color: 'color',
                          minTemp: 'minTemp', maxTemp: 'maxTemp', pressure: 'pressure' };

  function materialFieldEquals(slot, key, value) {
    var reported = slot[MATERIAL_FIELDS[key]];
    if (key === 'color') return reported === (value ? color(value) : null);
    if (key === 'pressure') return value === reported ||
      (value !== null && reported !== null && Math.abs(value - reported) < 0.000001);
    return reported === value;
  }

  function materialPatch(slot, input, status) {
    var colorValue = String(input.color).trim();
    var values = { vendor: input.vendor.trim(), type: input.type.trim(), name: input.name.trim(),
                   color: colorValue ? color(colorValue) : null,
                   minTemp: number(input.minTemp), maxTemp: number(input.maxTemp), pressure: number(input.pressure) };
    var limit = reportedLimit(status, 'maxNozzleTemp', NOZZLE_LIMIT);
    function invalidTemperature(key) {
      var value = values[key];
      return input[key].trim() && (value === null || (value !== slot[key] &&
        (!Number.isInteger(value) || value < 0 || value > limit)));
    }
    if ((colorValue && !/^#?[0-9a-f]{6}$/i.test(colorValue)) ||
        (slot.color && !values.color) || (slot.minTemp !== null && values.minTemp === null) ||
        (slot.maxTemp !== null && values.maxTemp === null) || (slot.pressure !== null && values.pressure === null) ||
        (values.type !== slot.material && !/^[a-z0-9][a-z0-9_. +\-]{0,39}$/i.test(values.type)) ||
        /[\x00-\x1f\x7f]/.test(values.vendor + values.name) || values.vendor.length > 40 || values.name.length > 60 ||
        invalidTemperature('minTemp') || invalidTemperature('maxTemp') ||
        (values.minTemp !== null && values.maxTemp !== null && values.minTemp > values.maxTemp) ||
        (input.pressure.trim() && (values.pressure === null || values.pressure < 0 || values.pressure > 2))) return null;
    var patch = {};
    Object.keys(values).forEach(function (key) {
      if (values[key] !== null && !materialFieldEquals(slot, key, values[key])) patch[key] = values[key];
    });
    if (patch.color) patch.color = patch.color.toLowerCase();
    return patch;
  }

  function rawMaterialBox(status, boxId) {
    if (!Array.isArray(status.boxsInfo && status.boxsInfo.materialBoxs)) return null;
    return status.boxsInfo.materialBoxs.find(function (item) { return isObject(item) && integer(item.id) === boxId; });
  }

  function rawMaterialSlot(status, boxId, slotId) {
    var box = rawMaterialBox(status, boxId);
    return box && Array.isArray(box.materials) && box.materials.find(function (item) {
      return isObject(item) && integer(item.id) === slotId;
    });
  }

  function feedSlotIdentity(status, boxId, slotId) {
    var current = materialSlot(status, boxId, slotId);
    var raw = rawMaterialSlot(status, boxId, slotId);
    if (!current || !current.present || !raw) return null;
    return JSON.stringify([text(raw.rfid, 120), current.material, current.vendor, current.name, current.color]);
  }

  function externalFeedBlock(status, boxId, slotId, load) {
    var box = rawMaterialBox(status, boxId);
    if (!box || (box.type !== 1 && box.type !== '1')) return '';
    if (status.materialDetector1 === 1 || status.materialDetector1 === '1') return load ? 'feed_rack_insert' : 'feed_rack_no_filament';
    var raw = rawMaterialSlot(status, boxId, slotId);
    return raw && raw.type === '' ? 'feed_rack_set_type' : '';
  }

  function rfidSlotIdentity(status, boxId, slotId) {
    if (!Number.isInteger(boxId) || boxId < 0 || boxId > MAX_CFS ||
        !Number.isInteger(slotId) || slotId < 0 || slotId >= SLOTS_PER_CFS) return null;
    var listed = status.boxsInfo && status.boxsInfo.materialBoxs;
    if (!Array.isArray(listed)) return null;
    var box = listed.find(function (item) { return isObject(item) && item.id === boxId; });
    if (!box || box.type !== 0 || box.state !== 1 || !Array.isArray(box.materials)) return null;
    var raw = box.materials.find(function (item) { return isObject(item) && item.id === slotId; });
    if (!raw || !Number.isInteger(raw.state) || raw.state < 1 || raw.state > 255) return null;
    return JSON.stringify([raw.rfid, raw.type, raw.vendor, raw.name, raw.color]);
  }

  // The saved Device page has no Python bridge. Use the same full LAN record
  // as the bridge sends and copy the profile ID from the live slot only.
  function materialWriteRequest(boxId, slotId, patch, status) {
    if (materialEditReason(status, boxId, slotId)) return null;
    var slot = rawMaterialSlot(status, boxId, slotId);
    if (!slot || integer(slot.state) < 1) return null;
    var record = { boxId: boxId, id: slotId, rfid: slot.rfid };
    Object.keys(MATERIAL_FIELDS).forEach(function (key) {
      record[key] = Object.prototype.hasOwnProperty.call(patch, key) ? patch[key] : slot[key];
    });
    if (['rfid', 'type', 'vendor', 'name', 'color'].some(function (key) {
      return typeof record[key] !== 'string' || record[key].length > 120 || /[\x00-\x1f\x7f]/.test(record[key]);
    })) return null;
    if (record.color) {
      var shade = color(record.color);
      if (!shade) return null;
      record.color = '#0' + shade.slice(1).toLowerCase();
    }
    if (['minTemp', 'maxTemp', 'pressure'].some(function (key) { return typeof record[key] !== 'number'; })) return null;
    var low = slotTemperature(record.minTemp);
    var high = slotTemperature(record.maxTemp);
    if (low === null || high === null || low > high || within(record.pressure, 0, 2) === null) return null;
    record.minTemp = Number.isInteger(low) ? low + 1e-8 : low;
    record.maxTemp = Number.isInteger(high) ? high + 1e-8 : high;
    return { method: 'set', params: { modifyMaterial: record } };
  }

  /*
   * The G-code files of a reqGcodeFile answer, or null when the message is not
   * one. K2-family firmware answers retGcodeFileInfo2, a list of files with
   * their path. K1-family firmware answers retGcodeFileInfo, whose fileInfo
   * holds "folder:name:size:..." entries separated by ";".
   */
  function files(message) {
    if (!isObject(message)) return null;
    var found = [];
    if (Array.isArray(message.retGcodeFileInfo2)) {
      message.retGcodeFileInfo2.forEach(function (file) {
        var path = isObject(file) ? text(file.path, 600) : '';
        if (!startable(path)) return;
        var size = within(file.file_size, 0, 1e12);
        if (size === null) size = within(file.size, 0, 1e12);
        var entry = { name: baseName(path), path: path, size: size };
        var created = within(file.create_time ?? file.file_create_time ?? file.time ?? file.timestamp, 1, Number.MAX_SAFE_INTEGER);
        if (created !== null) entry.created = created;
        var thumbnail = picturePath(file.thumbnail, 'humbnail');
        var preview = picturePath(file.preview, 'defData');
        if (thumbnail) entry.thumbnail = thumbnail;
        if (preview) entry.preview = preview;
        var filament = plannedFilament(file.materialUsed, file.filamentWeight) || plannedFilament(file.consumables, file.filamentWeight);
        if (filament) entry.filamentPlan = filament;
        found.push(entry);
      });
    } else if (isObject(message.retGcodeFileInfo) && typeof message.retGcodeFileInfo.fileInfo === 'string') {
      // An entry starts with its folder, an absolute path. A piece that does not is the
      // rest of a name that holds ";".
      var entries = [];
      message.retGcodeFileInfo.fileInfo.split(';').forEach(function (piece, index, pieces) {
        if (!piece && index === pieces.length - 1) return;
        if (piece.charAt(0) === '/' || !entries.length) entries.push(piece);
        else entries[entries.length - 1] += ';' + piece;
      });
      entries.forEach(function (entry) {
        // folder : name : size : ... - the name is what stands before the first ":<digits>:".
        var match = /^(\/[^:]*):(.*?):(\d+)(?::(.*))?$/.exec(entry) || /^(\/[^:]*):(.+)$/.exec(entry);
        if (!match) return;
        var path = match[1] + '/' + match[2];
        if (!startable(path)) return;
        var file = { name: match[2], path: path, size: match[3] === undefined ? null : within(match[3], 0, 1e12) };
        var fields = (match[4] || '').split(':');
        var created = within(fields[1], 1, Number.MAX_SAFE_INTEGER);
        if (created !== null) file.created = created;
        var thumbnail = picturePath(fields[3], 'humbnail');
        if (thumbnail) file.thumbnail = thumbnail;
        found.push(file);
      });
    } else {
      return null;
    }
    found.sort(function (a, b) { return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1; });
    return found;
  }

  // The same rule the plugin applies before it writes a start request.
  function startable(path) {
    return /^\/[^\u0000-\u001f\u007f"\\]{1,480}\.gcode$/i.test(path) &&
      path.indexOf('/printer_data/gcodes/') !== -1 && path.split('/').indexOf('..') === -1;
  }

  // "video" says the camera is on: the same K1C had its camera page on port 8000 with
  // video 1 and nothing listening there with video 0.
  // Firmware that lists "videoInfo.videoEncryption" (seen on a K2 Pro, 2026-11) answers
  // the local camera request but sends no video: Creality keeps that camera for
  // Creality Print and Creality Cloud.
  function camera(status) {
    if (integer(status.video) !== 1) return null;
    if (Array.isArray(status.features) && status.features.indexOf('videoInfo.videoEncryption') !== -1) return 'encrypted';
    return integer(status.webrtcSupport) === 1 ? 'webrtc' : 'mjpeg';
  }

  function fault(status) {
    var err = status.err;
    var code = isObject(err) ? integer(err.errcode) : null;
    if (!code) return null;
    var key = typeof err.key === 'string' ? err.key.trim().toUpperCase() : err.key;
    return { code: code, key: typeof key === 'string' && /^[A-Z]{2}\d{4}$/.test(key) ? key : integer(key) };
  }

  // Creality documents the digits as the error number and the prefix as the
  // affected module. LAN status can contain just the error number in err.key.
  function faultLabels(strings) {
    var labels = Object.create(null);
    Object.keys(strings).forEach(function (key) {
      var match = /^fault_message_(([a-z]{2})\d{4}|[1-9]\d{0,3})$/.exec(key);
      if (!match) return;
      labels[match[1].toUpperCase()] = match[1];
      var number = Number(match[2] ? match[1].slice(2) : match[1]);
      // A bare code can have a less specific meaning on older firmware.
      if (!match[2] || !labels[number]) labels[number] = match[1];
    });
    return labels;
  }

  // "X:147 Y:25 Z:01" - a K1C writes its position and its homed axes ("X:1 Y:1 Z:1") this way.
  function axes(value, read) {
    var found = {};
    text(value, 80).split(/\s+/).forEach(function (part) {
      var match = /^([XYZ]):(-?\d+(?:\.\d+)?)$/i.exec(part);
      if (match) found[match[1].toLowerCase()] = read(match[2]);
    });
    return 'x' in found && 'y' in found && 'z' in found ? found : null;
  }

  // The three fans a Creality reports, each with its switch and its speed.
  var FANS = [
    { id: 'model', on: 'fan', percent: 'modelFanPct', index: 0 },
    { id: 'case', on: 'fanCase', percent: 'caseFanPct', index: 1 },
    { id: 'auxiliary', on: 'fanAuxiliary', percent: 'auxiliaryFanPct', index: 2 }
  ];

  /* Everything the screen shows, from the merged status. */
  function view(status, fileList, gcodeFilamentPlan) {
    status = isObject(status) ? status : {};
    var state = printerState(status);
    var light = integer(status.lightSw);
    var cfsConnect = integer(status.cfsConnect);
    var fans = FANS.map(function (fan) {
      var percent = within(status[fan.percent], 0, 100);
      var on = integer(status[fan.on]);
      if (percent === null && on !== 0 && on !== 1) return null;
      return { id: fan.id, percent: percent === null ? 0 : Math.round(percent),
               on: on === 0 || on === 1 ? on === 1 : (percent || 0) > 0 };
    }).filter(Boolean);
    var busy = state === 'printing' || state === 'paused' || state === 'preparing';
    var canMove = state !== 'unknown' && !busy;
    var chamber = within(status.boxTemp, -50, 150);
    var selfTest = integer(status.enableSelfTest);
    var length = within(status.usedMaterialLength, 0, 1e9);
    var plan = fileFilamentPlan(status, fileList) || gcodeFilamentPlan;
    return {
      known: Object.keys(status).length > 0,
      model: modelName(status),
      hostname: text(status.hostname, 60),
      state: state,
      job: job(status, state),
      nozzle: heater(status, 'nozzleTemp', 'targetNozzleTemp', 'maxNozzleTemp', NOZZLE_LIMIT),
      bed: heater(status, 'bedTemp0', 'targetBedTemp0', 'maxBedTemp', BED_LIMIT),
      chamber: chamber === null ? null : { current: Math.round(chamber) },
      light: light === 0 || light === 1 ? light === 1 : null,
      fans: fans,
      speed: within(status.curFeedratePct, 1, 1000),
      flow: within(status.curFlowratePct, 1, 1000),
      position: axes(status.curPosition, Number),
      homed: axes(status.autohome, function (value) { return Number(value) === 1; }),
      filamentUsed: length,
      filamentUsedGrams: length !== null && plan ? within(length * plan.grams / plan.mm, 0, 1e9) : null,
      canMove: canMove,
      canFeed: canMove && feedStateAllowsMotion(status) && !rfidPreloading(status),
      rfidBlock: rfidStatusBlock(status, canMove),
      rfidPreloading: rfidPreloading(status),
      camera: camera(status),
      cfsConnected: cfsConnect === 0 || cfsConnect === 1 ? cfsConnect === 1 : null,
      boxes: boxes(status.boxsInfo),
      fault: fault(status),
      // The printer's own setting for a calibration run before a print, when it reports one.
      selfTest: selfTest === 0 || selfTest === 1 ? selfTest : null,
      canPause: state === 'printing',
      canResume: state === 'paused',
      hasActiveJob: Boolean(activePrintIdentity(status)),
      canExclude: exclusionJobKey(status) !== null,
      canStop: state === 'printing' || state === 'paused' || state === 'preparing',
      canStart: state === 'idle' || state === 'finished' || state === 'failed' || state === 'cancelled'
    };
  }

  /*
   * The name a file gets on the printer, or null for a file it cannot print.
   * OrcaSlicer replaces spaces the same way before it uploads.
   */
  function uploadName(fileName) {
    var name = baseName(fileName).replace(/ /g, '_');
    if (!/\.gcode$/i.test(name) || name.length > 180) return null;
    return /^[^\u0000-\u001f\u007f"\\\/:*?<>|]+$/.test(name) ? name : null;
  }

  /*
   * Past prints, from a reqHistory answer: historyList entries with id, filename,
   * starttime, usagetime, size (bytes) and printfinish, as Creality Print reads them.
   */
  function historyId(value) {
    if (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0) return value;
    return typeof value === 'string' && /^[0-9]{1,16}$/.test(value) && Number.isSafeInteger(Number(value)) ? value : null;
  }

  function history(message) {
    if (!isObject(message) || !Array.isArray(message.historyList)) return null;
    return message.historyList.filter(isObject).map(function (entry) {
      var finish = integer(entry.printfinish);
      return {
        id: historyId(entry.id),
        name: baseName(entry.filename),
        path: text(entry.filename, 600),
        started: within(entry.starttime, 1, 1e11),
        duration: within(entry.usagetime, 0, 31536000),
        size: within(entry.size, 0, Number.MAX_SAFE_INTEGER),
        result: finish === 1 ? 'finished' : finish === 0 ? 'failed' : 'unknown',
        filament: within(entry.usagematerial, 0, 1e9)
      };
    }).filter(function (entry) { return entry.name; }).sort(function (a, b) {
      return (b.started || 0) - (a.started || 0);
    });
  }

  function completeHistory(message, entries) {
    if (!entries || !isObject(message) || !Array.isArray(message.historyList) ||
        entries.length !== message.historyList.length) return false;
    var ids = new Set();
    return entries.every(function (entry) {
      var id = Number(entry.id);
      if (entry.id === null || ids.has(id)) return false;
      ids.add(id);
      return true;
    });
  }

  function historyRemovalConfirmed(before, after, deletedId) {
    var deleted = Number(deletedId);
    var present = new Set(after.map(function (entry) { return Number(entry.id); }));
    return !present.has(deleted) && before.every(function (entry) {
      var id = Number(entry.id);
      return id === deleted || present.has(id);
    });
  }

  function selectHistory(entries, query, result, order) {
    var needle = query.trim().toLocaleLowerCase();
    var field = order === 'longest' ? 'duration' : order === 'largest' ? 'size' : 'started';
    return entries.filter(function (entry) {
      return (result === 'all' || entry.result === result) && entry.name.toLocaleLowerCase().indexOf(needle) !== -1;
    }).sort(function (a, b) {
      if (a[field] === null || b[field] === null) {
        if (a[field] !== b[field]) return a[field] === null ? 1 : -1;
      } else if (a[field] !== b[field]) {
        return order === 'oldest' ? a[field] - b[field] : b[field] - a[field];
      }
      return (b.started || 0) - (a.started || 0);
    });
  }

  /*
   * Timelapse videos, from a reqElapseVideoList answer. Creality Print names an
   * entry by the print's file; the video is fetched from /downloads/video/.
   * Not yet seen from a real printer.
   */
  function timelapses(message) {
    if (!isObject(message) || !Array.isArray(message.elapseVideoList)) return null;
    return message.elapseVideoList.filter(isObject).map(function (entry) {
      var file = text(typeof entry.video === 'string' ? entry.video : typeof entry.file === 'string' ? entry.file : '', 300);
      var videoPath = file.replace(/\\/g, '/');
      if (!videoPath || /[\u0000-\u001f\u007f]/.test(videoPath) || videoPath.split('/').some(function (part) {
        return !part || part === '.' || part === '..';
      })) videoPath = '';
      return {
        id: text(String(entry.id === undefined ? file : entry.id), 80),
        name: baseName(entry.name) || baseName(file),
        file: baseName(file),
        videoPath: videoPath,
        started: within(entry.starttime, 1, 1e11)
      };
    }).filter(function (entry) { return entry.name; });
  }

  // Where the printer keeps the picture of a sliced file, and of the print it runs.
  function picturePath(value, directory) {
    if (typeof value !== 'string' || !value || value.length > 600) return '';
    var parts = value.split('/');
    if (parts[0] === '') parts.shift();
    if (!parts.length || (parts[0] !== 'downloads' && parts.length > 1 && value.charAt(0) !== '/')) return '';
    try {
      parts = parts.map(decodeURIComponent);
    } catch (error) {
      return '';
    }
    if (parts.some(function (part) {
      return !part || part === '.' || part === '..' || /[\x00-\x1f\x7f\\\/:%?#]/.test(part);
    })) return '';
    if (!/\.(?:png|jpe?g|webp)$/i.test(parts[parts.length - 1])) return '';
    if (parts[0] === 'downloads') {
      if (parts.length < 3 || !['humbnail', 'thumbnail', 'defData', 'original'].includes(parts[1])) return '';
      return '/' + parts.map(encodeURIComponent).join('/');
    }
    // Older firmware can return the local filesystem path instead of the download route.
    if (parts.length > 1 && !['humbnail', 'thumbnail', 'defData', 'original'].includes(parts[parts.length - 2])) return '';
    return '/downloads/' + directory + '/' + encodeURIComponent(parts[parts.length - 1]);
  }

  function thumbnailPath(path) {
    var name = baseName(path).replace(/\.gcode$/i, '');
    return name ? '/downloads/humbnail/' + encodeURIComponent(name) + '.png' : '';
  }
  var CURRENT_PICTURE = '/downloads/original/current_print_image.png';

  function picturePaths(file) {
    if (!file) return [];
    return Array.from(new Set([file.thumbnail, file.preview, thumbnailPath(file.path || file.name)].filter(Boolean)));
  }

  function temperatureSample(status, at) {
    return {
      at: at,
      nozzle: within(status.nozzleTemp, -50, 600),
      nozzleTarget: within(status.targetNozzleTemp, 1, NOZZLE_LIMIT),
      bed: within(status.bedTemp0, -50, 600),
      bedTarget: within(status.targetBedTemp0, 1, BED_LIMIT),
      chamber: within(status.boxTemp, -50, 150)
    };
  }

  function temperatureRange(samples, key) {
    var values = samples.map(function (sample) { return sample[key]; }).filter(Number.isFinite);
    return values.length ? [Math.min.apply(null, values) - 10, Math.max.apply(null, values) + 10] : null;
  }

  function findFile(list, name) {
    for (var i = 0; i < (list || []).length; i += 1) if (list[i].name === name) return list[i];
    return null;
  }

  function fileStillListed(list, selected) {
    if (!list) return false;
    var matches = list.filter(function (file) { return file.path === selected.path; });
    return matches.length === 1 && matches[0].size === selected.size && matches[0].created === selected.created;
  }

  function listedUpload(files, name, size, before, readable) {
    var matches = files.filter(function (file) { return file.name === name; });
    if (matches.length !== 1 || matches[0].size !== size) return null;
    if (readable) return matches[0];
    if (!before) return null;
    var previous = before.filter(function (file) { return file.name === name; });
    return !previous.length || (previous.length === 1 && previous[0].size !== null && previous[0].size !== size)
      ? matches[0] : null;
  }

  /*
   * Printing through the CFS, the way OrcaSlicer does it (PrintHostDialogs.cpp and
   * CrealityPrint.cpp, 808dd7df). The G-code's filaments are the slicer's filament
   * list; the slicer writes the same list into the file as comments, which is where
   * the screen reads it from. The printer is told, for each filament of the file, the
   * slot to take it from, and then to start.
   */
  var MAX_FILAMENTS = 16;

  // The filaments a sliced file names in its settings comments, or null when it names none.
  function gcodeFilaments(gcode) {
    function setting(key) {
      var match = new RegExp('^;\\s*' + key + '\\s*=\\s*(.+)$', 'm').exec(String(gcode || ''));
      return match ? match[1].trim().split(';').map(function (part) {
        return part.trim().replace(/^"|"$/g, '');
      }) : null;
    }
    var colors = setting('filament_colour');
    if (!colors || !colors.length || colors.length > MAX_FILAMENTS) return null;
    var types = setting('filament_type');
    if (!types || types.length !== colors.length) return null;
    var list = [];
    for (var i = 0; i < colors.length; i += 1) {
      var shade = color(colors[i]);
      if (!shade || !/^[^\x00-\x1f\x7f"\\]{1,40}$/.test(types[i])) return null;
      list.push({ index: i, type: types[i], color: shade });
    }
    return list;
  }

  // The loaded CFS slots a filament can be taken from, in the printer's order.
  function cfsSlots(boxList) {
    var slots = [];
    (boxList || []).forEach(function (box) {
      if (box.kind !== 'cfs' || box.boxId === null) return;
      box.slots.forEach(function (entry) {
        if (!entry.present || !entry.color) return;
        slots.push({
          key: box.boxId + ':' + entry.id,
          boxId: box.boxId,
          boxNumber: box.number,
          id: entry.id,
          letter: String.fromCharCode(65 + entry.id),
          type: entry.material,
          name: entry.name,
          color: entry.color
        });
      });
    });
    return slots;
  }

  function colorDistance(a, b) {
    var total = 0;
    for (var i = 1; i < 7; i += 2) {
      var part = parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16);
      total += part * part;
    }
    return total;
  }

  /*
   * The slot offered first for a filament of the file: the same material in the same
   * colour, then the same material in the nearest colour, then the slot in the
   * filament's own place. OrcaSlicer's order, with "nearest" added to its second step.
   */
  function defaultSlot(filament, slots) {
    if (!slots.length) return null;
    var wanted = filament.type.toUpperCase();
    var sameType = slots.filter(function (entry) { return wanted && entry.type.toUpperCase() === wanted; });
    if (!sameType.length) return slots[Math.min(filament.index, slots.length - 1)];
    return sameType.reduce(function (best, entry) {
      return colorDistance(entry.color, filament.color) < colorDistance(best.color, filament.color) ? entry : best;
    });
  }

  /*
   * The G-code console lets through a short list of commands, one per line, each
   * with its letters and ranges. Moving, homing, waiting heaters and the motors wait
   * until no print runs; heater targets, fans, speed and flow work during a print,
   * as the panels do. Heating stops at the limit the printer reports, else at the
   * plugin's own. The plugin checks every line again by the same rules
   * (creality_connect_driver.py); fixtures/console_commands.json holds the cases
   * both are tested against.
   */
  var CONSOLE_LINE_LIMIT = 96;
  var CONSOLE_NUMBER = /^-?\d{1,5}(\.\d{1,3})?$/;
  var BUSY_STATES = [1, 5, 9];
  var MOVE_LETTERS = { X: [-500, 500], Y: [-500, 500], Z: [-500, 500], E: [-100, 100], F: [1, 12000] };
  var CONSOLE_RULES = {
    G0: { params: MOVE_LETTERS, oneOf: 'XYZE', idle: true },
    G1: { params: MOVE_LETTERS, oneOf: 'XYZE', idle: true },
    G28: { flags: 'XYZ', idle: true },
    G90: { idle: true },
    G91: { idle: true },
    M82: { idle: true },
    M83: { idle: true },
    M84: { idle: true },
    M18: { idle: true },
    M104: { params: { S: 'nozzle', T: [0, 0, true] }, required: 'S' },
    M109: { params: { S: 'nozzle', T: [0, 0, true] }, required: 'S', idle: true },
    M140: { params: { S: 'bed' }, required: 'S' },
    M190: { params: { S: 'bed' }, required: 'S', idle: true },
    M106: { params: { P: [0, 2, true], S: [0, 255] }, required: 'S' },
    M107: { params: { P: [0, 2, true] } },
    M220: { params: { S: [10, 300] }, required: 'S' },
    M221: { params: { S: [50, 150] }, required: 'S' }
  };
  var CONSOLE_COMMANDS = Object.keys(CONSOLE_RULES);

  function reportedLimit(status, key, ceiling) {
    var limit = integer(status && status[key]);
    return limit !== null && limit >= 1 && limit <= ceiling ? limit : ceiling;
  }

  // { command: the line to send } or { refused: why }.
  function consoleCommand(line, status) {
    if (typeof line !== 'string') return { refused: 'bad_value' };
    var trimmed = line.trim();
    if (!trimmed) return { refused: 'empty' };
    if (/[;\r\n]/.test(trimmed)) return { refused: 'one_command' };
    if (trimmed.length > CONSOLE_LINE_LIMIT) return { refused: 'bad_value' };
    var words = trimmed.toUpperCase().split(/\s+/);
    var rule = Object.prototype.hasOwnProperty.call(CONSOLE_RULES, words[0]) ? CONSOLE_RULES[words[0]] : null;
    if (!rule) return { refused: 'not_allowed' };
    var limits = {
      nozzle: reportedLimit(status, 'maxNozzleTemp', NOZZLE_LIMIT),
      bed: reportedLimit(status, 'maxBedTemp', BED_LIMIT)
    };
    var seen = '';
    for (var index = 1; index < words.length; index += 1) {
      var letter = words[index].charAt(0);
      var value = words[index].slice(1);
      if (seen.indexOf(letter) >= 0) return { refused: 'bad_value' };
      seen += letter;
      if (value === '' && (rule.flags || '').indexOf(letter) >= 0) continue;
      var range = rule.params && Object.prototype.hasOwnProperty.call(rule.params, letter) ? rule.params[letter] : null;
      if (!range || !CONSOLE_NUMBER.test(value)) return { refused: 'bad_value' };
      var amount = Number(value);
      if (typeof range === 'string') {
        if (amount < 0) return { refused: 'bad_value' };
        if (amount > limits[range]) return { refused: 'too_hot' };
        continue;
      }
      if ((range[2] && Math.floor(amount) !== amount) || amount < range[0] || amount > range[1]) return { refused: 'bad_value' };
    }
    if (rule.required && seen.indexOf(rule.required) < 0) return { refused: 'bad_value' };
    if (rule.oneOf && !seen.split('').some(function (letter) { return rule.oneOf.indexOf(letter) >= 0; })) return { refused: 'bad_value' };
    if (rule.idle && status && BUSY_STATES.indexOf(integer(status.state)) >= 0) return { refused: 'busy' };
    return { command: words.join(' ') };
  }

  var MOVE_STEPS = [0.1, 1, 10, 25, 50, 100];

  var requests = {
    slots: function () { return { method: 'get', params: { boxsInfo: 1 } }; },
    editMaterial: function (boxId, slotId, patch) {
      var fields = { boxId: boxId, id: slotId };
      Object.keys(MATERIAL_FIELDS).forEach(function (key) {
        if (Object.prototype.hasOwnProperty.call(patch, key)) fields[key] = patch[key];
      });
      return { method: 'set', params: { modifyMaterial: fields } };
    },
    printObjects: function () { return { method: 'get', params: { reqPrintObjects: 1 } }; },
    excludeObject: function (name) { return { method: 'set', params: { excludeObjects: [name] } }; },
    files: function () { return { method: 'get', params: { reqGcodeFile: 1 } }; },
    history: function () { return { method: 'get', params: { reqHistory: 1 } }; },
    filamentCatalog: function () { return { method: 'get', params: { reqMaterials: 1 } }; },
    deleteHistory: function (id) { return { method: 'set', params: { deleteHistory: [id] } }; },
    timelapses: function () { return { method: 'get', params: { reqElapseVideoList: 1 } }; },
    // A relative move of one axis; Creality Print moves X and Y at 3000 mm/min and Z at 600.
    move: function (axis, distance) {
      var name = String(axis).toUpperCase();
      var amount = Math.round(Number(distance) * 10) / 10;
      return { method: 'set', params: { setPosition: name + amount + (name === 'Z' ? ' F600' : ' F3000') } };
    },
    home: function (axes) { return { method: 'set', params: { autohome: axes === 'z' ? 'Z' : 'X Y' } }; },
    fanSwitch: function (id, on) {
      var fan = FANS.filter(function (entry) { return entry.id === id; })[0];
      var params = {};
      params[fan.on] = on ? 1 : 0;
      return { method: 'set', params: params };
    },
    // Fan speed goes as M106 to the fan's Klipper index: P0 model, P2 auxiliary, P1 case.
    fanSpeed: function (id, percent) {
      var index = { model: 0, auxiliary: 2, 'case': 1 }[id];
      return { method: 'set', params: { gcodeCmd: 'M106 P' + index + ' S' + Math.round(255 * percent / 100) } };
    },
    speed: function (percent) { return { method: 'set', params: { setFeedratePct: Math.round(percent) } }; },
    feed: function (boxId, slotId, load) {
      return { method: 'set', params: { feedInOrOut: { boxId: boxId, materialId: slotId, isFeed: load ? 1 : 0 } } };
    },
    refreshRfid: function (boxId, slotId) {
      return { method: 'set', params: { refreshBox: { boxId: boxId, materialId: slotId } } };
    },
    deleteFile: function (path) { return { method: 'set', params: { opGcodeFile: 'deleteprt:' + path } }; },
    // A line of the console, already checked by consoleCommand.
    gcode: function (command) { return { method: 'set', params: { gcodeCmd: command } }; },
    pause: function () { return { method: 'set', params: { pause: 1 } }; },
    resume: function () { return { method: 'set', params: { pause: 0 } }; },
    stop: function () { return { method: 'set', params: { stop: 1 } }; },
    light: function (on) { return { method: 'set', params: { lightSw: on ? 1 : 0 } }; },
    nozzle: function (target) { return { method: 'set', params: { nozzleTempControl: target } }; },
    bed: function (target) { return { method: 'set', params: { bedTempControl: { num: 0, val: target } } }; },
    // The source filament is identified in banks of four. Its chosen slot gives
    // the physical box and position, while type and colour belong to the job.
    colorMatch: function (path, filaments, chosen) {
      return { method: 'set', params: { colorMatch: {
        path: path,
        list: chosen.map(function (entry, index) {
          var filament = filaments[index];
          return { id: 'T' + (Math.floor(filament.index / 4) + 1) + String.fromCharCode(65 + filament.index % 4),
                   type: filament.type, color: filament.color.toLowerCase(), boxId: entry.boxId, materialId: entry.id };
        })
      } } };
    },
    multiColorPrint: function (path, selfTest) {
      return { method: 'set', params: { multiColorPrint: { gcode: path, enableSelfTest: selfTest ? 1 : 0 } } };
    },
    // selfTest repeats the printer's own setting, as OrcaSlicer states it with a start.
    start: function (path, selfTest) {
      var params = { opGcodeFile: 'printprt:' + path };
      if (selfTest === 0 || selfTest === 1) params.enableSelfTest = selfTest;
      return { method: 'set', params: params };
    }
  };

  return {
    mergeStatus: mergeStatus,
    activePrintJobKey: activePrintJobKey,
    exclusionJobKey: exclusionJobKey,
    exclusionOptions: exclusionOptions,
    view: view,
    fileFilamentPlan: fileFilamentPlan,
    filamentJobKey: filamentJobKey,
    plannedFilament: plannedFilament,
    files: files,
    boxes: boxes,
    materialEditReason: materialEditReason,
    materialSlot: materialSlot,
    filamentCatalog: filamentCatalog,
    feedSlotIdentity: feedSlotIdentity,
    externalFeedBlock: externalFeedBlock,
    feedStateAllowsMotion: feedStateAllowsMotion,
    rfidSlotIdentity: rfidSlotIdentity,
    rfidReplyCode: rfidReplyCode,
    hasRfidSpoolList: hasRfidSpoolList,
    materialPatch: materialPatch,
    materialWriteRequest: materialWriteRequest,
    materialMatches: function (slot, patch) {
      return Boolean(slot) && Object.keys(patch).every(function (key) { return materialFieldEquals(slot, key, patch[key]); });
    },
    faultLabels: faultLabels,
    hasSpoolList: function (message) {
      return isObject(message) && isObject(message.boxsInfo) && Array.isArray(message.boxsInfo.materialBoxs);
    },
    startable: startable,
    uploadName: uploadName,
    findFile: findFile,
    fileStillListed: fileStillListed,
    listedUpload: listedUpload,
    history: history,
    completeHistory: completeHistory,
    historyRemovalConfirmed: historyRemovalConfirmed,
    selectHistory: selectHistory,
    timelapses: timelapses,
    consoleCommand: consoleCommand,
    CONSOLE_COMMANDS: CONSOLE_COMMANDS,
    thumbnailPath: thumbnailPath,
    picturePaths: picturePaths,
    temperatureSample: temperatureSample,
    temperatureRange: temperatureRange,
    CURRENT_PICTURE: CURRENT_PICTURE,
    MOVE_STEPS: MOVE_STEPS,
    // The modes of Creality Print's speed row.
    SPEED_MODES: [{ id: 'silent', percent: 25 }, { id: 'stable', percent: 50 },
                  { id: 'standard', percent: 100 }, { id: 'ultra', percent: 125 },
                  { id: 'turbo', percent: 150 }, { id: 'maximum', percent: 200 }],
    SPEED_MIN: 10,
    SPEED_MAX: 200,
    gcodeFilaments: gcodeFilaments,
    cfsSlots: cfsSlots,
    defaultSlot: defaultSlot,
    requests: requests,
    isHeartbeat: function (message) { return isObject(message) && message.ModeCode === 'heart_beat'; },
    HEARTBEAT_REPLY: 'ok',
    WS_PORT: 9999
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = CCProtocol;
