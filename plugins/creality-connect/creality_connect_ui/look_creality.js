  /*
   * The Creality Print look: the layout of its Device tab. Camera and the
   * current print on the left; print settings - heaters, LED, fans, speed - on
   * the right, and under them tabs for filament, moving the head, the files on
   * the printer, past prints and timelapses.
   */
  var CR_TABS = ['filament', 'xyz', 'files', 'history', 'timelapse'];
  var CR_STEPS = [1, 10, 100];

  // Owner-supplied Print UI icons, inline so they follow the host's colour scheme.
  var CR_ICON_LINE = '<g fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">';
  ICONS.nozzleTemperature = CR_ICON_LINE + '<rect x="6" y="3.5" width="12" height="5" rx="1.25"/><path d="M8 8.5v3.75l3 4.25h2l3-4.25V8.5M12 16.5v4M3.5 10.5c-1.25 1.3-1.25 2.7 0 4s1.25 2.7 0 4M20.5 10.5c-1.25 1.3-1.25 2.7 0 4s1.25 2.7 0 4"/></g>';
  ICONS.bedTemperature = CR_ICON_LINE + '<rect x="3" y="14" width="18" height="3.5" rx="1"/><path d="M6 17.5v3M18 17.5v3M6.75 3.5c-1.4 1.25-1.4 2.5 0 3.75s1.4 2.5 0 3.75M12 3.5c-1.4 1.25-1.4 2.5 0 3.75s1.4 2.5 0 3.75M17.25 3.5c-1.4 1.25-1.4 2.5 0 3.75s1.4 2.5 0 3.75"/></g>';
  ICONS.chamberTemperature = CR_ICON_LINE + '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9.5 13.6V7.75a1.75 1.75 0 0 1 3.5 0v5.85a2.8 2.8 0 1 1-3.5 0ZM11.25 11v5M15.75 8.5h2M15.75 12h2"/></g>';
  ICONS.ledLight = CR_ICON_LINE + '<path d="M9 16.5v-1.2c0-.8-.5-1.5-1.1-2.1a5.65 5.65 0 1 1 8.2 0c-.6.6-1.1 1.3-1.1 2.1v1.2zM9.5 19h5M11 21.5h2M12 1.5v1M4.2 4.1l1.1 1.1M19.8 4.1l-1.1 1.1M2.5 10h1.5M20 10h1.5"/></g>';

  LOOKS.creality = {
    // The mark in the bar: a green arrow in the manner of Creality Print's own.
    mark: '<svg viewBox="290 280 1420 1290"><defs><linearGradient id="cc-mark-g1" gradientUnits="userSpaceOnUse" x1="0" y1="310" x2="0" y2="1530"><stop offset="0" stop-color="#14592f"/><stop offset="0.12" stop-color="#2f6a32"/><stop offset="0.26" stop-color="#568034"/><stop offset="0.45" stop-color="#7ba437"/><stop offset="0.62" stop-color="#8bb036"/><stop offset="1" stop-color="#8db236"/></linearGradient><linearGradient id="cc-mark-g2" gradientUnits="userSpaceOnUse" x1="0" y1="1105" x2="0" y2="1470"><stop offset="0" stop-color="#14592f"/><stop offset="0.45" stop-color="#5f8a34"/><stop offset="1" stop-color="#8bb036"/></linearGradient><linearGradient id="cc-mark-g3" gradientUnits="userSpaceOnUse" x1="0" y1="400" x2="0" y2="1180"><stop offset="0" stop-color="#36a046"/><stop offset="0.2" stop-color="#28903f"/><stop offset="0.45" stop-color="#147a39"/><stop offset="0.65" stop-color="#0f6834"/><stop offset="1" stop-color="#145c37"/></linearGradient><mask id="cc-mark-m" maskUnits="userSpaceOnUse" x="290" y="280" width="1420" height="1290"><rect x="290" y="280" width="1420" height="1290" fill="#fff"/><path fill="#000" d="M960 637C978 602 1022 602 1040 637L1279 1127C1291 1154 1266 1179 1240 1163L1085 1074C1030 1044 970 1044 915 1074L760 1163C734 1179 709 1154 721 1127Z"/></mask></defs><g mask="url(#cc-mark-m)"><path fill="url(#cc-mark-g1)" d="M900 372C945 290 1055 290 1100 372L1682 1442C1712 1496 1668 1556 1608 1528L1110 1325C1040 1297 960 1297 890 1325L392 1528C332 1556 288 1496 318 1442Z"/><path fill="url(#cc-mark-g2)" d="M370 1503L942 1122C980 1098 1020 1098 1058 1122L1630 1503L1608 1528L1110 1325C1040 1297 960 1297 890 1325L392 1528Z"/><path fill="url(#cc-mark-g3)" d="M965 425C980 390 1020 390 1035 425L1290 1125C1302 1160 1268 1190 1238 1172L1085 1078C1030 1048 970 1048 915 1078L762 1172C732 1190 698 1160 710 1125Z"/></g></svg>',

    frame: function () {
      return h('div', { class: 'cr-grid' }, [
        h('div', { class: 'cr-col' }, [h('div', { id: 'cr-camera' }), h('div', { id: 'cr-job' })]),
        h('div', { class: 'cr-col' }, [h('div', { id: 'cr-settings' }), h('div', { id: 'cr-tabs' })])
      ]);
    },

    paint: function (view, online) {
      part(slotOf('cr-camera'), 'cr-camera', [view.camera, app.cameraOn, app.host], function () {
        return panel({ icon: 'camera', title: t('camera_title'), tools: cameraTools(view) }, cameraScreen(view));
      });
      var jobPanel = slotOf('cr-job');
      part(jobPanel, 'cr-job', [], function () {
        return panel({ icon: 'job', title: t('cr_current_print') }, h('div', { class: 'cr-job' }, [
          h('div', { class: 'cr-job-picture' }), h('div', { class: 'cr-job-info' })
        ]));
      });
      paintJobPicture(jobPanel.querySelector('.cr-job-picture'), 'cr-job-picture', view);
      part(jobPanel.querySelector('.cr-job-info'), 'cr-job-info', [view.job, view.state, view.canPause, view.canResume, view.canStop, view.hasActiveJob,
        online, view.filamentUsed, view.filamentUsedGrams, view.canExclude, Boolean(exclusionRequest), Math.floor(Date.now() / 60000)],
        function () { return crJobInfo(view, online); });
      part(slotOf('cr-settings'), 'cr-settings', [view.nozzle, view.bed, view.chamber, view.light, view.fans, view.speed, online],
        function () { return crSettings(view, online); });
      if (app.crTab === 'history') ask('history');
      if (app.crTab === 'timelapse') ask('timelapses');
      part(slotOf('cr-tabs'), 'cr-tabs', crTabSignature(view, online), function () { return crTabs(view, online); });
    }
  };

  function crJobInfo(view, online) {
    var job = view.job;
    var facts = jobFacts(view);
    function fact(id) { return facts.filter(function (f) { return f[0] === id; })[0]; }
    var finish = fact('finish');
    var layer = fact('layer');
    var remaining = fact('remaining');
    var filament = fact('filament');
    return [
        h('div', { class: 'cr-job-name', text: job ? job.name : t('cr_no_job') }),
        h('div', { class: 'cr-job-line' }, [icon('clock'), h('span', { text: fact('elapsed') ? fact('elapsed')[2] : '—' })]),
        h('div', { class: 'cr-job-state', 'data-tone': STATE_TONES[view.state], text: t('state_' + view.state) }),
        h('div', { class: 'cr-job-finish' }, [h('span', { text: t('fact_finish') + ': ' }), h('b', { text: finish ? finish[2] : '—' })]),
        h('div', { class: 'meter' }, h('i', { vars: { width: (job && job.progress !== null ? job.progress : 0) + '%' } })),
        h('div', { class: 'cr-job-foot' }, [
          h('span', { text: job && job.progress !== null ? job.progress + '%' : '' }),
          h('span', { text: layer ? layer[2] : '0 / 0' }),
          h('span', { text: remaining ? remaining[2] : '—' })
        ]),
        filament ? h('div', { class: 'cr-job-line' }, [h('span', { text: filament[1] }), h('b', { text: filament[2] })]) : null,
        h('div', { class: 'actions' }, jobButtons(view, online, true))
    ];
  }

  function crSettings(view, online) {
    var tiles = heaters(view).map(function (entry) {
      return h('div', { class: 'cr-tile cr-heater' }, [
        h('div', { class: 'cr-tile-title', title: t('cr_temp_' + entry.kind) }, [
          icon(entry.kind + 'Temperature'), h('span', { text: t(entry.kind === 'chamber' ? 'cr_chamber' : 'temp_' + entry.kind) })]),
        h('div', { class: 'cr-temp' }, [
          h('div', { class: 'cr-reading', title: t('cr_current') }, [h('b', { text: String(entry.heater.current) }), h('span', { text: '°C' })]),
          entry.settable ? h('label', { class: 'cr-target' }, [h('small', { text: t('cr_target') }), targetField(entry.kind, entry.heater, online)]) : null
        ])
      ]);
    });
    if (view.light !== null) {
      tiles.push(h('div', { class: 'cr-tile cr-led' }, [
        h('div', { class: 'cr-tile-title' }, [icon('ledLight'), h('span', { text: t('light_label') })]),
        h('div', { class: 'cr-light-switch' }, toggle(view.light, t('light_label'), !online, setLight))
      ]));
    }
    var fans = view.fans.map(function (fan) {
      return h('div', { class: 'cr-tile' }, [
        h('div', { class: 'cr-tile-title' }, [h('span', { text: t('fan_' + fan.id) }), toggle(fan.on, t('fan_' + fan.id), !online, function (on) { setFan(fan, on); })]),
        h('button', { class: 'cr-fan-speed', type: 'button', disabled: !online,
          'aria-label': t('fan_' + fan.id) + ': ' + fan.percent + '%', onclick: function () { askFanSpeed(fan); } },
          [icon('fan'), h('span', { text: t('cr_wind') + ': ' }), h('b', { text: fan.percent + '%' })])
      ]);
    });
    var speed = view.speed === null ? null : h('div', { class: 'cr-speed' }, [
      h('div', { class: 'cr-tile-title' }, [
        h('span', { text: t('cr_print_speed') }),
        h('output', { class: 'cr-speed-value', text: Math.round(view.speed) + '%' })
      ]),
      h('div', { class: 'cr-modes', role: 'radiogroup', 'aria-label': t('cr_print_speed') }, P.SPEED_MODES.map(function (mode) {
        var on = Math.round(view.speed) === mode.percent;
        return h('button', {
          class: 'cr-mode' + (on ? ' on' : ''), type: 'button', role: 'radio', 'aria-checked': on ? 'true' : 'false', disabled: !online,
          onclick: function () { setSpeed(mode.percent); }
        }, [h('span', { text: t('speed_' + mode.id) }), h('small', { text: mode.percent + '%' })]);
      }))
    ]);
    return panel({ icon: 'heat', title: t('cr_print_settings') }, [
      h('div', { class: 'cr-tiles', vars: { '--n': String(tiles.length) } }, tiles),
      fans.length ? h('div', { class: 'cr-tiles fans', vars: { '--n': String(fans.length) } }, fans) : null,
      speed
    ]);
  }

  function crTabSignature(view, online) {
    var base = [app.crTab, online];
    if (app.crTab === 'filament') return base.concat([view.boxes, app.slot, feedBarSignature(view, online),
      rfidActionBlock(view, online), rfidPendingKey(), app.slotRefresh]);
    if (app.crTab === 'xyz') return base.concat([view.position, view.homed, view.canMove, app.step]);
    if (app.crTab === 'files') return base.concat([app.files, view.canStart, app.uploading, view.job && view.job.name]);
    if (app.crTab === 'history') return base.concat(historySignature());
    return base.concat([app.timelapses, app.files]);
  }

  function crTabs(view, online) {
    var strip = h('div', { class: 'cr-tabstrip', role: 'tablist' }, CR_TABS.map(function (id) {
      return h('button', { class: 'cr-tab' + (app.crTab === id ? ' on' : ''), type: 'button', role: 'tab',
                           'aria-selected': app.crTab === id ? 'true' : 'false', text: t('cr_tab_' + id),
                           onclick: function () { app.crTab = id; render(); } });
    }));
    var body = {
      filament: crFilament, xyz: crMove, files: crFiles, history: crHistory, timelapse: crTimelapses
    }[app.crTab](view, online);
    return h('section', { class: 'panel cr-tabs' }, [strip, h('div', { class: 'panel-body', role: 'tabpanel' }, body)]);
  }

  function crFilament(view, online) {
    var tools = h('div', { class: 'list-tools' }, spoolRefreshButton(online));
    if (!view.boxes.length) return [tools, emptyLine('cr_no_filament')];
    var block = rfidActionBlock(view, online);
    return [tools, h('div', { class: 'cr-boxes' }, view.boxes.map(function (box) { return boxBlock(box, block); })), feedBar(view, online)];
  }

  // The round pad of Creality Print: X and Y around a home button, Z beside it.
  function crMove(view, online) {
    var block = moveBlock(view, online, '');
    // The arrow and its axis label form one button, the label on the side of the centre.
    function arrow(axis, direction, name, label) {
      var text = h('span', { class: 'cr-arrow-label', text: label });
      var outward = name === 'up' || name === 'left';
      return [h('button', { class: 'cr-arrow ' + name, type: 'button', disabled: Boolean(moveBlock(view, online, axis)),
                           'aria-label': label, title: label, onclick: function () { moveAxis(axis, direction); } },
               outward ? [icon(name), text] : [text, icon(name)]),
              h('span', { class: 'cr-sector ' + name, 'aria-hidden': 'true' })];
    }
    var coords = h('div', { class: 'cr-coords' }, ['x', 'y', 'z'].map(function (axis) {
      var homed = !view.homed || view.homed[axis];
      return h('div', { class: 'cr-coord' + (homed ? '' : ' unhomed') }, axis.toUpperCase() + ': ' + positionText(view, axis));
    }));
    var pad = h('div', { class: 'cr-pad' }, [].concat(
      arrow('y', 1, 'up', 'Y+'), arrow('x', -1, 'left', 'X-'), arrow('x', 1, 'right', 'X+'), arrow('y', -1, 'down', 'Y-'),
      h('button', { class: 'cr-home', type: 'button', disabled: Boolean(block), title: t('move_home_xy'), 'aria-label': t('move_home_xy'),
                    onclick: function () { homeAxes('xy'); } }, icon('home'))
    ));
    var column = h('div', { class: 'cr-zcol' }, [
      h('button', { class: 'cr-zbtn', type: 'button', disabled: Boolean(moveBlock(view, online, 'z')), title: 'Z+', 'aria-label': 'Z+',
                    onclick: function () { moveAxis('z', 1); } }, [icon('up'), h('small', { text: 'Z' })]),
      h('button', { class: 'cr-zbtn home', type: 'button', disabled: Boolean(block), title: t('move_home_z'), 'aria-label': t('move_home_z'),
                    onclick: function () { homeAxes('z'); } }, icon('home')),
      h('button', { class: 'cr-zbtn', type: 'button', disabled: Boolean(moveBlock(view, online, 'z')), title: 'Z-', 'aria-label': 'Z-',
                    onclick: function () { moveAxis('z', -1); } }, [h('small', { text: 'Z' }), icon('down')])
    ]);
    return [
      h('div', { class: 'cr-move-top' }, stepPicker(CR_STEPS)),
      h('div', { class: 'cr-move' }, [coords, pad, column]),
      block ? h('p', { class: 'hint', text: block }) : (view.homed && !(view.homed.x && view.homed.y && view.homed.z) ? h('p', { class: 'hint', text: t('move_home_first') }) : null)
    ];
  }

  function crFiles(view, online) {
    var tools = h('div', { class: 'list-tools' }, uploadButton(online).concat([
      iconButton('refresh', t('btn_refresh'), function () { send(P.requests.files()); }, { disabled: !online })
    ]));
    if (app.files === null) return [tools, emptyLine('files_loading')];
    if (!app.files.length) return [tools, emptyLine('files_none')];
    return [tools, h('div', { class: 'cr-cards' }, app.files.map(function (file) {
      return h('div', { class: 'cr-card' }, [
        picture(P.picturePaths(file), file.name),
        h('div', { class: 'cr-card-name', title: file.name, text: file.name }),
        file.size !== null ? h('div', { class: 'cr-card-note', text: fileSize(file.size) }) : null,
        h('div', { class: 'cr-card-actions' }, fileActions(file, view, online))
      ]);
    }))];
  }

  function crHistory(view, online) {
    return historyBrowser(online, function (entries) {
      return h('div', { class: 'cr-history' }, entries.map(function (entry) {
        return h('article', { class: 'cr-history-card' }, [
          picture(modelPicturePaths(entry), entry.name),
          h('div', { class: 'cr-history-info' }, [
            h('div', { class: 'cr-card-name', title: entry.name, text: entry.name }),
            entry.started ? h('time', { class: 'cr-history-date', text: dateTime(entry.started) }) : null,
            h('div', { class: 'cr-history-facts' }, [
              h('span', { title: t('col_duration') }, [icon('clock'), historyDuration(entry.duration)]),
              h('span', { title: t('col_size'), text: historySize(entry.size) })
            ])
          ]),
          h('div', { class: 'cr-history-footer' }, [historyResult(entry), historyDeleteButton(entry, online)])
        ]);
      }));
    });
  }

  function crTimelapses(view, online) {
    var tools = h('div', { class: 'list-tools' }, [iconButton('refresh', t('btn_refresh'), function () { refreshList('timelapses'); }, { disabled: !online })]);
    if (app.timelapses === null) return [tools, emptyLine('list_loading')];
    if (!app.timelapses.length) return [tools, emptyLine('timelapse_none')];
    return [tools, h('div', { class: 'cr-cards' }, app.timelapses.map(function (entry) {
      return h('div', { class: 'cr-card' }, [
        timelapsePicture(entry),
        h('div', { class: 'cr-card-name', title: entry.name, text: entry.name }),
        entry.started ? h('div', { class: 'cr-card-note', text: dateTime(entry.started) }) : null,
        h('div', { class: 'cr-card-actions' }, timelapseLink(entry, online))
      ]);
    }))];
  }
