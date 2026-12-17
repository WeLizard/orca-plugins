  /*
   * Painting, and the controls every look shares.
   *
   * A look (look_creality.js, look_mainsail.js, look_fluidd.js) decides where
   * things stand and how they are drawn; what a control sends, and whether it
   * may send it now, is decided here once. The three looks follow the screens
   * of Creality Print, Mainsail and Fluidd by layout and by what they offer;
   * their code and artwork are not used.
   */

  var LOOKS = {};
  var CHART_SAMPLE_MS = 2000;
  var CHART_SAMPLES = 300;
  var chartCanvas = null;
  var chartObserver = typeof ResizeObserver === 'function' ? new ResizeObserver(redrawChart) : null;
  var lengthFormat = new Intl.NumberFormat(BOOT.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  var weightFormat = new Intl.NumberFormat(BOOT.locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });

  Object.assign(ICONS, {
    home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>',
    up: '<path d="M6 15l6-6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    down: '<path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    left: '<path d="M15 6l-6 6 6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    right: '<path d="M9 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
    fan: '<circle cx="12" cy="12" r="1.8" fill="currentColor"/><path d="M12 10c0-4 1-6 3-6s3 3 0 6M14 12c4 0 6 1 6 3s-3 3-6 0M12 14c0 4-1 6-3 6s-3-3 0-6M10 12c-4 0-6-1-6-3s3-3 6 0" fill="none" stroke="currentColor" stroke-width="1.6"/>',
    bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z" fill="none" stroke="currentColor" stroke-width="1.7"/>',
    speed: '<path d="M4 17a8 8 0 1 1 16 0" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 17l4-6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
    clock: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M12 7v5l3 2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>',
    cube: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    exclude: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9M3 21L21 3" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
    trash: '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    play: '<path d="M6 4.5l13 7.5-13 7.5z" fill="currentColor"/>',
    pause: '<path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" fill="currentColor"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor"/>',
    chevron: '<path d="M7 10l5 5 5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
    dashboard: '<path d="M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z" fill="none" stroke="currentColor" stroke-width="1.7"/>',
    history: '<path d="M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><path d="M12 8v4l3 2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>',
    video: '<rect x="3" y="6" width="13" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M16 10.5l5-3v9l-5-3z" fill="none" stroke="currentColor" stroke-width="1.7"/>',
    upload: '<path d="M12 16V4M7 9l5-5 5 5M4 17v3h16v-3" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    refresh: '<path d="M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    signal: '<path d="M3 9a14 14 0 0 1 18 0M6 12.5a9 9 0 0 1 12 0M9 16a4.6 4.6 0 0 1 6 0" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="19" r="1.5" fill="currentColor"/>',
    expand: '<path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    sound: '<path d="M4 9h4l5-4v14l-5-4H4zM16 8q4 4 0 8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>',
    muted: '<path d="M4 9h4l5-4v14l-5-4H4zM16 10l5 5m0-5l-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>',
    load: '<path d="M12 4v12M7 11l5 5 5-5M5 20h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    unload: '<path d="M12 20V8M7 13l5-5 5 5M5 4h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    move: '<path d="M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    thermo: '<path d="M12 3v10.2a4 4 0 1 1-3 0V6a3 3 0 0 1 3-3z" fill="none" stroke="currentColor" stroke-width="1.8"/>',
    console: '<rect x="3.5" y="5" width="17" height="14" rx="2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M7 10l3 2.5L7 15M12 15h5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    gear: '<circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M10.26 5.01L10.42 2.53L13.58 2.53L13.74 5.01A7.2 7.2 0 0 1 15.71 5.83L17.57 4.18L19.82 6.43L18.17 8.29A7.2 7.2 0 0 1 18.99 10.26L21.47 10.42L21.47 13.58L18.99 13.74A7.2 7.2 0 0 1 18.17 15.71L19.82 17.57L17.57 19.82L15.71 18.17A7.2 7.2 0 0 1 13.74 18.99L13.58 21.47L10.42 21.47L10.26 18.99A7.2 7.2 0 0 1 8.29 18.17L6.43 19.82L4.18 17.57L5.83 15.71A7.2 7.2 0 0 1 5.01 13.74L2.53 13.58L2.53 10.42L5.01 10.26A7.2 7.2 0 0 1 5.83 8.29L4.18 6.43L6.43 4.18L8.29 5.83A7.2 7.2 0 0 1 10.26 5.01Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>',
    back: '<path d="M10 6l-6 6 6 6M4 12h16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    info: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M12 11v6M12 7.5v.5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>'
  });

  // ---- painting --------------------------------------------------------------

  function render() {
    if (paintQueued) return;
    paintQueued = true;
    window.requestAnimationFrame(function () { paintQueued = false; paint(); });
  }

  var draggedRange = null;
  document.addEventListener('pointerdown', function (event) {
    if (event.target.matches && event.target.matches('input[type="range"]')) draggedRange = event.target;
  });
  function finishRangeDrag() {
    if (!draggedRange) return;
    draggedRange = null;
    render();
  }
  document.addEventListener('pointerup', finishRangeDrag);
  document.addEventListener('pointercancel', finishRangeDrag);
  window.addEventListener('blur', finishRangeDrag);

  // Replaces a part of the screen only when what it shows has changed, so a
  // camera picture, a typed target or a pressed button is not rebuilt by every
  // status message.
  function part(holder, key, signature, build) {
    if (!holder) return;
    var text = JSON.stringify(signature);
    if (painted[key] === text && holder.dataset.part === key) return;
    // A field someone is typing in is left alone until they are done.
    if (draggedRange && holder.contains(draggedRange) && app.link === 'online' && holder.dataset.part === key) return;
    if (holder.contains(document.activeElement) && document.activeElement.tagName === 'INPUT' &&
        document.activeElement.type !== 'range' && holder.dataset.part === key) return;
    painted[key] = text;
    holder.dataset.part = key;
    var content = build();
    holder.textContent = '';
    holder.hidden = !content;
    if (content) [].concat(content).forEach(function (node) { if (node) holder.appendChild(node); });
  }

  function slotOf(id) { return document.getElementById(id); }

  function paint() {
    document.documentElement.dataset.theme = app.theme;
    var view = controlView();
    var online = app.link === 'online';
    paintBar(view, online);
    paintNotice(view, online);
    var main = document.getElementById('main');
    if (!app.host) {
      part(main, 'connect', [app.printers, app.previous, app.connectError], buildConnect);
      trackChart(main);
      return;
    }
    var look = LOOKS[app.theme];
    var frame = 'look-' + app.theme;
    if (main.dataset.part !== frame) {
      // A new look draws everything anew.
      main.textContent = '';
      main.hidden = false;
      main.dataset.part = frame;
      painted = { bar: painted.bar, notice: painted.notice };
      main.appendChild(look.frame());
    }
    main.hidden = !view.known;
    look.paint(view, online);
    trackChart(main);
  }

  var STATE_TONES = { printing: 'run', preparing: 'run', paused: 'warn', finished: 'ok', idle: 'ok', failed: 'bad', cancelled: 'warn', unknown: '' };

  function stateBadge(view, online) {
    return online && view.known
      ? h('span', { class: 'badge', 'data-tone': STATE_TONES[view.state], text: t('state_' + view.state) })
      : h('span', { class: 'badge', 'data-tone': app.link === 'connecting' ? '' : 'bad',
                    text: t(app.link === 'connecting' || online ? 'link_connecting' : 'link_offline') });
  }

  function paintBar(view, online) {
    var bar = document.getElementById('bar');
    part(bar, 'bar', [app.host, app.httpPort, app.printerName, view.hostname, view.model, view.state, app.link, app.theme, app.mode], function () {
      var name = app.host ? printerLabel(view) : t('plugin_title');
      var sub = [view.model, app.host && addressText() !== name ? addressText() : ''].filter(Boolean).join(' · ');
      return [
        h('div', { class: 'bar-id' }, [
          lookMark(),
          h('div', { class: 'bar-text' }, [
            h('div', { class: 'bar-name', text: name }),
            sub ? h('div', { class: 'bar-sub', text: sub }) : null
          ]),
          app.host ? stateBadge(view, online) : null
        ]),
        h('div', { class: 'bar-tools' }, [
          app.host && !BOOT.deviceCamera
            ? h('button', { class: 'btn', type: 'button', text: t('btn_change_printer'), onclick: leavePrinter }) : null,
          iconButton('gear', t('settings_title'), openSettings, { class: 'bar-gear' })
        ])
      ];
    });
  }

  // The look's own mark; its markup is a constant of the look, never printer data.
  function lookMark() {
    var holder = h('span', { class: 'mark', 'aria-hidden': 'true' });
    holder.innerHTML = LOOKS[app.theme].mark;
    return holder;
  }

  function paintNotice(view, online) {
    var holder = document.getElementById('notice');
    var fault = online ? view.fault : null;
    part(holder, 'notice', [app.host, app.link, app.reason, fault], function () {
      if (!app.host) return null;
      if (fault) {
        holder.dataset.tone = 'bad';
        var diagnostics = t(fault.key ? 'fault_key' : 'fault', fault);
        var label = FAULT_LABELS[fault.key];
        if (!label) return h('div', { class: 'notice-text', text: diagnostics });
        if (/^[a-z]/.test(label) && typeof fault.key === 'number') {
          diagnostics = label.toUpperCase() + ' · ' + diagnostics;
        }
        return h('div', { class: 'notice-text' }, [
          h('div', { text: t('fault_message_' + label) }),
          h('small', { class: 'notice-code', text: diagnostics })
        ]);
      }
      if (online || app.link === 'connecting' || app.link === 'idle') return null;
      holder.dataset.tone = app.link === 'permission' ? '' : 'bad';
      var message = app.link === 'permission' ? t('link_waiting_permission')
        : app.link === 'denied' ? t('link_denied')
        : t(Object.prototype.hasOwnProperty.call(BOOT.strings, 'reason_' + app.reason) ? 'reason_' + app.reason : 'reason_closed');
      return [
        h('div', { class: 'notice-text', text: message }),
        app.link === 'permission' ? null
          : h('button', { class: 'btn small', type: 'button', text: t('btn_retry'), onclick: function () { channel.connect(); } })
      ];
    });
  }

  function buildConnect() {
    if (app.printers === null) return null;
    var input = h('input', {
      class: 'field host', type: 'text', spellcheck: 'false', autocomplete: 'off',
      placeholder: t('connect_address_hint'), 'aria-label': t('connect_address_label')
    });
    var error = h('p', { class: 'error', role: 'alert', text: app.connectError, hidden: !app.connectError });
    function submit(event) {
      event.preventDefault();
      var address = parseAddress(input.value);
      if (!address) {
        input.setAttribute('aria-invalid', 'true');
        error.textContent = t('connect_bad_address');
        error.hidden = false;
        input.focus();
        return;
      }
      connectTo(address, '');
    }
    function printerPick(address, name, label, host, back) {
      return h('button', { class: 'pick' + (back ? ' back' : ''), type: 'button', onclick: function () { connectTo(address, name); } }, [
        icon(back ? 'back' : 'cube'),
        h('span', { class: 'pick-copy' }, [
          h('span', { class: 'pick-name', text: label }),
          host ? h('span', { class: 'pick-host', text: host }) : null
        ]),
        icon('right')
      ]);
    }
    var picks = app.printers.map(function (printer) {
      var address = parseAddress(printer.address);
      return address && printerPick(address, printer.name, printer.name, printer.address, false);
    }).filter(Boolean);
    var previous = app.previous;
    var manual = h('form', { onsubmit: submit }, [
      h('div', { class: 'inline' }, [input, h('button', { class: 'btn primary', type: 'submit', text: t('btn_connect') })]),
      error
    ]);
    return h('section', { class: 'connect', 'aria-labelledby': 'connect-title' }, [
      h('div', { class: 'connect-heading' }, [icon('cube'), h('h1', { id: 'connect-title', text: t('connect_title') })]),
      h('div', { class: 'connect-body' }, [
        previous ? printerPick(previous.address, previous.name, t('btn_back_to', { name: previous.name || previous.label }), previous.name ? previous.label : '', true) : null,
        picks.length ? h('p', { class: 'connect-label', text: t('connect_from_orca') }) : null,
        picks.length ? h('div', { class: 'picks' }, picks) : null,
        previous || picks.length ? h('details', { class: 'connect-manual', open: Boolean(app.connectError) }, [
          h('summary', { text: t('connect_manual') }), manual
        ]) : manual
      ])
    ]);
  }

  // ---- shared pieces -----------------------------------------------------------

  // A panel with a title strip: every look has one, drawn its own way by CSS.
  function panel(options, body) {
    var key = options.key;
    var folded = Boolean(options.foldable && app.folded[key]);
    var head = h('div', { class: 'panel-head' }, [
      options.icon ? icon(options.icon) : null,
      h('div', { class: 'panel-title', text: options.title }),
      options.meta ? h('span', { class: 'panel-meta', text: options.meta }) : null
    ].concat(options.tools || []).concat(options.foldable ? [
      h('button', { class: 'icon-btn fold' + (folded ? ' folded' : ''), type: 'button', 'aria-expanded': folded ? 'false' : 'true',
                    title: options.title, onclick: function () { app.folded[key] = !folded; painted = { bar: painted.bar, notice: painted.notice }; render(); } },
        icon('chevron'))
    ] : []));
    return h('section', { class: 'panel' + (options.class ? ' ' + options.class : '') }, [
      head, folded || !body ? null : h('div', { class: 'panel-body' }, body)
    ]);
  }

  function iconButton(name, label, onclick, options) {
    options = options || {};
    return h('button', { class: 'icon-btn' + (options.class ? ' ' + options.class : ''), type: 'button', title: label,
                         'aria-label': label, disabled: options.disabled, onclick: onclick }, [icon(name), options.text ? h('span', { text: options.text }) : null]);
  }

  function toggle(on, label, disabled, onchange) {
    return h('button', {
      class: 'switch' + (on ? ' on' : ''), type: 'button', role: 'switch', 'aria-checked': on ? 'true' : 'false',
      'aria-label': label, title: label, disabled: disabled, onclick: function () { onchange(!on); }
    }, h('i'));
  }

  function pad2(value) { return (value < 10 ? '0' : '') + value; }

  function clockTime(date) { return pad2(date.getHours()) + ':' + pad2(date.getMinutes()); }

  function dateTime(seconds) {
    var date = new Date(seconds * 1000);
    return date.getFullYear() + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate()) + ' ' + clockTime(date);
  }

  function printerUrl(path) { return 'http://' + addressText() + path; }

  // A picture from the printer, or a cube where it has none.
  function picture(path, label) {
    var placeholder = icon('cube');
    var holder = h('div', { class: 'thumb' }, placeholder);
    var paths = Array.isArray(path) ? path : path ? [path] : [];
    if (paths.length) {
      var index = 0;
      var img = h('img', {
        alt: label || '', loading: 'lazy',
        onload: function () { placeholder.remove(); holder.classList.add('has-image'); },
        onerror: function () {
          index += 1;
          if (index < paths.length) img.src = printerUrl(paths[index]);
          else img.remove();
        },
        src: printerUrl(paths[index])
      });
      holder.appendChild(img);
    }
    return holder;
  }

  function modelPicturePaths(entry) {
    var matches = (app.files || []).filter(function (file) { return file.name === entry.name; });
    return P.picturePaths(matches.length === 1 ? matches[0] : entry);
  }

  function jobPicturePaths(view) {
    if (!view.job) return [];
    var paths = modelPicturePaths(view.job);
    if (view.state === 'printing' || view.state === 'paused') paths.unshift(P.CURRENT_PICTURE);
    return paths;
  }

  function paintJobPicture(holder, key, view) {
    var paths = jobPicturePaths(view);
    var name = view.job ? view.job.name : '';
    part(holder, key, [addressText(), name, P.filamentJobKey(app.status), paths], function () {
      return picture(paths, name);
    });
  }

  function timelapsePicture(entry) {
    var preview = picture(modelPicturePaths(entry), entry.name);
    preview.classList.add('timelapse-thumb');
    return preview;
  }

  // The current print's facts, in the order every look shows them.
  function jobFacts(view) {
    var job = view.job;
    var facts = [];
    if (!job) return facts;
    if (job.layer !== null && job.totalLayers !== null) facts.push(['layer', t('fact_layer'), job.layer + ' / ' + job.totalLayers]);
    if (job.elapsed !== null) facts.push(['elapsed', t('job_elapsed'), duration(job.elapsed)]);
    if (job.remaining !== null) facts.push(['remaining', t('job_remaining'), duration(job.remaining)]);
    if (job.remaining !== null) facts.push(['finish', t('fact_finish'), clockTime(new Date(Date.now() + job.remaining * 1000))]);
    if (view.filamentUsed > 0) {
      var used = t('length_m', { value: lengthFormat.format(view.filamentUsed / 1000) });
      if (view.filamentUsedGrams !== null) used += ' / ' + t('weight_g_approx', { value: weightFormat.format(view.filamentUsedGrams) });
      facts.push(['filament', t('fact_filament'), used]);
    }
    return facts;
  }

  function jobButtons(view, online, small) {
    var size = small ? 'btn small' : 'btn';
    var waiting = online && !view.hasActiveJob ? t('job_wait_identity') : null;
    var disabled = !online || !view.hasActiveJob;
    return [
      view.canPause ? h('button', { class: size, type: 'button', disabled: disabled, title: waiting, onclick: function () { askJob('pause'); } }, [icon('pause'), t('btn_pause')]) : null,
      view.canResume ? h('button', { class: size + ' primary', type: 'button', disabled: disabled, title: waiting, onclick: function () { askJob('resume'); } }, [icon('play'), t('btn_resume')]) : null,
      excludeObjectButton(view, online, size),
      view.canStop ? h('button', { class: size + ' danger', type: 'button', disabled: disabled, title: waiting, onclick: function () { askJob('stop'); } }, [icon('stop'), t('btn_stop')]) : null
    ].filter(Boolean);
  }

  function excludeObjectButton(view, online, size) {
    return view.canExclude ? h('button', { class: size, type: 'button',
      disabled: !online || Boolean(exclusionRequest), onclick: askExcludeObject }, [icon('exclude'), t('btn_exclude_object')]) : null;
  }

  var cameraRequestId = 0;
  var pendingCameraOffer = null;
  var CAMERA_HIDDEN_MS = 60000;
  var CAMERA_NATIVE_WIDTHS = [640, 1280, 1920];

  function updateCameraView(view) {
    var mode = app.host ? printerOptions().cameraMode : 'auto';
    if (mode !== 'auto') view.camera = mode;
    if (view.camera === 'encrypted') {
      app.cameraOn = false;
      app.cameraSelection = null;
      return;
    }
    var selection = app.cameraSelection;
    if (!app.cameraOn || !selection || selection.address !== addressText()) {
      app.cameraSelection = null;
      return;
    }
    if (selection.tag !== app.tag) {
      selection.tag = app.tag;
      selection.failure = null;
      selection.report = null;
      if (selection.clearDiagnostics) selection.clearDiagnostics();
    }
    if (mode === 'auto') {
      var flag = app.status.video;
      if (flag === 0 || (typeof flag === 'string' && flag.trim() === '0')) {
        app.cameraOn = false;
        app.cameraSelection = null;
        return;
      }
      if (!view.camera || (selection.transport === 'webrtc' && view.camera === 'mjpeg' &&
          !Object.prototype.hasOwnProperty.call(app.status, 'webrtcSupport'))) {
        // The 9999 session can reconnect while the separate camera still works.
        view.camera = selection.transport;
      } else selection.transport = view.camera;
    }
    if (selection.player === 'native') view.camera = 'native';
  }

  function showOwnCamera(transport, width) {
    app.cameraSelection = { address: addressText(), tag: app.tag, transport: transport, player: 'own', nativeWidth: width };
    app.cameraOn = true;
    render();
  }

  function nativeCameraUrl(selection) {
    var address = parseAddress(selection.address);
    var port = selection.port;
    return address && Number.isInteger(port) && port >= 1 && port <= 65535 ?
      'http://' + urlHost(address.host) + ':' + port + '/' : '';
  }

  function printerPlayerButton(view) {
    return h('button', { class: 'btn small camera-native-switch', type: 'button', text: t('camera_native_player'),
      onclick: function () {
        var old = app.cameraSelection;
        var selection = { address: addressText(), tag: app.tag, transport: view.camera, player: 'native',
          port: printerOptions().webrtcPort, nativeWidth: old && old.nativeWidth };
        if (!nativeCameraUrl(selection)) return;
        confirm({
          title: t('camera_native_confirm_title'),
          lines: [t('camera_native_confirm_text')],
          action: t('camera_native_player'),
          onConfirm: function () {
            if (selection.tag !== app.tag || selection.address !== addressText() || selection.port !== printerOptions().webrtcPort) {
              toast(t('state_changed'), 'bad');
              return;
            }
            app.cameraSelection = selection;
            app.cameraOn = true;
            render();
          }
        });
      } });
  }

  // Creality keeps this firmware's camera for its own apps; say so instead of trying.
  // The owner's own stream for the printer can still be shown: Connection settings.
  function encryptedCameraNotice() {
    return h('div', { class: 'screen off camera-closed' }, [
      icon('video'),
      h('strong', { text: t('camera_encrypted_title') }),
      h('p', { text: t('camera_encrypted_text') }),
      h('p', { text: t('camera_encrypted_custom') }),
      BOOT.deviceCamera ? null : h('button', { class: 'btn small', type: 'button', text: t('camera_encrypted_set_url'),
        onclick: openAdvanced })
    ]);
  }

  function cameraScreen(view) {
    if (!view.camera) {
      return h('div', { class: 'screen off' }, [icon('video'), h('span', { text: t('camera_off') })]);
    }
    if (view.camera === 'encrypted') return encryptedCameraNotice();
    if (!app.cameraOn) {
      return h('div', { class: 'screen off' }, h('div', { class: 'camera-start-actions' }, [
        h('button', { class: 'btn primary', type: 'button', onclick: function () { showOwnCamera(view.camera); } },
          [icon('play'), t('btn_camera_show')]), view.camera === 'webrtc' ? printerPlayerButton(view) : null
      ]));
    }
    if (app.theme === 'fluidd' && app.folded.camera) return null;
    return view.camera === 'native' ? nativeCameraPlayer(app.cameraSelection) :
      cameraPlayer(view.camera === 'webrtc', app.cameraSelection, view.camera === 'custom' ? printerOptions().cameraUrl : '');
  }

  function cameraPlayer(rtc, selection, streamUrl) {
    selection = selection || {};
    var media = rtc ? h('video', { class: 'camera-video', autoplay: true, muted: true, playsinline: true })
      : h('img', { class: 'camera-video', alt: t('camera_title') });
    var still = rtc ? null : h('canvas', { class: 'camera-still', hidden: true });
    var status = h('div', { class: 'camera-status', text: t('link_connecting'), role: 'status', 'aria-live': 'polite' });
    function button(name, label, click) {
      return h('button', { class: 'camera-control', type: 'button', title: t(label),
        'aria-label': t(label), onclick: click }, icon(name));
    }
    var elapsed = h('time', { class: 'camera-time', text: '0:00' });
    var timings = h('div', { class: 'camera-diagnostic-timings' });
    var report = rtc ? h('textarea', { class: 'field camera-diagnostic-report', rows: '5', cols: '24',
      readonly: true, hidden: true, 'aria-label': t('camera_diag_report') }) : null;
    var copy = rtc ? h('button', { class: 'btn small camera-diagnostic-copy', type: 'button',
      text: t('camera_diag_copy'), onclick: function () { copyCameraDiagnostics(media, report); } }) : null;
    var diagnostics = h('aside', { class: 'camera-diagnostics', hidden: true, 'aria-label': t('camera_diagnostics') },
      [timings, copy, report]);
    var signal = button('signal', 'camera_diagnostics', function () {
      diagnostics.hidden = !diagnostics.hidden;
      signal.setAttribute('aria-expanded', String(!diagnostics.hidden));
    });
    signal.classList.add('camera-signal');
    signal.setAttribute('aria-expanded', 'false');
    var play = button('pause', 'btn_pause', togglePlayback);
    var mute = button('muted', 'camera_no_audio', function () {
      media.muted = !media.muted;
      updateSound();
    });
    var retry = button('refresh', 'btn_retry', restart);
    retry.classList.add('camera-retry');
    var expand = button('expand', 'btn_fullscreen', function () { toggleCameraFullscreen(frame); });
    var frame = h('div', { class: 'screen camera-screen' }, [
      media, still, h('div', { class: 'camera-message' }, status), diagnostics,
      h('div', { class: 'camera-toolbar' }, [play, elapsed, signal, retry, mute, expand])
    ]);
    var state, playingSince = 0, played = 0, clock, imageTimer, disposed = false;
    var mjpegUrl = streamUrl || 'http://' + urlHost(app.host) + ':' + printerOptions().mjpegPort + '/?action=stream';
    var started, marks, showingRetry;

    function mark(stage) {
      if (!(stage in marks)) marks[stage] = Math.round(performance.now() - started);
      showDiagnostics();
    }
    function showDiagnostics() {
      var labels = { answer: 'camera_diag_answer', ice: 'camera_diag_ice', bytes: 'camera_diag_bytes', frame: 'camera_diag_frame' };
      timings.replaceChildren.apply(timings, Object.keys(labels).filter(function (key) {
        return rtc || key === 'frame';
      }).map(function (key) { return h('span', { text: t(labels[key], { ms: marks[key] ?? '—' }) }); })
        .concat(showingRetry ? [h('span', { text: t('camera_diag_retry') })] : []));
    }

    function setButton(control, glyph, label) {
      control.title = t(label);
      control.setAttribute('aria-label', control.title);
      control.replaceChildren(icon(glyph));
    }
    function updateSound() {
      var hasAudio = rtc && media.srcObject && media.srcObject.getAudioTracks().length > 0;
      mute.disabled = !hasAudio;
      setButton(mute, hasAudio && !media.muted ? 'sound' : 'muted',
        hasAudio ? (media.muted ? 'camera_unmute' : 'camera_mute') : 'camera_no_audio');
    }
    function tick() {
      if (!rtc && state === 'connecting' && media.naturalWidth > 0) imageReady();
      var seconds = Math.floor((played + (playingSince ? performance.now() - playingSince : 0)) / 1000);
      var value = Math.floor(seconds / 60) + ':' + pad2(seconds % 60);
      if (elapsed.textContent !== value) elapsed.textContent = value;
    }
    function setState(next, reason) {
      if (disposed || (next === state && !reason)) return;
      if (playingSince) { played += performance.now() - playingSince; playingSince = 0; }
      if (next === 'playing') playingSince = performance.now();
      state = frame.dataset.cameraState = next;
      if (next !== 'connecting' && showingRetry) { showingRetry = false; showDiagnostics(); }
      var received = next === 'playing' || next === 'paused';
      var suspended = next === 'suspended';
      var label = received ? 'camera_connected' : suspended ? 'camera_suspended' :
        next === 'failed' ? 'link_offline' : 'link_connecting';
      signal.title = t('camera_diagnostics') + ' · ' + t(label);
      play.disabled = !received && !suspended;
      var resume = next === 'paused' || suspended;
      setButton(play, resume ? 'play' : 'pause', resume ? 'btn_resume' : 'btn_pause');
      updateSound();
      status.parentElement.hidden = received;
      status.textContent = t(reason || label);
      frame.classList.toggle('unavailable', next === 'failed');
      retry.disabled = false;
      retry.hidden = suspended;
      window.clearInterval(clock);
      if (next === 'playing' || (!rtc && next === 'connecting')) clock = window.setInterval(tick, 500);
    }
    function restart() {
      selection.suspended = false;
      selection.failure = null;
      selection.report = null;
      started = performance.now();
      marks = {};
      showingRetry = false;
      showDiagnostics();
      played = 0;
      playingSince = 0;
      elapsed.textContent = '0:00';
      setState('connecting');
      if (rtc) { clearDiagnostics(); connectCamera(media, status, retry); }
      else loadMjpeg();
    }
    function clearDiagnostics() {
      if (rtc) resetCameraDiagnostics(media, report);
    }
    function imageReady() {
      if (state !== 'connecting' || !media.naturalWidth) return;
      window.clearTimeout(imageTimer);
      still.hidden = true;
      mark('frame');
      setState('playing');
    }
    function loadMjpeg() {
      var previous = media;
      previous.onload = previous.onerror = null;
      previous.removeAttribute('src');
      media = h('img', { class: 'camera-video', alt: t('camera_title') });
      previous.replaceWith(media);
      setState('connecting');
      media.onload = imageReady;
      media.onerror = function () { if (state !== 'paused') setState('failed', 'camera_unavailable'); };
      media.src = mjpegUrl;
      window.clearTimeout(imageTimer);
      imageTimer = window.setTimeout(function () {
        if (state === 'connecting') {
          setState('failed', 'camera_unavailable');
          media.removeAttribute('src');
        }
      }, 18000);
    }
    function togglePlayback() {
      if (state === 'suspended') {
        if (!document.hidden) restart();
      } else if (state === 'paused') {
        if (rtc) media.play().catch(function () { setState('failed', 'camera_no_frames'); });
        else loadMjpeg();
      } else if (state === 'playing') {
        if (rtc) media.pause();
        else {
          still.width = media.naturalWidth;
          still.height = media.naturalHeight;
          still.getContext('2d').drawImage(media, 0, 0);
          setState('paused');
          still.hidden = false;
          media.hidden = true;
          media.removeAttribute('src');
        }
      }
    }
    function releaseMjpeg() {
      window.clearTimeout(imageTimer);
      media.onload = media.onerror = null;
      media.removeAttribute('src');
      still.hidden = true;
    }
    function suspendCamera() {
      if (disposed || state === 'suspended') return;
      selection.suspended = true;
      if (rtc) {
        selection.failure = media._cameraLastFailure;
        selection.report = media._cameraSuspendedReport = cameraSnapshot(media);
        if (selection.report) selection.report.suspended = true;
        resetCameraConnection(media);
      } else releaseMjpeg();
      setState('suspended', 'camera_suspended');
    }
    function escape(event) { if (event.key === 'Escape') frame.classList.remove('expanded'); }
    document.addEventListener('keydown', escape);
    if (rtc) {
      media._cameraState = setState;
      media._cameraMark = mark;
      media._cameraRetryNotice = function () { started = performance.now(); marks = {}; showingRetry = true; showDiagnostics(); };
      media.addEventListener('playing', function () { if (media._cameraHasFrame) setState('playing'); });
      media.addEventListener('pause', function () { if (state === 'playing') setState('paused'); });
    }
    selection.clearDiagnostics = clearDiagnostics;
    if (selection.suspended || document.hidden) {
      selection.suspended = true;
      if (rtc) {
        media._cameraLastFailure = selection.failure;
        media._cameraSuspendedReport = selection.report;
      }
      var archived = selection.failure || selection.report;
      marks = archived && archived.timingsMs || {};
      showDiagnostics();
      setState('suspended', 'camera_suspended');
    } else restart();
    var stopVisibility = watchCameraVisibility(suspendCamera, function () { return state === 'suspended'; });
    watchCameraAttachment(frame, function () {
      if (disposed) return;
      disposed = true;
      stopVisibility();
      window.clearInterval(clock);
      document.removeEventListener('keydown', escape);
      if (selection.clearDiagnostics === clearDiagnostics) selection.clearDiagnostics = null;
      if (rtc) { resetCameraConnection(media); clearDiagnostics(); }
      else releaseMjpeg();
    });
    return frame;
  }

  function watchCameraAttachment(frame, dispose) {
    if (typeof MutationObserver !== 'function') return;
    var root = document.getElementById('main');
    if (!root) return;
    var observer = new MutationObserver(function () {
      if (frame.isConnected) return;
      observer.disconnect();
      dispose();
    });
    observer.observe(root, { childList: true, subtree: true });
  }

  function watchCameraVisibility(suspend, inactive) {
    var hiddenSince = null, hiddenTimer = 0, disposed = false;
    function clear() {
      window.clearTimeout(hiddenTimer);
      hiddenTimer = 0;
      hiddenSince = null;
    }
    function stop() {
      clear();
      if (!disposed && !inactive()) suspend();
    }
    function changed() {
      if (document.hidden) {
        if (hiddenSince === null && !inactive()) {
          hiddenSince = performance.now();
          hiddenTimer = window.setTimeout(stop, CAMERA_HIDDEN_MS);
        }
      } else if (hiddenSince !== null && performance.now() - hiddenSince >= CAMERA_HIDDEN_MS) stop();
      else clear();
    }
    document.addEventListener('visibilitychange', changed);
    window.addEventListener('pagehide', stop);
    changed();
    return function () {
      disposed = true;
      clear();
      document.removeEventListener('visibilitychange', changed);
      window.removeEventListener('pagehide', stop);
    };
  }

  function toggleCameraFullscreen(frame) {
    if (frame.classList.contains('expanded')) { frame.classList.remove('expanded'); return; }
    if (document.fullscreenElement === frame) { document.exitFullscreen(); return; }
    if (!frame.requestFullscreen) { frame.classList.add('expanded'); return; }
    frame.requestFullscreen().catch(function () { if (frame.isConnected) frame.classList.add('expanded'); });
  }

  function nativeCameraPlayer(selection) {
    var iframe = null, startTimer = 0, disposed = false, state;
    var viewport = h('div', { class: 'camera-native-viewport' });
    var stage = h('div', { class: 'camera-native-stage' }, viewport);
    var status = h('p', { class: 'camera-status', role: 'status', 'aria-live': 'polite' });
    var message = h('div', { class: 'camera-message' }, status);
    var startStop = iconButton('stop', t('btn_stop'), function () {
      if (inactive()) start();
      else stop('stopped');
    }, { class: 'camera-control' });
    var reload = iconButton('refresh', t('btn_retry'), start, { class: 'camera-control' });
    var full = iconButton('expand', t('btn_fullscreen'), function () { toggleCameraFullscreen(frame); }, { class: 'camera-control' });
    var picker = h('select', { class: 'field camera-native-size', 'aria-label': t('camera_native_resolution'),
      onchange: function () { setSize(Number(picker.value)); } }, CAMERA_NATIVE_WIDTHS.map(function (width) {
      return h('option', { value: String(width), selected: width === (selection.nativeWidth || 1280), text: width + '×' + (width * 9 / 16) });
    }));
    var own = h('button', { class: 'btn small camera-native-switch', type: 'button', text: t('camera_own_player'),
      onclick: function () { removeFrame(); showOwnCamera(selection.transport, selection.nativeWidth); } });
    var frame = h('div', { class: 'screen camera-screen camera-native' }, [stage, message,
      h('div', { class: 'camera-toolbar' }, [startStop, reload, full, picker, own])]);

    function inactive() { return state === 'stopped' || state === 'suspended'; }
    function setState(next) {
      state = frame.dataset.cameraState = next;
      selection.suspended = next === 'suspended';
      selection.nativeStopped = next === 'stopped';
      message.hidden = next === 'page';
      status.textContent = t(next === 'suspended' ? 'camera_suspended' : next === 'stopped' ? 'camera_native_stopped' : 'link_connecting');
      var label = next === 'suspended' ? 'btn_resume' : next === 'stopped' ? 'camera_native_start' : 'btn_stop';
      startStop.title = t(label);
      startStop.setAttribute('aria-label', startStop.title);
      startStop.replaceChildren(icon(inactive() ? 'play' : 'stop'));
      reload.disabled = next !== 'page';
    }
    function removeFrame() {
      window.clearTimeout(startTimer);
      startTimer = 0;
      if (iframe) iframe.onload = null;
      iframe = null;
      viewport.replaceChildren();
    }
    function stop(next) {
      removeFrame();
      setState(next);
    }
    function start() {
      if (disposed || document.hidden) return;
      removeFrame();
      setState('connecting');
      // Let the old player detach and release its connection before mounting the printer page.
      startTimer = window.setTimeout(function () {
        if (disposed || !frame.isConnected || app.cameraSelection !== selection || selection.address !== addressText()) return;
        var url = nativeCameraUrl(selection);
        if (document.hidden) { stop('suspended'); return; }
        if (!url || selection.port !== printerOptions().webrtcPort) { stop('stopped'); return; }
        iframe = h('iframe', { class: 'camera-native-frame', src: url, title: t('camera_native_player'),
          sandbox: 'allow-scripts allow-same-origin', allow: 'autoplay; fullscreen', allowfullscreen: true,
          referrerpolicy: 'no-referrer', onload: function () { this.title = t('camera_native_loaded'); } });
        viewport.replaceChildren(iframe);
        resize();
        setState('page');
      }, 0);
    }
    function scale(rect) {
      var width = selection.nativeWidth;
      if (rect.width && rect.height) {
        viewport.style.setProperty('--camera-native-scale', String(Math.min(rect.width / width, rect.height / (width * 9 / 16))));
      }
    }
    function setSize(width) {
      if (!CAMERA_NATIVE_WIDTHS.includes(width)) width = 1280;
      selection.nativeWidth = width;
      viewport.style.setProperty('--camera-native-width', width + 'px');
      viewport.style.setProperty('--camera-native-height', (width * 9 / 16) + 'px');
      scale(stage.getBoundingClientRect());
    }
    function resize() { scale(stage.getBoundingClientRect()); }
    function escape(event) { if (event.key === 'Escape') frame.classList.remove('expanded'); }
    var observer = typeof ResizeObserver === 'function' ? new ResizeObserver(function (entries) {
      if (!disposed && entries.length) scale(entries[0].contentRect);
    }) : null;
    if (observer) observer.observe(stage);
    else window.addEventListener('resize', resize);
    document.addEventListener('keydown', escape);
    setSize(selection.nativeWidth);
    if (selection.suspended || document.hidden) setState('suspended');
    else if (selection.nativeStopped) setState('stopped');
    else start();
    var stopVisibility = watchCameraVisibility(function () { stop('suspended'); }, inactive);
    watchCameraAttachment(frame, function () {
      disposed = true;
      stopVisibility();
      removeFrame();
      if (observer) observer.disconnect();
      else window.removeEventListener('resize', resize);
      document.removeEventListener('keydown', escape);
    });
    return frame;
  }

  function cameraEnum(value, allowed) {
    return allowed.includes(value) ? value : null;
  }

  function cameraCount(value, limit) {
    return Number.isSafeInteger(value) && value >= 0 && (limit === undefined || value <= limit) ? value : null;
  }

  function cameraCodecSummary(mime, payload, parameters) {
    // Codec names and values are allowlisted. In particular an fmtp line can
    // contain arbitrary extensions or base64 data from the peer.
    var codec = typeof mime === 'string' && ['H264', 'H265', 'VP8', 'VP9', 'AV1', 'rtx', 'red', 'ulpfec', 'flexfec-03'].find(function (name) {
      return mime.toLowerCase() === 'video/' + name.toLowerCase();
    });
    var mimeType = codec ? 'video/' + codec : null;
    var fmtp = new Map();
    if (codec === 'H264' && typeof parameters === 'string') {
      parameters.slice(0, 2048).split(';').forEach(function (part) {
        var profile = /^\s*profile-level-id\s*=\s*([0-9a-f]{6})\s*$/i.exec(part);
        var packetization = /^\s*packetization-mode\s*=\s*([012])\s*$/i.exec(part);
        if (profile) fmtp.set('profile-level-id', profile[1].toLowerCase());
        if (packetization) fmtp.set('packetization-mode', packetization[1]);
      });
    }
    var fields = ['profile-level-id', 'packetization-mode'].filter(function (field) { return fmtp.has(field); });
    return { mimeType: mimeType, payloadType: cameraCount(payload, 127), sdpFmtpLine: fields.length ?
      fields.map(function (field) { return field + '=' + fmtp.get(field); }).join(';') : null };
  }

  function cameraDescriptionCodecs(sdp) {
    if (typeof sdp !== 'string' || sdp.length > 65536) return [];
    var lines = sdp.split(/\r?\n/);
    var start = lines.findIndex(function (line) { return line.startsWith('m=video '); });
    if (start < 0) return [];
    var payloads = new Set(lines[start].trim().split(/[ \t]+/).slice(3).filter(function (id) {
      return /^\d{1,3}$/.test(id) && Number(id) <= 127;
    }).map(Number));
    var mappings = new Map(), parameters = new Map();
    for (var i = start + 1; i < lines.length && !lines[i].startsWith('m='); i += 1) {
      var map = /^a=rtpmap:(\d{1,3})[ \t]+([\w-]+)\/\d{1,9}(?:\/\d{1,2})?$/.exec(lines[i]);
      var fmtp = /^a=fmtp:(\d{1,3})[ \t]+(.*)$/.exec(lines[i]);
      if (map && payloads.has(Number(map[1]))) mappings.set(Number(map[1]), 'video/' + map[2]);
      if (fmtp && payloads.has(Number(fmtp[1]))) parameters.set(Number(fmtp[1]), fmtp[2]);
    }
    return Array.from(payloads, function (payload) {
      return cameraCodecSummary(mappings.get(payload), payload, parameters.get(payload));
    });
  }

  function cameraStatsSummary(stats) {
    var inbound = null, transport = null;
    for (var row of stats.values()) {
      if (!transport && row.type === 'transport') transport = row;
      if (row.type !== 'inbound-rtp' || (row.kind || row.mediaType) !== 'video') continue;
      if (!inbound || (row.bytesReceived || 0) > (inbound.bytesReceived || 0)) inbound = row;
    }
    function lookup(id, type) {
      var entry = typeof stats.get === 'function' && typeof id === 'string' && stats.get(id);
      return entry && entry.type === type ? entry : null;
    }
    function candidate(id, type) {
      var entry = lookup(id, type);
      return entry ? { candidateType: cameraEnum(entry.candidateType, ['host', 'srflx', 'prflx', 'relay']),
        protocol: cameraEnum(entry.protocol, ['udp', 'tcp']) } : null;
    }
    if (inbound && inbound.transportId) transport = lookup(inbound.transportId, 'transport');
    var pair = transport && lookup(transport.selectedCandidatePairId, 'candidate-pair');
    var codec = inbound && lookup(inbound.codecId, 'codec');
    return {
      dtlsState: transport && cameraEnum(transport.dtlsState, ['new', 'connecting', 'connected', 'closed', 'failed']),
      selectedCandidatePair: pair ? { local: candidate(pair.localCandidateId, 'local-candidate'),
        remote: candidate(pair.remoteCandidateId, 'remote-candidate') } : null,
      inboundVideo: inbound ? {
        packetsReceived: cameraCount(inbound.packetsReceived), bytesReceived: cameraCount(inbound.bytesReceived),
        framesReceived: cameraCount(inbound.framesReceived), framesDecoded: cameraCount(inbound.framesDecoded),
        keyFramesDecoded: cameraCount(inbound.keyFramesDecoded)
      } : null,
      inboundCodec: codec ? cameraCodecSummary(codec.mimeType, codec.payloadType, codec.sdpFmtpLine) : null
    };
  }

  function cameraStage(video, stage) {
    var attempt = video._cameraAttempt;
    if (attempt && !(stage in attempt.timings)) attempt.timings[stage] = Math.round(performance.now() - attempt.started);
    video._cameraMark(stage);
  }

  function cameraSnapshot(video, failure) {
    var attempt = video._cameraAttempt;
    if (!attempt || attempt.tag !== app.tag) return null;
    var peer = video._cameraPeer || {};
    var receiver = typeof peer.getReceivers === 'function' && peer.getReceivers().find(function (item) {
      return item.track && item.track.kind === 'video';
    });
    var dtls = receiver && receiver.transport;
    var stats = attempt.stats;
    return {
      buildId: (typeof BOOT.build === 'string' && BOOT.build.match(/^[0-9a-f]{10}$/) || [])[0] || null,
      version: (typeof BOOT.version === 'string' && BOOT.version.match(/^\d{1,5}\.\d{1,5}\.\d{1,5}$/) || [])[0] || null,
      mode: attempt.mode, attempt: attempt.number, offerMode: attempt.offerMode,
      canRouteCandidate: attempt.canRouteCandidate, routeCandidateRequested: attempt.routeCandidateRequested,
      routeCandidateApplied: attempt.routeCandidateApplied, routeCandidateSkipped: attempt.routeCandidateSkipped,
      failure: cameraEnum(failure, ['camera_unavailable', 'camera_no_webrtc', 'camera_ice_failed',
        'camera_signaling_failed', 'camera_direct_failed', 'camera_no_frames', 'camera_decode_failed']),
      elapsedMs: Math.round(performance.now() - attempt.started), timingsMs: Object.assign({}, attempt.timings),
      statsAgeMs: stats ? Math.round(performance.now() - attempt.sampledAt) : null,
      signalingState: cameraEnum(peer.signalingState, ['stable', 'have-local-offer', 'have-remote-offer', 'have-local-pranswer', 'have-remote-pranswer', 'closed']),
      iceGatheringState: cameraEnum(peer.iceGatheringState, ['new', 'gathering', 'complete']),
      iceConnectionState: cameraEnum(peer.iceConnectionState, ['new', 'checking', 'connected', 'completed', 'disconnected', 'failed', 'closed']),
      connectionState: cameraEnum(peer.connectionState, ['new', 'connecting', 'connected', 'disconnected', 'failed', 'closed']),
      dtlsState: cameraEnum(dtls && dtls.state, ['new', 'connecting', 'connected', 'closed', 'failed']) || (stats && stats.dtlsState),
      selectedCandidatePair: stats && stats.selectedCandidatePair,
      offerVideoCodecs: attempt.offerVideoCodecs, answerVideoCodecs: attempt.answerVideoCodecs,
      inboundVideo: stats && stats.inboundVideo, inboundCodec: stats && stats.inboundCodec,
      video: { readyState: cameraCount(video.readyState, 4), width: cameraCount(video.videoWidth), height: cameraCount(video.videoHeight) }
    };
  }

  function cameraDiagnosticText(video) {
    var report = video._cameraLastFailure || video._cameraSuspendedReport || cameraSnapshot(video);
    return report ? JSON.stringify(report, null, 2) : '';
  }

  function rememberCameraFailure(video, reason) {
    var report = cameraSnapshot(video, reason);
    var previous = video._cameraLastFailure;
    if (report && report.attempt === 2 && previous && previous.attempt === 1) report.previousFailure = previous;
    video._cameraLastFailure = report;
  }

  function resetCameraDiagnostics(video, field) {
    video._cameraDiagnosticGeneration = (video._cameraDiagnosticGeneration || 0) + 1;
    video._cameraLastFailure = null;
    video._cameraSuspendedReport = null;
    field.value = '';
    field.hidden = true;
  }

  function copyCameraDiagnostics(video, field) {
    var report = cameraDiagnosticText(video);
    if (!report) return;
    var generation = video._cameraDiagnosticGeneration;
    function current() { return field.isConnected && video._cameraDiagnosticGeneration === generation; }
    function reveal() {
      if (!current()) return;
      field.value = report;
      field.hidden = false;
      field.focus();
      field.select();
      field.scrollTop = 0;
    }
    try {
      var clipboard = typeof navigator !== 'undefined' && navigator.clipboard;
      if (clipboard && typeof clipboard.writeText === 'function') {
        return clipboard.writeText(report).then(function () {
          if (current()) { field.hidden = true; toast(t('copied')); }
        }, reveal);
      }
    } catch (error) { /* An embedded view can deny access to the clipboard. */ }
    reveal();
  }

  function resetCameraConnection(video) {
    var run = video._cameraRun = (video._cameraRun || 0) + 1;
    if (pendingCameraOffer && pendingCameraOffer.video === video) pendingCameraOffer = null;
    window.clearTimeout(video._cameraTimer);
    window.clearTimeout(video._cameraRequestTimer);
    window.clearInterval(video._cameraStatsTimer);
    video._cameraAttempt = null;
    video._cameraHasFrame = false;
    video._cameraHasPackets = false;
    if (video._cameraAbort) video._cameraAbort.abort();
    video._cameraAbort = null;
    if (video._cameraPeer) {
      video._cameraPeer.ontrack = null;
      video._cameraPeer.onicecandidate = null;
      video._cameraPeer.onicegatheringstatechange = null;
      video._cameraPeer.oniceconnectionstatechange = null;
      video._cameraPeer.close();
      video._cameraPeer = null;
    }
    video.onloadeddata = null;
    video.controls = false;
    video.srcObject = null;
    return run;
  }

  // The stock camera page makes this offer and POSTs it as base64 text to
  // /call/webrtc_local. Handling signaling here gives the card its own responsive
  // video element and a bounded error state instead of an endless loading spinner.
  function connectCamera(video, status, retry, alternateMode) {
    var run = resetCameraConnection(video);
    video._cameraAttempt = { number: alternateMode ? 2 : 1,
      mode: app.mode === 'direct' && !BOOT.deviceCamera ? 'direct' : 'bridge',
      tag: app.tag, started: performance.now(), timings: {}, offerMode: null, offerVideoCodecs: null, answerVideoCodecs: null,
      canRouteCandidate: null, routeCandidateRequested: alternateMode === 'route', routeCandidateApplied: null,
      routeCandidateSkipped: false,
      stats: null, sampledAt: null };
    retry.disabled = true;
    status.parentElement.hidden = false;
    status.closest('.camera-screen').classList.remove('unavailable');
    status.textContent = t('link_connecting');
    var Peer = window.RTCPeerConnection;
    if (!Peer) {
      failCamera(video, status, retry, run, 'camera_no_webrtc');
      return;
    }
    var peer;
    try {
      peer = video._cameraPeer = new Peer({ iceServers: [] });
      peer.addTransceiver('video', { direction: 'sendrecv' });
    } catch (error) {
      failCamera(video, status, retry, run);
      return;
    }
    var settled = false;
    video._cameraRequestTimer = window.setTimeout(function () {
      failCamera(video, status, retry, run, 'camera_ice_failed');
    }, 12000);
    peer.ontrack = function (event) {
      if (video._cameraRun !== run) return;
      video.muted = true;
      video.srcObject = event.streams[0] || new MediaStream([event.track]);
      video.play().catch(function () {
        if (video._cameraRun === run && video._cameraHasFrame) video._cameraState('paused');
      });
    };
    peer.oniceconnectionstatechange = function () {
      if (video._cameraRun !== run) return;
      if (peer.iceConnectionState === 'connected' || peer.iceConnectionState === 'completed') cameraStage(video, 'ice');
      if (peer.iceConnectionState === 'failed' || peer.iceConnectionState === 'closed') {
        if (video._cameraAnswered && retryCamera(video, status, retry, run, 'camera_ice_failed')) return;
        failCamera(video, status, retry, run, 'camera_ice_failed');
      }
    };
    video._cameraAnswered = false;
    video.onloadeddata = function () {
      if (video._cameraRun !== run || !video.videoWidth || video.readyState < 2) return;
      video._cameraHasFrame = true;
      window.clearTimeout(video._cameraTimer);
      window.clearInterval(video._cameraStatsTimer);
      cameraStage(video, 'frame');
      video._cameraState(video.paused ? 'paused' : 'playing');
    };
    function offerReady() {
      if (video._cameraRun !== run || settled || !peer.localDescription) return;
      settled = true;
      window.clearTimeout(video._cameraRequestTimer);
      postCameraOffer(video, peer, status, retry, run, alternateMode);
    }
    // The printer accepts one offer per connection and has no trickle-ICE
    // endpoint. A later interface can provide the only usable LAN candidate.
    peer.onicecandidate = function (event) {
      if (event.candidate === null) offerReady();
    };
    peer.onicegatheringstatechange = function () {
      if (peer.iceGatheringState === 'complete') offerReady();
    };
    peer.createOffer().then(function (offer) {
      if (video._cameraRun !== run) return;
      return peer.setLocalDescription(offer);
    }).then(function () {
      if (peer.iceGatheringState === 'complete') offerReady();
    }).catch(function () {
      failCamera(video, status, retry, run);
    });
  }

  function handleCameraAnswer(message) {
    if (pendingCameraOffer && message.requestId === pendingCameraOffer.id) {
      var accept = pendingCameraOffer.accept;
      pendingCameraOffer = null;
      accept(message.sdp, message.offerRejected === true, message);
    }
  }

  function cameraAlternateMode(video, run, reason) {
    var attempt = video._cameraAttempt;
    if (video._cameraRun !== run || video._cameraHasFrame || !attempt || attempt.number !== 1) return null;
    if (attempt.mode === 'bridge' && attempt.canRouteCandidate && video._cameraAnswered && !video._cameraHasPackets &&
        (reason === 'camera_ice_failed' || reason === 'camera_no_frames')) return 'route';
    return attempt.allowH264 ? 'h264' : null;
  }

  function retryCamera(video, status, retry, run, reason) {
    var mode = cameraAlternateMode(video, run, reason);
    if (!mode) return false;
    rememberCameraFailure(video, reason);
    video._cameraRetryNotice();
    video._cameraState('connecting');
    connectCamera(video, status, retry, mode);
    return true;
  }

  function crealityCameraOffer(sdp) {
    // Creality Print sends one H.264 format from the original dynamic range.
    // Keep its assigned payload number and all transport/session attributes.
    var lines = sdp.split(/\r?\n/);
    var media = lines.filter(function (line) { return line.startsWith('m='); });
    if (media.length !== 1 || !media[0].startsWith('m=video ')) return sdp;
    var fields = media[0].split(/\s+/);
    var formats = fields.slice(3);
    var h264 = lines.map(function (line) { return /^a=rtpmap:(\d+) H264\/90000$/i.exec(line); })
      .filter(Boolean).map(function (match) { return match[1]; });
    var payload = formats.find(function (id) {
      return Number(id) >= 96 && Number(id) <= 127 && h264.includes(id);
    });
    if (!payload || formats.length === 1) return sdp;
    lines[lines.indexOf(media[0])] = fields.slice(0, 3).concat(payload).join(' ');
    return lines.filter(function (line) {
      var codec = /^a=(?:rtpmap|fmtp|rtcp-fb):(\d+)(?:\s|$)/i.exec(line);
      return !codec || codec[1] === payload;
    }).join('\r\n');
  }

  var deviceCameraKeySet = Date.now();

  function exchangeDeviceCamera(video, run, sdp, routeCandidate, accept, failed) {
    var device = BOOT.deviceCamera;
    var target = parseAddress(device.address);
    var base = window.location.pathname;
    function selected() { return target && target.host === app.host && target.httpPort === app.httpPort; }
    function current() { return video._cameraRun === run && selected(); }
    function request(path, body, key, done) {
      if (!current()) return;
      var xhr = new XMLHttpRequest();
      video._cameraAbort = xhr;
      xhr.open('POST', base + path);
      xhr.timeout = 15000;
      xhr.setRequestHeader('Content-Type', 'application/json');
      if (key) xhr.setRequestHeader('X-Creality-Camera-Key', key);
      xhr.onload = function () {
        if (!current()) return;
        var result;
        try { result = JSON.parse(xhr.responseText); } catch (error) { result = {}; }
        done(xhr.status, result || {});
      };
      xhr.onerror = xhr.ontimeout = function () {
        // An interrupted request may have reached the camera. Never repeat it automatically.
        device.key = '';
        if (current()) failed(false);
      };
      xhr.send(JSON.stringify(body));
    }
    function renew(send) {
      request('/camera-key', {}, '', function (status, result) {
        if (status !== 200 || !/^[0-9a-f]{48}$/.test(result.key || '')) { failed(false); return; }
        device.key = result.key;
        deviceCameraKeySet = Date.now();
        send(false);
      });
    }
    function send(allowRenew) {
      var key = device.key;
      device.key = '';
      request('/camera', { sdp: sdp, routeCandidate: routeCandidate }, key, function (status, result) {
        if (status === 409 && allowRenew) { renew(send); return; }
        if (status !== 200) { device.key = ''; failed(false); return; }
        device.key = /^[0-9a-f]{48}$/.test(result.key || '') ? result.key : '';
        deviceCameraKeySet = Date.now();
        accept(result.sdp, result.offerRejected === true, result);
      });
    }
    if (typeof XMLHttpRequest === 'undefined' || !selected() || !/^\/device\/[0-9a-f]{32}$/.test(base)) {
      failed(false);
      return;
    }
    if (!device.key || Date.now() - deviceCameraKeySet >= 14 * 60 * 1000) renew(send);
    else send(true);
  }

  function postCameraOffer(video, peer, status, retry, run, alternateMode) {
    var sdp = peer.localDescription && peer.localDescription.sdp;
    if (typeof sdp !== 'string' || sdp.length > 65536) {
      failCamera(video, status, retry, run);
      return;
    }
    // Full offer first. A second offer changes either the codec set or the
    // bridge's local candidate, never both.
    var attempt = video._cameraAttempt;
    var alternate = alternateMode === 'route' ? sdp : crealityCameraOffer(sdp);
    var different = alternate !== sdp;
    if (alternateMode === 'h264' && !different) {
      failCamera(video, status, retry, run, video._cameraLastFailure && video._cameraLastFailure.failure);
      return;
    }
    attempt.allowH264 = !alternateMode && different;
    if (alternateMode === 'h264') sdp = alternate;
    var signalError = attempt.mode === 'bridge' ? 'camera_signaling_failed' : 'camera_direct_failed';
    function signalFailed(receivedReply) {
      if (receivedReply && retryCamera(video, status, retry, run, signalError)) return;
      failCamera(video, status, retry, run, signalError);
    }
    function reportOffer(mode) {
      if (video._cameraRun !== run) return;
      attempt.offerMode = mode;
      attempt.offerVideoCodecs = cameraDescriptionCodecs(sdp);
      cameraStage(video, 'offer');
    }
    video._cameraRequestTimer = window.setTimeout(function () {
      failCamera(video, status, retry, run, signalError);
    }, 18000);
    function accept(answerSdp, receivedReply, metadata) {
      if (video._cameraRun !== run) return;
      if (metadata) {
        if (typeof metadata.canRouteCandidate === 'boolean') attempt.canRouteCandidate = metadata.canRouteCandidate;
        if (typeof metadata.routeCandidateApplied === 'boolean') attempt.routeCandidateApplied = metadata.routeCandidateApplied;
      }
      if (alternateMode === 'route') {
        if (metadata && metadata.routeCandidateSkipped === true) {
          attempt.routeCandidateSkipped = true;
          failCamera(video, status, retry, run, video._cameraLastFailure && video._cameraLastFailure.failure);
          return;
        }
        if (attempt.routeCandidateApplied !== true) { failCamera(video, status, retry, run, signalError); return; }
        attempt.timings.offer = queuedAt;
        reportOffer('routed-full');
      }
      if (typeof answerSdp !== 'string' || !answerSdp.length || answerSdp.length > 65536) {
        signalFailed(receivedReply);
        return;
      }
      video._cameraAttempt.answerVideoCodecs = cameraDescriptionCodecs(answerSdp);
      cameraStage(video, 'answerReceived');
      peer.setRemoteDescription({ type: 'answer', sdp: answerSdp }).then(function () {
        if (video._cameraRun !== run) return;
        video._cameraAnswered = true;
        cameraStage(video, 'answer');
        window.clearTimeout(video._cameraRequestTimer);
        retry.disabled = false;
        if (!video._cameraHasFrame && typeof peer.getStats === 'function') {
          var collecting = false;
          var statsTimer = window.setInterval(function () {
            if (collecting || video._cameraRun !== run || video._cameraHasFrame) return;
            collecting = true;
            Promise.resolve().then(function () {
              if (video._cameraRun === run && !video._cameraHasFrame) return peer.getStats();
              return null;
            }).then(function (stats) {
              collecting = false;
              if (!stats || video._cameraRun !== run) return;
              var attempt = video._cameraAttempt;
              attempt.stats = cameraStatsSummary(stats);
              attempt.sampledAt = performance.now();
              var inbound = attempt.stats.inboundVideo;
              if (inbound && !video._cameraHasPackets && [inbound.packetsReceived, inbound.bytesReceived,
                inbound.framesReceived, inbound.framesDecoded, inbound.keyFramesDecoded].some(function (count) { return count > 0; })) {
                video._cameraHasPackets = true;
                cameraStage(video, 'bytes');
              }
            }).catch(function () { window.clearInterval(statsTimer); });
          }, 500);
          video._cameraStatsTimer = statsTimer;
        }
        function frameTimeout() {
          if (video._cameraHasFrame || video._cameraRun !== run) return;
          var connected = peer.iceConnectionState === 'connected' || peer.iceConnectionState === 'completed';
          var reason = video._cameraHasPackets ? 'camera_decode_failed' : connected ? 'camera_no_frames' : 'camera_ice_failed';
          if (!retryCamera(video, status, retry, run, reason)) failCamera(video, status, retry, run, reason);
        }
        if (!video._cameraHasFrame) video._cameraTimer = window.setTimeout(function () {
          if (video._cameraHasFrame || video._cameraRun !== run) return;
          video._cameraState('waiting', 'camera_waiting_frame');
          video._cameraTimer = window.setTimeout(function () {
            // A stream with video packets may be waiting for the next keyframe.
            if (video._cameraHasPackets) video._cameraTimer = window.setTimeout(frameTimeout, 48000);
            else frameTimeout();
          }, 12000);
        }, 8000);
      }, function () { signalFailed(true); });
    }
    var offerMode = alternateMode === 'h264' ? 'h264-only' : 'unmodified';
    var queuedAt = Math.round(performance.now() - attempt.started);
    if (app.mode === 'bridge') {
      var id = ++cameraRequestId;
      pendingCameraOffer = { id: id, video: video, accept: accept };
      bridge.post({ type: 'camera_offer', tag: app.tag, requestId: id, sdp: sdp, routeCandidate: alternateMode === 'route' });
      if (alternateMode !== 'route') reportOffer(offerMode);
      return;
    }
    if (BOOT.deviceCamera) {
      if (alternateMode !== 'route') reportOffer(offerMode);
      exchangeDeviceCamera(video, run, sdp, alternateMode === 'route', accept, signalFailed);
      return;
    }
    if (typeof fetch !== 'function') { failCamera(video, status, retry, run, signalError); return; }
    var controller = typeof AbortController === 'undefined' ? null : new AbortController();
    video._cameraAbort = controller;
    var request = {
      method: 'POST',
      redirect: 'error',
      headers: { 'Content-Type': 'text/plain' },
      body: btoa(JSON.stringify({ type: 'offer', sdp: sdp }))
    };
    if (controller) request.signal = controller.signal;
    var receivedReply = false;
    var signaling = fetch('http://' + urlHost(app.host) + ':' + printerOptions().webrtcPort + '/call/webrtc_local', request);
    reportOffer(offerMode);
    signaling.then(function (response) {
      receivedReply = true;
      if (!response.ok) throw new Error('camera request failed');
      var length = Number(response.headers.get('content-length'));
      if (length > 262144) throw new Error('camera answer too large');
      if (!response.body || !response.body.getReader) {
        return response.text().then(function (body) {
          if (body.length > 262144) throw new Error('camera answer too large');
          return body;
        });
      }
      var reader = response.body.getReader();
      var encoded = '';
      function readNext() {
        return reader.read().then(function (chunk) {
          if (chunk.done) return encoded;
          if (encoded.length + chunk.value.length > 262144) {
            reader.cancel();
            throw new Error('camera answer too large');
          }
          for (var i = 0; i < chunk.value.length; i += 1) encoded += String.fromCharCode(chunk.value[i]);
          return readNext();
        });
      }
      return readNext();
    }).then(function (encoded) {
      if (video._cameraRun !== run) return;
      var text = encoded.trim();
      var answer = JSON.parse(text.charAt(0) === '{' ? text : atob(text));
      if (answer.type !== 'answer' || typeof answer.sdp !== 'string' || answer.sdp.length > 65536) {
        throw new Error('camera answer missing');
      }
      accept(answer.sdp, true);
    }).catch(function () {
      signalFailed(receivedReply);
    });
  }

  function failCamera(video, status, retry, run, reason) {
    if (video._cameraRun !== run) return;
    rememberCameraFailure(video, reason || 'camera_unavailable');
    resetCameraConnection(video);
    video._cameraState('failed', reason || 'camera_unavailable');
  }

  function cameraTools(view) {
    if (!view.camera || !app.cameraOn) return [];
    var tools = [h('button', { class: 'btn small', type: 'button', text: t('btn_camera_hide'), onclick: function () {
      app.cameraOn = false;
      app.cameraSelection = null;
      render();
    } })];
    if (view.camera === 'webrtc') tools.push(printerPlayerButton(view));
    return tools;
  }

  // ---- temperatures ----------------------------------------------------------------

  function heaters(view) {
    return [['nozzle', view.nozzle, true], ['bed', view.bed, true], ['chamber', view.chamber, false]]
      .filter(function (row) { return row[1]; })
      .map(function (row) { return { kind: row[0], heater: row[1], settable: row[2] }; });
  }

  // A target typed in place; Enter asks before anything is heated.
  function targetField(kind, heater, online) {
    var field = h('input', {
      class: 'field target', type: 'number', inputmode: 'numeric', min: '0', max: String(heater.max), step: '1',
      value: String(heater.target || 0), disabled: !online, 'aria-label': t('temp_' + kind) + ', ' + t('heat_field'),
      onkeydown: function (event) {
        if (event.key === 'Enter') { event.preventDefault(); askHeat(kind, field.value); }
        if (event.key === 'Escape') { field.value = String(heater.target || 0); field.blur(); }
      },
      onchange: function () { askHeat(kind, field.value); }
    });
    return field;
  }

  // The temperatures of the last ten minutes, for the chart of the Mainsail and Fluidd looks.
  window.setInterval(function () {
    if (app.link !== 'online' || document.hidden) return;
    var sample = P.temperatureSample(app.status, Date.now());
    if (sample.nozzle === null && sample.bed === null && sample.chamber === null) return;
    app.chart.push(sample);
    if (app.chart.length > CHART_SAMPLES) app.chart.splice(0, app.chart.length - CHART_SAMPLES);
    redrawChart();
  }, CHART_SAMPLE_MS);

  function chart() {
    return h('canvas', { class: 'chart', role: 'img', 'aria-label': t('temps_title') });
  }

  function trackChart(main) {
    var canvas = main.hidden ? null : main.querySelector('.chart');
    if (canvas === chartCanvas) return;
    if (chartObserver && chartCanvas) chartObserver.unobserve(chartCanvas);
    chartCanvas = canvas;
    if (chartObserver && canvas) chartObserver.observe(canvas);
    redrawChart();
  }

  function redrawChart() {
    var canvas = chartCanvas;
    if (!canvas || !canvas.isConnected || !canvas.clientWidth) return;
    var context = canvas.getContext('2d');
    if (!context) return;
    var full = canvas.clientWidth;
    var tall = canvas.clientHeight;
    var ratio = window.devicePixelRatio || 1;
    var pixelsWide = Math.round(full * ratio);
    var pixelsHigh = Math.round(tall * ratio);
    if (canvas.width !== pixelsWide) canvas.width = pixelsWide;
    if (canvas.height !== pixelsHigh) canvas.height = pixelsHigh;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, full, tall);
    var style = window.getComputedStyle(document.documentElement);
    var canvasStyle = window.getComputedStyle(canvas);
    var colour = function (name) { return style.getPropertyValue(name).trim() || '#888'; };
    var now = app.chart.length ? app.chart[app.chart.length - 1].at : Date.now();
    var first = app.chart.length ? app.chart[0].at : now;
    var span = Math.max(60000, Math.min(CHART_SAMPLES * CHART_SAMPLE_MS, now - first));
    var since = now - span;
    var samples = app.chart.filter(function (sample) { return sample.at >= since; });
    var series = ['nozzle', 'bed', 'chamber'].map(function (key) {
      return { key: key, range: P.temperatureRange(samples, key) };
    }).filter(function (lane) { return lane.range; });
    if (!series.length) return;
    var left = 53;
    var right = full - 5;
    var width = right - left;
    var laneHeight = (tall - 18) / series.length;
    if (width <= 0 || laneHeight < 32) return;
    context.font = '11px ' + (canvasStyle.fontFamily || 'sans-serif');
    function xAt(time) { return left + ((time - since) / span) * width; }
    series.forEach(function (lane, index) {
      var top = Math.round(index * laneHeight) + 17.5;
      var bottom = Math.round((index + 1) * laneHeight) - 6.5;
      var low = lane.range[0];
      var high = lane.range[1];
      var ink = colour('--' + lane.key);
      function yAt(value) { return bottom - ((value - low) / (high - low)) * (bottom - top); }
      context.fillStyle = canvasStyle.color;
      context.fillText(Math.round(high) + ' °C', 4, top + 4);
      context.fillText(Math.round(low) + ' °C', 4, bottom + 4);
      context.fillStyle = ink;
      context.fillText(t('temp_' + lane.key), left + 2, top - 5);
      context.strokeStyle = canvasStyle.borderTopColor;
      context.lineWidth = 1;
      context.beginPath();
      [top, (top + bottom) / 2, bottom].forEach(function (y) {
        context.moveTo(left, y); context.lineTo(right, y);
      });
      context.stroke();
      function trace(key, dashed) {
        context.beginPath();
        context.setLineDash(dashed ? [4, 3] : []);
        context.strokeStyle = ink;
        context.lineWidth = dashed ? 1 : 1.8;
        var last = null;
        samples.forEach(function (sample) {
          var value = sample[key];
          if (!Number.isFinite(value) || value < low || value > high) {
            last = null;
            return;
          }
          var x = xAt(sample.at);
          var y = yAt(value);
          if (last !== null && sample.at - last <= CHART_SAMPLE_MS * 3) context.lineTo(x, y);
          else {
            context.moveTo(x - 1, y);
            context.lineTo(x, y);
          }
          last = sample.at;
        });
        context.stroke();
      }
      if (lane.key !== 'chamber') trace(lane.key + 'Target', true);
      trace(lane.key, false);
    });
    context.fillStyle = canvasStyle.color;
    var latest = clockTime(new Date(now));
    context.fillText(clockTime(new Date(since)), left, tall - 2);
    context.fillText(latest, right - context.measureText(latest).width, tall - 2);
  }

  // ---- fans, light, speed --------------------------------------------------------------

  function setFan(fan, on) {
    var request = P.requests.fanSwitch(fan.id, on);
    sendControl(request, Object.keys(request.params)[0], on ? 1 : 0);
  }

  function setFanSpeed(fan, percent) {
    var field = { model: 'modelFanPct', 'case': 'caseFanPct', auxiliary: 'auxiliaryFanPct' }[fan.id];
    var value = Math.max(0, Math.min(100, Math.round(percent)));
    sendControl(P.requests.fanSpeed(fan.id, value), field, value, 1);
  }

  function setLight(on) { send(P.requests.light(on)); }

  function setSpeed(percent) {
    var value = Math.max(P.SPEED_MIN, Math.min(P.SPEED_MAX, Math.round(percent)));
    sendControl(P.requests.speed(value), 'curFeedratePct', value);
  }

  // A slider that sends when it is let go, not on every step of the drag.
  function slider(value, min, max, label, disabled, onset) {
    var shown = h('span', { class: 'slider-value', text: value + '%' });
    var range = h('input', {
      class: 'range', type: 'range', min: String(min), max: String(max), step: '1', value: String(value),
      'aria-label': label, disabled: disabled,
      oninput: function () { shown.textContent = range.value + '%'; },
      onchange: function () { onset(Number(range.value)); }
    });
    range.style.setProperty('--at', ((range.value - min) / (max - min) * 100) + '%');
    range.addEventListener('input', function () { range.style.setProperty('--at', ((range.value - min) / (max - min) * 100) + '%'); });
    return h('div', { class: 'slider' }, [range, shown]);
  }

  function askFanSpeed(fan) {
    var control = slider(fan.percent, 0, 100, t('fan_' + fan.id), false, function () {});
    var range = control.querySelector('input');
    confirm({
      title: t('fan_' + fan.id),
      lines: [t('fan_speed_text')],
      body: control,
      action: t('btn_confirm_apply'),
      onConfirm: function () { setFanSpeed(fan, Number(range.value)); }
    });
  }

  // ---- moving the head ------------------------------------------------------------------

  // Why the head cannot move now, or '' when it can.
  function moveBlock(view, online, axis) {
    if (!online) return t('not_connected');
    if (!view.canMove) return t('move_busy');
    if (axis && view.homed && !view.homed[axis]) return t('move_home_first');
    return '';
  }

  function moveBy(axis, distance) {
    var view = P.view(app.status);
    var block = moveBlock(view, app.link === 'online', axis);
    if (block) { toast(block, 'bad'); return; }
    send(P.requests.move(axis, distance));
  }

  function moveAxis(axis, direction) { moveBy(axis, direction * app.step); }

  function homeAxes(which) {
    var view = P.view(app.status);
    var block = moveBlock(view, app.link === 'online', '');
    if (block) { toast(block, 'bad'); return; }
    send(P.requests.home(which));
  }

  function stepPicker(steps) {
    if (steps.indexOf(app.step) === -1) app.step = steps[Math.min(1, steps.length - 1)];
    return h('div', { class: 'steps', role: 'radiogroup', 'aria-label': t('move_step') }, steps.map(function (step) {
      return h('button', { class: 'step' + (step === app.step ? ' on' : ''), type: 'button', role: 'radio',
                           'aria-checked': step === app.step ? 'true' : 'false',
                           onclick: function () { app.step = step; render(); }, text: String(step) });
    }));
  }

  function positionText(view, axis) {
    if (!view.position) return '—';
    var value = view.position[axis];
    return (Math.round(value * 10) / 10).toFixed(axis === 'z' ? 2 : 1);
  }

  // ---- filament ------------------------------------------------------------------

  function slotKey(box, slot) { return box.kind + ':' + box.boxId + ':' + slot.id; }

  function selectedSlot(view) {
    var found = null;
    view.boxes.forEach(function (box) {
      box.slots.forEach(function (slot) { if (slot.present && slotKey(box, slot) === app.slot) found = { box: box, slot: slot }; });
    });
    return found;
  }

  function askFeed(box, slot, load) {
    var connection = printerConnection;
    var expected = P.feedSlotIdentity(app.status, box.boxId, slot.id);
    var block = feedBlock(P.view(app.status), isCurrentPrinter(connection)) || P.externalFeedBlock(app.status, box.boxId, slot.id, load);
    if (block || !expected) { toast(t(block || 'state_changed'), 'bad'); return; }
    var name = (box.kind === 'cfs' ? t('cfs_title', { number: box.number }) + ' · ' + String.fromCharCode(65 + slot.id) : t('cfs_external')) +
      (slot.material ? ' · ' + slot.material : '');
    confirm({
      title: t(load ? 'confirm_feed_in_title' : 'confirm_feed_out_title'),
      lines: [name, t(load ? 'confirm_feed_in_text' : 'confirm_feed_out_text')],
      action: t(load ? 'btn_feed_in' : 'btn_feed_out'),
      onConfirm: function () {
        var reason = feedBlock(P.view(app.status), isCurrentPrinter(connection)) || P.externalFeedBlock(app.status, box.boxId, slot.id, load);
        if (reason || !feedTargetIsCurrent(connection, box.boxId, slot.id, expected)) {
          toast(t(reason || 'state_changed'), 'bad');
          return;
        }
        sendFeed(connection, box.boxId, slot.id, expected, load);
      }
    });
  }

  var materialEditor = null;
  var filamentChoicesRequest = 0;
  var MATERIAL_COLORS = ['#FFFFFF', '#A0A6AE', '#4C535D', '#23252A', '#DD3344', '#F58832',
                         '#F4CF3B', '#5BC255', '#25B5AF', '#3B81DD', '#864DCF', '#F48DB8'];

  function materialEditorReason(editor) {
    if (app.link !== 'online') return 'not_connected';
    if (pendingRfid) return rfidLockReason();
    var reason = P.materialEditReason(app.status, editor.boxId, editor.slotId);
    if (reason || editor.patch) return reason;
    var current = P.materialSlot(app.status, editor.boxId, editor.slotId);
    return P.materialMatches(current, editor.original) ? '' : 'slot_edit_changed';
  }

  function stopMaterialWait(editor) {
    editor.timers.forEach(function (timer) { window.clearTimeout(timer); });
    editor.timers = [];
    editor.patch = null;
  }

  function showMaterialEditorState(editor, messageKey) {
    var reason = materialEditorReason(editor);
    var blocked = Boolean(reason || editor.patch);
    editor.fields.disabled = blocked;
    if (editor.save) editor.save.disabled = blocked;
    editor.feedback.textContent = messageKey ? t(messageKey) : reason ? t(reason) : '';
  }

  function rejectMaterialEdit(code) {
    if (!materialEditor || !materialEditor.patch) return false;
    var known = ['slot_edit_busy', 'slot_edit_locked', 'slot_edit_unavailable', 'rfid_preloading', 'not_connected'];
    stopMaterialWait(materialEditor);
    showMaterialEditorState(materialEditor, known.indexOf(code) >= 0 ? code : 'slot_edit_invalid');
    return true;
  }

  function updateMaterialEditor(message) {
    var editor = materialEditor;
    if (!editor) return;
    if (editor.patch) {
      if (P.hasSpoolList(message) && P.materialMatches(P.materialSlot(message, editor.boxId, editor.slotId), editor.patch)) {
        closeDialog();
        toast(t('slot_edit_saved'), 'ok');
      } else if (message && message.modifyMaterial === 0 && app.status.boxsInfo &&
                 (app.status.boxsInfo.cfsName || app.status.boxsInfo.name) === 'MF050') {
        stopMaterialWait(editor);
        showMaterialEditorState(editor, 'slot_edit_firmware_rejected');
      }
    } else {
      var reason = materialEditorReason(editor);
      if (reason !== editor.lastReason) {
        editor.lastReason = reason;
        showMaterialEditorState(editor);
        ensureFilamentChoices(editor);
      }
    }
  }

  function ensureFilamentChoices(editor) {
    if (editor.lastReason || editor.choicesStarted || !isCurrentPrinter(editor.connection)) return;
    editor.choicesStarted = true;
    readPrinterCatalog(false);
    updateFilamentChoices();
    if (app.mode === 'bridge') {
      editor.choicesRequest = ++filamentChoicesRequest;
      bridge.post({ type: 'filament_choices', tag: app.tag, requestId: editor.choicesRequest });
    }
  }

  function updateFilamentChoices(requestId, choices) {
    var editor = materialEditor;
    if (!editor || !isCurrentPrinter(editor.connection)) return;
    if (requestId !== undefined) {
      if (editor.choicesRequest !== requestId) return;
      editor.choicesRequest = null;
      editor.orcaProfiles = P.filamentCatalog(choices, 'orca', false) || [];
    }
    var printer = printerCatalog ? printerCatalog.profiles : [];
    var selected = editor.profileChoice.value;
    editor.profiles = new Map();
    editor.profileChoice.textContent = '';
    editor.profileChoice.appendChild(h('option', { value: '', text: t('slot_catalog_manual') }));
    [[printer, 'slot_catalog_printer'], [editor.orcaProfiles, 'slot_catalog_orca']].forEach(function (group) {
      if (!group[0].length) return;
      var options = group[0].slice().sort(function (a, b) {
        return a.vendor.localeCompare(b.vendor) || a.type.localeCompare(b.type) || a.name.localeCompare(b.name);
      }).map(function (profile) {
        var id = JSON.stringify(profile);
        editor.profiles.set(id, profile);
        var range = '';
        if (profile.minTemp !== null && profile.maxTemp !== null) range = profile.minTemp + '–' + profile.maxTemp;
        else if (profile.minTemp !== null) range = '≥' + profile.minTemp;
        else if (profile.maxTemp !== null) range = '≤' + profile.maxTemp;
        var label = [profile.vendor, profile.type, profile.name, range ? range + ' °C' : ''].filter(Boolean).join(' · ');
        return h('option', { value: id, text: label });
      });
      editor.profileChoice.appendChild(h('optgroup', { label: t(group[1]) }, options));
    });
    editor.profileChoice.value = editor.profiles.has(selected) ? selected : '';
    editor.catalogStatus.textContent = printerCatalog && printerCatalog.state !== 'ready'
      ? t('slot_catalog_' + printerCatalog.state) : '';
    editor.catalogRetry.hidden = !printerCatalog || printerCatalog.state !== 'unavailable';
    editor.updateSuggestions();
  }

  function openMaterialEditor(box, slot) {
    var values = { vendor: slot.vendor, type: slot.material, name: slot.name, color: slot.color,
                   minTemp: slot.minTemp ?? null, maxTemp: slot.maxTemp ?? null, pressure: slot.pressure ?? null };
    var editor = { boxId: box.boxId, slotId: slot.id, original: values, patch: null, timers: [],
                   connection: printerConnection, orcaProfiles: [], profiles: new Map(), manualType: false };
    var controls = editor.controls = {};
    function field(key, label, attrs) {
      var current = values[key];
      controls[key] = h('input', Object.assign({ class: 'field', type: 'text', value: current === null ? '' : current }, attrs));
      return h('label', { class: 'material-field' }, [h('span', { text: t(label) }), controls[key]]);
    }
    var picker = h('input', { class: 'material-color-picker', type: 'color', value: slot.color || '#FFFFFF',
                             'aria-label': t('slot_edit_color'), oninput: function () { setColor(picker.value); } });
    function setColor(value) {
      controls.color.value = value.toUpperCase();
      picker.value = value;
      updatePalette();
    }
    function updatePalette() {
      var value = controls.color.value.trim().toUpperCase();
      if (/^#?[0-9A-F]{6}$/.test(value)) picker.value = '#' + value.replace(/^#/, '');
      swatches.forEach(function (swatch, index) {
        swatch.setAttribute('aria-pressed', ('#' + value.replace(/^#/, '')) === MATERIAL_COLORS[index] ? 'true' : 'false');
      });
    }
    var colorInput = field('color', 'slot_edit_hex', { maxlength: 7, spellcheck: 'false', placeholder: '#RRGGBB', oninput: updatePalette });
    var swatches = MATERIAL_COLORS.map(function (value) {
      return h('button', { class: 'material-swatch', type: 'button', title: value, 'aria-label': value,
                           vars: { '--paint': value }, onclick: function () { setColor(value); } });
    });
    updatePalette();
    var temp = { type: 'number', min: 0, max: 350, step: 'any' };
    editor.profileChoice = h('select', { class: 'field', onchange: function () {
      var profile = editor.profiles.get(editor.profileChoice.value);
      if (!profile) return;
      editor.manualType = false;
      controls.type.value = profile.type;
      if (profile.vendor) controls.vendor.value = profile.vendor;
      controls.name.value = profile.name;
      if (profile.minTemp !== null) controls.minTemp.value = profile.minTemp;
      if (profile.maxTemp !== null) controls.maxTemp.value = profile.maxTemp;
      editor.updateSuggestions();
    } });
    editor.catalogStatus = h('small', { class: 'material-catalog-status', role: 'status' });
    editor.catalogRetry = h('button', { class: 'btn', type: 'button', hidden: true, text: t('slot_catalog_retry'),
      onclick: function () { readPrinterCatalog(true); updateFilamentChoices(); } });
    var brands = h('datalist', { id: 'material-catalog-brands' });
    var names = h('datalist', { id: 'material-catalog-names' });
    var typeChoice = h('select', { id: 'material-catalog-types', class: 'field',
      'aria-label': t('slot_catalog_type_choice'), onchange: function () {
      editor.manualType = typeChoice.value === '';
      controls.type.value = editor.manualType ? editor.manualTypeDraft ?? controls.type.value : typeChoice.value;
      editor.profileChoice.value = '';
      editor.updateSuggestions();
      if (editor.manualType) controls.type.focus();
    } });
    function options(list, entries) {
      var sorted = Array.from(new Set(entries.filter(Boolean))).sort(function (a, b) { return a.localeCompare(b); });
      sorted.forEach(function (value) { list.appendChild(h('option', { value: value, text: value })); });
    }
    editor.updateSuggestions = function () {
      var profiles = Array.from(editor.profiles.values());
      var type = controls.type.value.trim();
      var vendor = controls.vendor.value.trim();
      var observed = P.boxes(app.status.boxsInfo).flatMap(function (box) {
        return box.slots.map(function (slot) { return slot.material; });
      });
      var available = profiles.map(function (profile) { return profile.type; }).concat(observed, values.type);
      typeChoice.textContent = '';
      typeChoice.appendChild(h('option', { value: '', text: t('slot_edit_other_type') }));
      options(typeChoice, available);
      typeChoice.value = editor.manualType ? '' : type;
      controls.type.hidden = !editor.manualType;
      brands.textContent = '';
      names.textContent = '';
      var sameType = profiles.filter(function (profile) { return !type || profile.type.toLowerCase() === type.toLowerCase(); });
      options(brands, sameType.map(function (profile) { return profile.vendor; }));
      options(names, sameType.filter(function (profile) {
        return !vendor || profile.vendor.toLowerCase() === vendor.toLowerCase();
      }).map(function (profile) { return profile.name; }));
    };
    function markManual(event) {
      editor.profileChoice.value = '';
      if (event.target === controls.type) editor.manualTypeDraft = controls.type.value;
      if (event.target === controls.type || event.target === controls.vendor) editor.updateSuggestions();
    }
    var vendorField = field('vendor', 'slot_edit_brand', { maxlength: 40, list: 'material-catalog-brands', oninput: markManual });
    vendorField.appendChild(brands);
    controls.type = h('input', { class: 'field', type: 'text', value: values.type, hidden: true,
      'aria-label': t('slot_edit_other_type'), maxlength: 40, oninput: markManual });
    var typeField = h('div', { class: 'material-field' }, [
      h('label', { for: 'material-catalog-types', text: t('slot_edit_type') }), typeChoice, controls.type
    ]);
    var nameField = field('name', 'slot_edit_profile', { maxlength: 60, 'data-wide': true,
      list: 'material-catalog-names', oninput: markManual });
    nameField.appendChild(names);
    editor.fields = h('fieldset', { class: 'material-fields' }, [
      h('div', { class: 'material-catalog' }, [
        h('label', { class: 'material-field' }, [h('span', { text: t('slot_catalog_title') }), editor.profileChoice]),
        h('div', { class: 'material-catalog-feedback' }, [editor.catalogStatus, editor.catalogRetry])
      ]),
      vendorField, typeField, nameField,
      h('div', { class: 'material-colors' }, [h('div', { class: 'material-palette' }, swatches),
        h('div', { class: 'material-custom-color' }, [colorInput, picker])]),
      field('minTemp', 'slot_edit_temp_min', temp), field('maxTemp', 'slot_edit_temp_max', temp),
      field('pressure', 'slot_edit_pressure', { type: 'number', min: 0, max: 2, step: 'any', 'data-wide': true })
    ]);
    editor.feedback = h('div', { class: 'material-feedback', role: 'status' });

    function saveMaterial() {
      if (editor.patch || materialEditorReason(editor)) return false;
      var input = {};
      if (Object.keys(controls).some(function (key) { return !controls[key].validity.valid; })) {
        showMaterialEditorState(editor, 'slot_edit_invalid');
        return false;
      }
      Object.keys(controls).forEach(function (key) { input[key] = controls[key].value; });
      var changes = P.materialPatch(slot, input, app.status);
      if (!changes) {
        showMaterialEditorState(editor, 'slot_edit_invalid');
        return false;
      }
      if (!Object.keys(changes).length) return true;
      var request = app.mode === 'direct' ? P.materialWriteRequest(editor.boxId, editor.slotId, changes, app.status) :
        P.requests.editMaterial(editor.boxId, editor.slotId, changes);
      if (!request) {
        showMaterialEditorState(editor, 'slot_edit_unavailable');
        return false;
      }
      if (!send(request)) return false;
      editor.patch = changes;
      showMaterialEditorState(editor, 'slot_edit_saving');
      [350, 1800].forEach(function (delay) {
        editor.timers.push(window.setTimeout(function () { channel.send(P.requests.slots()); }, delay));
      });
      editor.timers.push(window.setTimeout(function () {
        stopMaterialWait(editor);
        showMaterialEditorState(editor, 'slot_edit_timeout');
      }, 7000));
      return false;
    }

    var location = box.kind === 'external' ? t('cfs_external_short') :
      t('cfs_title', { number: box.number }) + ' · ' + String.fromCharCode(65 + slot.id);
    editor.lastReason = materialEditorReason(editor);
    editor.save = confirm({
      title: t('slot_edit_title', { slot: location }), dialogClass: 'material-dialog', cancelText: t('btn_close'),
      action: t('slot_edit_save'), submits: true, onConfirm: saveMaterial,
      onClose: function () { stopMaterialWait(editor); materialEditor = null; },
      body: h('div', {}, [editor.fields, editor.feedback])
    });
    materialEditor = editor;
    showMaterialEditorState(editor);
    updateFilamentChoices();
    ensureFilamentChoices(editor);
  }

  function askRfid(box, slot) {
    var connection = printerConnection;
    var revision = app.resourceRevisions.slots;
    var identity = P.rfidSlotIdentity(app.status, box.boxId, slot.id);
    var block = rfidActionBlock(P.view(app.status), isCurrentPrinter(connection));
    if (block || !rfidTargetIsCurrent(connection, box.boxId, slot.id, identity, revision)) {
      toast(t(block || 'state_changed'), 'bad');
      return;
    }
    var location = t('cfs_title', { number: box.number }) + ' · ' + String.fromCharCode(65 + slot.id);
    confirm({
      title: t('rfid_scan_slot', { slot: location }),
      lines: [t('rfid_confirm_motion')],
      action: t('rfid_scan_action'),
      onConfirm: function () { sendRfid(connection, box.boxId, slot.id, identity, revision); }
    });
  }

  function rfidSlotButton(box, slot, block) {
    if (box.kind !== 'cfs') return null;
    var letter = String.fromCharCode(65 + slot.id);
    var label = t('rfid_scan_slot', { slot: t('cfs_title', { number: box.number }) + ' · ' + letter });
    var waiting = rfidPendingKey() === box.boxId + ':' + slot.id;
    var identity = P.rfidSlotIdentity(app.status, box.boxId, slot.id);
    var reason = waiting ? 'rfid_waiting' : !identity ? 'rfid_unavailable' : block;
    return h('button', {
      class: 'slot-rfid', type: 'button', text: letter, title: reason ? label + ' · ' + t(reason) : label,
      'aria-label': reason ? label + ' · ' + t(reason) : label,
      'aria-disabled': Boolean(reason) ? 'true' : null,
      'aria-busy': waiting ? 'true' : null,
      onclick: function () { if (!reason) askRfid(box, slot); }
    });
  }

  // The letter rescans RFID, the tile selects the spool, and the pencil opens settings.
  function slotTile(box, slot, rfidBlock) {
    var meta = h('div', { class: 'slot-meta' },
      slot.present && slot.percent !== null ? h('span', { class: 'slot-level', text: slot.percent + '%' }) : null);
    var rfid = rfidSlotButton(box, slot, rfidBlock);
    var pencil = slot.present || slot.editStatus === 2
      ? iconButton('pencil', t('slot_edit_button'), function () { openMaterialEditor(box, slot); }, { class: 'slot-pencil' }) : null;
    if (!slot.present) {
      return h('div', { class: 'slot-frame' }, [h('div', { class: 'slot empty' }, [
        meta, h('div', { class: 'spool empty', 'aria-hidden': 'true' }),
        h('div', { class: 'slot-note', text: t('cfs_empty') })
      ]), rfid, pencil]);
    }
    var key = slotKey(box, slot);
    return h('div', { class: 'slot-frame' }, [h('button', {
      class: 'slot' + (slot.active ? ' feeding' : '') + (app.slot === key ? ' chosen' : ''), type: 'button',
      'aria-pressed': app.slot === key ? 'true' : 'false',
      onclick: function () { app.slot = app.slot === key ? '' : key; render(); }
    }, [
      meta,
      h('div', { class: 'spool', 'aria-hidden': 'true', vars: { '--fill': (slot.percent === null ? 0 : slot.percent) + '%', '--paint': slot.color || 'transparent' } }, h('i')),
      h('div', { class: 'slot-kind', text: slot.material || t('cfs_unknown_material') }),
      slot.name && slot.name !== slot.material ? h('div', { class: 'slot-note', title: slot.name, text: slot.name }) : null,
      slot.active ? h('div', { class: 'slot-tag', text: t('cfs_feeding') }) : null
    ]), rfid, pencil]);
  }

  function boxBlock(box, rfidBlock) {
    var facts = [];
    if (box.kind === 'cfs' && box.temperature !== null) facts.push(h('span', {
      class: 'cfs-climate-value', title: t('cfs_temperature'), 'aria-label': t('cfs_temperature') + ': ' + Math.round(box.temperature) + ' °C'
    }, [icon('climateHeat'), h('b', { text: Math.round(box.temperature) + ' °C' })]));
    if (box.kind === 'cfs' && box.humidity !== null) facts.push(h('span', {
      class: 'cfs-climate-value', title: t('cfs_humidity', { value: Math.round(box.humidity) }),
      'aria-label': t('cfs_humidity', { value: Math.round(box.humidity) })
    }, [icon('droplet'), h('b', { text: Math.round(box.humidity) + '%' })]));
    return h('div', { class: 'box ' + box.kind }, [
      h('div', { class: 'box-head' }, [
        h('span', { class: 'box-name', text: box.kind === 'cfs' ? t('cfs_title', { number: box.number }) : t('cfs_external_short') }),
        facts.length ? h('span', { class: 'cfs-climate' }, facts) : null
      ]),
      h('div', { class: 'slots' + (box.kind === 'cfs' ? '' : ' single') }, box.slots.map(function (slot) { return slotTile(box, slot, rfidBlock); }))
    ]);
  }

  function feedBlock(view, online) {
    if (!online) return 'not_connected';
    if (!view.canMove) return 'feed_busy';
    if (pendingRfid || view.rfidPreloading) return rfidLockReason() || 'rfid_preloading';
    if (!view.canFeed) return 'feed_in_progress';
    return feedPendingLabel();
  }

  function feedBarSignature(view, online) {
    var chosen = selectedSlot(view);
    return [feedBlock(view, online), chosen && P.externalFeedBlock(app.status, chosen.box.boxId, chosen.slot.id, true)];
  }

  function feedBar(view, online) {
    var chosen = selectedSlot(view);
    var block = feedBlock(view, online) || (!chosen ? 'feed_choose' : '');
    var rackLoad = !block ? P.externalFeedBlock(app.status, chosen.box.boxId, chosen.slot.id, true) : '';
    var rackUnload = !block ? P.externalFeedBlock(app.status, chosen.box.boxId, chosen.slot.id, false) : '';
    var note = block || (rackLoad === 'feed_rack_insert' ? 'feed_rack_empty' : rackLoad);
    return h('div', { class: 'feed-bar' }, [
      h('span', { class: 'feed-note', text: note ? t(note) : (chosen.box.kind === 'cfs' ? t('cfs_title', { number: chosen.box.number }) + ' · ' + String.fromCharCode(65 + chosen.slot.id) : t('cfs_external')) }),
      h('button', { class: 'btn small', type: 'button', disabled: Boolean(block || rackLoad), title: rackLoad ? t(rackLoad) : null,
        onclick: function () { askFeed(chosen.box, chosen.slot, true); } }, [icon('load'), t('btn_feed_in')]),
      h('button', { class: 'btn small', type: 'button', disabled: Boolean(block || rackUnload), title: rackUnload ? t(rackUnload) : null,
        onclick: function () { askFeed(chosen.box, chosen.slot, false); } }, [icon('unload'), t('btn_feed_out')])
    ]);
  }

  // ---- files, history, timelapses ------------------------------------------------------

  // An Android WebView opens a file chooser only when the app hosting it provides one, and
  // some Android builds of OrcaSlicer do not for plugin pages: the click then does nothing.
  // A chooser that opens takes the focus or hides the page; when neither happens, say why.
  function watchPicker(picker) {
    if (!/\bAndroid\b/.test(navigator.userAgent || '')) return;
    var opened = false;
    function away() { opened = true; }
    window.addEventListener('blur', away);
    document.addEventListener('visibilitychange', away);
    picker.addEventListener('change', away);
    window.setTimeout(function () {
      window.removeEventListener('blur', away);
      document.removeEventListener('visibilitychange', away);
      picker.removeEventListener('change', away);
      if (!opened && !document.hidden) toast(t('upload_no_picker'), 'bad');
    }, 1500);
  }

  function uploadButton(online, label) {
    var picker = h('input', {
      type: 'file', accept: '.gcode', hidden: true,
      onchange: function () { if (picker.files && picker.files[0]) askUpload(picker.files[0]); picker.value = ''; }
    });
    return [picker, h('button', {
      class: 'btn small primary', type: 'button', disabled: !online || Boolean(app.uploading),
      onclick: function () { watchPicker(picker); picker.click(); }
    }, [icon('upload'), app.uploading ? t('upload_sending', { name: app.uploading }) : (label || t('btn_upload'))])];
  }

  function askDelete(file) {
    var connection = printerConnection;
    confirm({
      title: t('confirm_delete_title'),
      lines: [t('confirm_delete_text', { name: file.name })],
      action: t('btn_delete'),
      tone: 'danger',
      onConfirm: function () {
        var now = P.view(app.status);
        if (!isCurrentPrinter(connection) || !P.fileStillListed(app.files, file)) { toast(t('state_changed'), 'bad'); return; }
        if (now.job && !now.canStart && now.job.name === file.name) { toast(t('delete_busy'), 'bad'); return; }
        if (send(P.requests.deleteFile(file.path))) {
          window.setTimeout(function () { if (isCurrentPrinter(connection)) send(P.requests.files()); }, 800);
        }
      }
    });
  }

  function fileActions(file, view, online) {
    return [
      h('button', { class: 'btn small', type: 'button', disabled: !online || !view.canStart, onclick: function () { askStart(file); } }, [icon('play'), t('btn_print')]),
      iconButton('trash', t('btn_delete'), function () { askDelete(file); }, { disabled: !online, class: 'danger-ink' })
    ];
  }

  // Asks the printer for a list the screen has not got yet, once per connection.
  function ask(listName) {
    if (app[listName] !== null || app.asked[listName] || app.link !== 'online') return;
    app.asked[listName] = true;
    if (listName === 'history') readHistory();
    else channel.send(P.requests[listName]());
  }

  function refreshList(listName) {
    app.asked[listName] = true;
    if (!send(P.requests[listName]())) return;
  }

  function emptyLine(key) { return h('p', { class: 'empty', text: t(key) }); }

  function historyResult(entry) {
    return h('span', { class: 'badge', 'data-tone': entry.result === 'finished' ? 'ok' : entry.result === 'failed' ? 'bad' : '',
                       text: t(entry.result === 'finished' ? 'history_finished' : entry.result === 'failed' ? 'history_failed' : 'state_unknown') });
  }

  function historyDuration(seconds) {
    if (seconds === null) return '—';
    var elapsed = Math.floor(seconds);
    return [Math.floor(elapsed / 3600), Math.floor(elapsed / 60) % 60, elapsed % 60]
      .map(function (part) { return String(part).padStart(2, '0'); }).join(':');
  }

  function historySize(bytes) {
    if (bytes === null) return '—';
    return bytes === 0 ? t('size_kb', { value: 0 }) : fileSize(bytes);
  }

  function canDeleteHistory(online) {
    return online && app.historyComplete && !historyReadTimer && !historyDelete;
  }

  function historyDeleteButton(entry, online) {
    return iconButton('trash', t('history_delete_title'), function () {
      if (!canDeleteHistory(online)) return;
      confirm({
        title: t('history_delete_title'),
        lines: [t('history_delete_text', { name: entry.name })],
        action: t('btn_delete'),
        tone: 'danger',
        onClose: function () { historyDialog = false; },
        onConfirm: function () {
          if (!canDeleteHistory(app.link === 'online') || !app.history.includes(entry)) {
            toast(t('history_delete_unconfirmed'), 'bad');
            return;
          }
          historyDelete = { id: entry.id, before: app.history, timeout: window.setTimeout(function () {
            finishHistoryDelete('history_delete_unconfirmed', 'bad');
          }, 6500) };
          app.historyComplete = false;
          if (!send(P.requests.deleteHistory(entry.id))) finishHistoryDelete();
          else if (app.mode === 'direct') historyDeleteSent();
          render();
        }
      });
      historyDialog = true;
    }, { disabled: entry.id === null || !canDeleteHistory(online), class: 'danger-ink' });
  }

  function historySignature() {
    return [app.history, app.files, app.historyComplete, Boolean(historyReadTimer), Boolean(historyDelete)];
  }

  function historyBrowser(online, build) {
    var results = h('div');
    function update() {
      if (app.history === null) { results.replaceChildren(emptyLine('list_loading')); return; }
      if (!app.history.length) { results.replaceChildren(emptyLine('history_none')); return; }
      var entries = P.selectHistory(app.history, app.historyQuery, app.historyResult, app.historyOrder);
      results.replaceChildren(entries.length ? build(entries, online) : emptyLine('history_no_matches'));
    }
    function selector(key, field, options) {
      return h('select', { class: 'field', 'aria-label': t(key), onchange: function (event) {
        app[field] = event.target.value;
        update();
      } }, options.map(function (option) {
        return h('option', { value: option[0], selected: option[0] === app[field], text: t(option[1]) });
      }));
    }
    var toolbar = h('div', { class: 'history-tools' }, [
      h('input', { class: 'field history-search', type: 'search', 'aria-label': t('history_search'),
        placeholder: t('history_search'), value: app.historyQuery, oninput: function (event) {
          app.historyQuery = event.target.value;
          update();
        }, onblur: render }),
      selector('history_filter_result', 'historyResult', [['all', 'history_filter_all'],
        ['finished', 'history_finished'], ['failed', 'history_failed']]),
      selector('history_sort', 'historyOrder', [['newest', 'history_sort_newest'], ['oldest', 'history_sort_oldest'],
        ['longest', 'history_sort_longest'], ['largest', 'history_sort_largest']]),
      iconButton('refresh', t('btn_refresh'), readHistory, { disabled: !online || Boolean(historyReadTimer || historyDelete) })
    ]);
    update();
    return [toolbar, results];
  }

  function timelapseLink(entry, online) {
    var videoPath = entry.videoPath;
    if (!videoPath) return null;
    var videoUrl = printerUrl('/downloads/video/' + encodeURIComponent(videoPath));
    var watch = h('button', {
      class: 'btn small', type: 'button', onclick: function () { watchTimelapse(entry, videoUrl); }
    }, [icon('play'), t('btn_watch')]);
    var download = app.mode === 'bridge'
      ? h('button', {
        class: 'btn small', type: 'button', disabled: !online,
        title: t('btn_download'), 'aria-label': t('btn_download'),
        onclick: function () {
          var requestId = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
          bridge.post({
            type: 'download_timelapse', requestId: requestId, tag: app.tag,
            videoPath: entry.videoPath || entry.file, name: entry.name
          });
          toast(t('timelapse_download_started'));
        }
      }, t('btn_download'))
      : h('a', {
        class: 'btn small', href: videoUrl, download: entry.file, target: '_blank', rel: 'noopener',
        title: t('btn_download'), 'aria-label': t('btn_download')
      }, t('btn_download'));
    return [watch, download];
  }

  function watchTimelapse(entry, videoUrl) {
    var video = h('video', {
      class: 'timelapse-video', controls: true, autoplay: true, playsinline: true, preload: 'none',
      src: videoUrl, title: entry.name
    });
    var stage = h('div', { class: 'timelapse-player' }, [
      video,
      h('button', {
        class: 'btn small timelapse-fullscreen', type: 'button', onclick: function () {
          var request = stage.requestFullscreen || stage.webkitRequestFullscreen;
          if (request) request.call(stage);
          else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
        }
      }, t('btn_fullscreen'))
    ]);
    confirm({
      title: entry.name,
      cancelText: t('btn_close'),
      body: stage,
      wide: true,
      dialogClass: 'timelapse-dialog',
      onClose: function () {
        video.pause();
        video.removeAttribute('src');
        video.load();
        if (document.fullscreenElement === stage && document.exitFullscreen) document.exitFullscreen();
      }
    });
  }

  // ---- what the Mainsail and Fluidd looks share -------------------------------------------

  // Heaters as a table, with the target typed in place; the chart goes under it.
  function tempTable(view, online) {
    var rows = heaters(view).map(function (entry) {
      return h('tr', {}, [
        h('td', {}, h('span', { class: 'temp-name', vars: { '--dot': 'var(--' + entry.kind + ')' }, text: t('temp_' + entry.kind) })),
        h('td', { class: 'num', text: entry.heater.current + ' °C' }),
        h('td', { class: 'num' }, entry.settable ? h('label', { class: 'target-cell' }, [targetField(entry.kind, entry.heater, online), h('span', { text: '°C' })]) : '—')
      ]);
    });
    if (!rows.length) return null;
    return h('table', { class: 'table temps-table' }, [
      h('thead', {}, h('tr', {}, [h('th', { text: t('col_name') }), h('th', { class: 'num', text: t('cr_current') }), h('th', { class: 'num', text: t('cr_target') })])),
      h('tbody', {}, rows)
    ]);
  }

  // This table changes with telemetry. Its sibling canvas stays mounted, so a
  // new temperature neither resets the drawing nor changes the card's size.
  function temperaturePanel(holder, key, view, online, foldable) {
    var hasHeaters = Boolean(view.nozzle || view.bed || view.chamber);
    part(holder, key, [hasHeaters, foldable && app.folded.temps], function () {
      return hasHeaters && panel({ icon: 'thermo', title: t('temps_title'), key: 'temps', foldable: foldable },
        [h('div', { class: 'temp-readings' }), chart()]);
    });
    var readings = holder.querySelector('.temp-readings');
    part(readings, key + '-readings', [view.nozzle, view.bed, view.chamber, online], function () {
      return tempTable(view, online);
    });
  }

  // Fans and the light, as sliders and switches.
  function outputs(view, online) {
    var rows = view.fans.map(function (fan) {
      return h('div', { class: 'output' }, [
        h('div', { class: 'output-head' }, [icon('fan'), h('span', { class: 'output-name', text: t('fan_' + fan.id) }),
          toggle(fan.on, t('fan_' + fan.id), !online, function (on) { setFan(fan, on); })]),
        slider(fan.percent, 0, 100, t('fan_' + fan.id), !online, function (value) { setFanSpeed(fan, value); })
      ]);
    });
    if (view.light !== null) {
      rows.push(h('div', { class: 'output' }, [
        h('div', { class: 'output-head' }, [icon('bulb'), h('span', { class: 'output-name', text: t('light_label') }),
          toggle(view.light, t('light_label'), !online, setLight)])
      ]));
    }
    return rows.length ? rows : null;
  }

  function speedControl(view, online) {
    if (view.speed === null) return null;
    return h('div', { class: 'factor' }, [
      h('div', { class: 'output-head' }, [icon('speed'), h('span', { class: 'output-name', text: t('speed_factor') })]),
      slider(Math.round(view.speed), P.SPEED_MIN, P.SPEED_MAX, t('speed_factor'), !online, setSpeed),
      view.flow !== null ? h('div', { class: 'factor-note', text: t('flow_factor') + ': ' + Math.round(view.flow) + '%' }) : null
    ]);
  }

  function toolheadPanel(holder, key, view, online, foldable, movement) {
    part(holder, key, [view.homed, view.canMove, online, foldable && app.folded.toolhead], function () {
      return panel({ icon: 'move', title: t('toolhead_title'), tools: homeButtons(view, online),
        key: 'toolhead', foldable: foldable }, [
        h('div', { class: 'toolhead-movement' }), h('div', { class: 'toolhead-factor' })
      ]);
    });
    part(holder.querySelector('.toolhead-movement'), key + '-movement',
      [view.position, view.homed, view.canMove, online, app.step], function () {
        return [positions(view)].concat(movement());
      });
    part(holder.querySelector('.toolhead-factor'), key + '-factor', [view.speed, view.flow, online], function () {
      return speedControl(view, online);
    });
  }

  function homeButtons(view, online) {
    var block = Boolean(moveBlock(view, online, ''));
    return [
      h('button', { class: 'btn small', type: 'button', disabled: block, title: t('move_home_xy'), onclick: function () { homeAxes('xy'); } }, [icon('home'), 'XY']),
      h('button', { class: 'btn small', type: 'button', disabled: block, title: t('move_home_z'), onclick: function () { homeAxes('z'); } }, [icon('home'), 'Z'])
    ];
  }

  function positions(view) {
    return h('div', { class: 'positions' }, ['x', 'y', 'z'].map(function (axis) {
      var homed = !view.homed || view.homed[axis];
      return h('div', { class: 'position' + (homed ? '' : ' unhomed'), title: homed ? '' : t('move_home_first') }, [
        h('span', { class: 'position-axis', text: axis.toUpperCase() }), h('span', { class: 'position-value', text: positionText(view, axis) })
      ]);
    }));
  }

  function idleStatus(view, online) {
    var recent = (app.files || []).slice(0, 5);
    return [
      h('div', { class: 'status-idle' }, [icon('info'), h('span', { text: t('state_' + view.state) })]),
      recent.length ? h('div', { class: 'status-sub', text: t('status_recent') }) : null,
      recent.length ? h('table', { class: 'table files-table' }, h('tbody', {}, recent.map(function (file) {
        return h('tr', {}, [
          h('td', { class: 'thumb-cell' }, picture(P.picturePaths(file), file.name)),
          h('td', { class: 'name', text: file.name }),
          h('td', { class: 'actions-cell' }, h('button', { class: 'btn small', type: 'button', disabled: !online || !view.canStart, onclick: function () { askStart(file); } }, [icon('play'), t('btn_print')]))
        ]);
      }))) : null
    ];
  }

  function meterForProgress(value, ring) {
    var progress = value === null ? 0 : value;
    return ring
      ? h('div', { class: 'ring', vars: { '--at': progress + '%' } }, h('span', { text: progress + '%' }))
      : h('div', { class: 'status-progress' }, [h('span', { text: progress + '%' }), h('div', { class: 'meter' }, h('i', { vars: { width: progress + '%' } }))]);
  }

  function statusFacts(view) {
    var facts = [];
    if (view.speed !== null) facts.push([t('speed_label'), Math.round(view.speed) + '%']);
    if (view.flow !== null) facts.push([t('flow_factor'), Math.round(view.flow) + '%']);
    jobFacts(view).forEach(function (fact) { facts.push([fact[1], fact[2]]); });
    return h('div', { class: 'facts' }, facts.map(function (fact) {
      return h('div', { class: 'fact' }, [h('small', { text: fact[0] }), h('b', { text: fact[1] })]);
    }));
  }

  function webStatusPanel(holder, key, view, online, ring) {
    var job = view.job;
    part(holder, key, [Boolean(job), ring && app.folded.status], function () {
      return panel({
        icon: 'job', title: t(ring ? 'fl_status' : 'ms_status'), key: 'status', foldable: ring, tools: [
          !ring && job ? h('span', { class: 'panel-meta status-state' }) : null,
          h('div', { class: 'status-actions' })
        ]
      }, job ? [
        h('div', { class: 'status-job' }, [
          h('div', { class: 'status-picture' }),
          h('div', { class: 'status-main' }, [h('div', { class: 'status-name' }), h('div', { class: 'status-meter' })])
        ]),
        h('div', { class: 'status-facts' })
      ] : h('div', { class: 'status-recents' }));
    });
    var state = holder.querySelector('.status-state');
    if (state) state.textContent = t('state_' + view.state);
    part(holder.querySelector('.status-actions'), key + '-actions',
      [view.canPause, view.canResume, view.canStop, view.hasActiveJob, view.canExclude, online, Boolean(exclusionRequest)], function () {
        return jobButtons(view, online, true);
      });
    if (!job) {
      part(holder.querySelector('.status-recents'), key + '-recents', [view.state, app.files, view.canStart, online], function () {
        return idleStatus(view, online);
      });
      return;
    }
    var name = holder.querySelector('.status-name');
    if (name && name.textContent !== job.name) name.textContent = job.name;
    paintJobPicture(holder.querySelector('.status-picture'), key + '-picture', view);
    part(holder.querySelector('.status-meter'), key + '-meter', [job.progress], function () {
      return meterForProgress(job.progress, ring);
    });
    part(holder.querySelector('.status-facts'), key + '-facts',
      [job, view.speed, view.flow, view.filamentUsed, view.filamentUsedGrams, Math.floor(Date.now() / 60000)], function () {
        return statusFacts(view);
      });
  }

  function cfsBody(view, online) {
    if (!view.boxes.length) return view.cfsConnected ? emptyLine('cr_no_filament') : null;
    var block = rfidActionBlock(view, online);
    return [h('div', { class: 'gates' }, view.boxes.map(function (box) { return boxBlock(box, block); })), feedBar(view, online)];
  }

  function spoolRefreshButton(online) {
    return iconButton('refresh', t('btn_refresh_spools'), refreshSlots, { disabled: !online || Boolean(app.slotRefresh) });
  }

  function filesTable(view, online) {
    if (app.files === null) return emptyLine('files_loading');
    if (!app.files.length) return emptyLine('files_none');
    return h('table', { class: 'table files-table file-browser-table' }, [
      h('thead', {}, h('tr', {}, [h('th', {}), h('th', { text: t('col_name') }), h('th', { class: 'num', text: t('col_size') }), h('th', {})])),
      h('tbody', {}, app.files.map(function (file) {
        return h('tr', {}, [
          h('td', { class: 'thumb-cell' }, picture(P.picturePaths(file), file.name)),
          h('td', { class: 'name', text: file.name }),
          h('td', { class: 'num', text: file.size === null ? '' : fileSize(file.size) }),
          h('td', { class: 'actions-cell' }, fileActions(file, view, online))
        ]);
      }))
    ]);
  }

  function historyTable(entries, online) {
    return h('table', { class: 'table files-table history-table' }, [
      h('thead', {}, h('tr', {}, [h('th', {}), h('th', { text: t('col_name') }), h('th', { text: t('col_started') }),
                                   h('th', { class: 'num', text: t('col_duration') }), h('th', { class: 'num', text: t('col_size') }),
                                   h('th', { text: t('col_result') }), h('th', {})])),
      h('tbody', {}, entries.map(function (entry) {
        return h('tr', {}, [
          h('td', { class: 'thumb-cell' }, picture(modelPicturePaths(entry), entry.name)),
          h('td', { class: 'name', text: entry.name }),
          h('td', { class: 'when', text: entry.started ? dateTime(entry.started) : '' }),
          h('td', { class: 'num', text: historyDuration(entry.duration) }),
          h('td', { class: 'num', text: historySize(entry.size) }),
          h('td', {}, historyResult(entry)),
          h('td', { class: 'actions-cell' }, historyDeleteButton(entry, online))
        ]);
      }))
    ]);
  }

  function timelapseTable(online) {
    if (app.timelapses === null) return emptyLine('list_loading');
    if (!app.timelapses.length) return emptyLine('timelapse_none');
    return h('table', { class: 'table files-table timelapse-table' }, h('tbody', {}, app.timelapses.map(function (entry) {
      return h('tr', {}, [
        h('td', { class: 'thumb-cell' }, timelapsePicture(entry)),
        h('td', { class: 'name', text: entry.name }),
        h('td', { class: 'when', text: entry.started ? dateTime(entry.started) : '' }),
        h('td', { class: 'actions-cell' }, timelapseLink(entry, online))
      ]);
    })));
  }

  // The pages both web looks have beside the dashboard.
  var WEB_PAGES = ['dashboard', 'files', 'history', 'timelapse', 'console'];
  var WEB_PAGE_ICONS = { dashboard: 'dashboard', files: 'files', history: 'history', timelapse: 'video', console: 'console' };

  function webNav(className, withLabels) {
    return h('nav', { class: className, 'aria-label': t('plugin_title') }, WEB_PAGES.map(function (page) {
      return h('button', { class: 'nav-item' + (app.page === page ? ' on' : ''), type: 'button', title: t('page_' + page),
                           'aria-current': app.page === page ? 'page' : null, onclick: function () { app.page = page; render(); window.scrollTo(0, 0); } },
        [icon(WEB_PAGE_ICONS[page]), withLabels ? h('span', { text: t('page_' + page) }) : null]);
    }));
  }

  // A page other than the dashboard: one panel with its list.
  function webListPage(prefix, view, online, foldable) {
    var page = app.page;
    if (page === 'console') { consolePage(prefix, online); return; }
    if (page === 'history') ask('history');
    if (page === 'timelapse') ask('timelapses');
    var signature = page === 'files' ? [app.files, view.canStart, online, app.uploading] :
      page === 'history' ? historySignature().concat(online) : [app.timelapses, app.files, online];
    part(slotOf(prefix + '-list'), prefix + '-list-' + page, signature, function () {
      var tools = page === 'files'
        ? uploadButton(online).concat([iconButton('refresh', t('btn_refresh'), function () { send(P.requests.files()); }, { disabled: !online })])
        : page === 'history' ? [] : [iconButton('refresh', t('btn_refresh'), function () { refreshList('timelapses'); }, { disabled: !online })];
      var body = page === 'files' ? filesTable(view, online) : page === 'history' ? historyBrowser(online, historyTable) : timelapseTable(online);
      return panel({ icon: WEB_PAGE_ICONS[page], title: t('page_' + page), tools: tools, key: prefix + page, foldable: foldable }, body);
    });
  }

  // ---- the G-code console of the web looks --------------------------------------------
  // A line is checked here by protocol.js and again by the plugin; a refused line stays
  // in the log with the reason, so nothing is sent quietly or lost quietly.

  var CONSOLE_LOG_LIMIT = 200;
  var CONSOLE_QUICK = ['G28', 'M84', 'M104 S0', 'M140 S0', 'M106 S0'];

  function consoleNote(kind, text, note) {
    app.consoleLog.push({ id: ++app.consoleCount, at: new Date(), kind: kind, text: text, note: note || '' });
    if (app.consoleLog.length > CONSOLE_LOG_LIMIT) app.consoleLog.shift();
  }

  function submitConsole(field) {
    var line = field.value;
    var result = P.consoleCommand(line, app.status);
    if (result.refused) {
      if (result.refused !== 'empty') consoleNote('refused', line.trim(), t('console_' + result.refused));
      // The refused line stays to be corrected; selected, so a new one replaces it.
      field.select();
    } else if (send(P.requests.gcode(result.command))) {
      consoleNote('sent', result.command, t('console_queued'));
      if (app.consoleHistory[app.consoleHistory.length - 1] !== result.command) app.consoleHistory.push(result.command);
      field.value = '';
    } else {
      consoleNote('refused', result.command, t('not_connected'));
    }
    app.consoleRecall = app.consoleHistory.length;
    render();
  }

  // Up and down walk through the lines sent before, as in a terminal.
  function recallConsole(field, step) {
    var next = Math.min(Math.max(app.consoleRecall + step, 0), app.consoleHistory.length);
    app.consoleRecall = next;
    field.value = next < app.consoleHistory.length ? app.consoleHistory[next] : '';
  }

  function consolePage(prefix, online) {
    var holder = slotOf(prefix + '-list');
    var key = prefix + '-console';
    if (holder.dataset.part !== key) {
      holder.dataset.part = key;
      holder.textContent = '';
      var field = h('input', {
        class: 'field console-field', id: prefix + '-console-field', type: 'text', autocomplete: 'off', spellcheck: 'false',
        maxlength: '96', placeholder: t('console_placeholder'), 'aria-label': t('console_field'),
        onkeydown: function (event) {
          if (event.key === 'Enter') { event.preventDefault(); submitConsole(field); }
          if (event.key === 'ArrowUp') { event.preventDefault(); recallConsole(field, -1); }
          if (event.key === 'ArrowDown') { event.preventDefault(); recallConsole(field, 1); }
        }
      });
      holder.appendChild(panel({
        icon: 'console', title: t('page_console'),
        tools: [iconButton('trash', t('console_clear'), function () { app.consoleLog = []; render(); })]
      }, [
        h('div', { class: 'console-log', id: prefix + '-console-log', role: 'log', 'aria-live': 'polite' }),
        h('div', { class: 'console-input' }, [
          h('span', { class: 'console-prompt', text: '>' }), field,
          h('button', { class: 'btn primary', type: 'button', id: prefix + '-console-send', text: t('btn_send'),
                        onclick: function () { submitConsole(field); field.focus(); } })
        ]),
        h('div', { class: 'console-quick' }, CONSOLE_QUICK.map(function (command) {
          return h('button', { class: 'chip', type: 'button', text: command, title: t('console_fill'),
                               onclick: function () { field.value = command; field.focus(); } });
        })),
        h('p', { class: 'hint', text: t('console_help', { commands: P.CONSOLE_COMMANDS.join(', ') }) })
      ]));
    }
    slotOf(prefix + '-console-field').disabled = !online;
    slotOf(prefix + '-console-send').disabled = !online;
    var log = slotOf(prefix + '-console-log');
    var last = app.consoleLog.length ? app.consoleLog[app.consoleLog.length - 1].id : 0;
    part(log, prefix + '-console-log', [last, app.consoleLog.length], function () {
      if (!app.consoleLog.length) return h('div', { class: 'console-none', text: t('console_none') });
      return app.consoleLog.map(function (entry) {
        return h('div', { class: 'console-line ' + entry.kind }, [
          h('span', { class: 'console-time', text: clockTime(entry.at) }),
          h('span', { class: 'console-text', text: entry.text }),
          entry.note ? h('span', { class: 'console-note', text: entry.note }) : null
        ]);
      });
    });
    log.hidden = false;
    log.scrollTop = log.scrollHeight;
  }

  // The frame of a web look's current page; rebuilt when the page changes.
  function webPageFrame(prefix, slots) {
    var holder = slotOf(prefix + '-page');
    var frame = prefix + '-frame-' + app.page;
    if (holder.dataset.part === frame) return;
    holder.dataset.part = frame;
    holder.textContent = '';
    Object.keys(painted).forEach(function (key) { if (key.indexOf(prefix + '-') === 0) delete painted[key]; });
    holder.appendChild(app.page === 'dashboard' ? slots() : h('div', { id: prefix + '-list' }));
  }
