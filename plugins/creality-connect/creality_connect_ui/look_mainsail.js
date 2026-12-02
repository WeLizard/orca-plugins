  /*
   * The Mainsail look: a sidebar of pages and a dashboard of panels with a
   * title strip - status, toolhead with the cross control, miscellaneous
   * outputs on the left; camera, temperatures with their chart and the CFS on
   * the right.
   */
  LOOKS.mainsail = {
    // The mark in the bar, drawn for this plugin in the manner of Mainsail's sail.
    mark: '<svg viewBox="0 30 1000 910"><g fill="#d41216" stroke="#d41216" stroke-width="10" stroke-linejoin="round"><path d="M500.0 50.0L574.0 183.0L163.0 922.0L15.0 922.0Z"/><path d="M596.0 222.6L690.1 391.8L523.1 692.0L424.1 692.0L296.2 922.0L207.0 922.0Z"/><path d="M712.1 431.3L985.0 922.0L805.8 922.0L622.5 592.4Z"/><path d="M600.5 632.0L761.8 922.0L695.0 922.0L567.1 692.0Z"/></g></svg>',

    frame: function () {
      return h('div', { class: 'ms-shell' }, [h('div', { id: 'ms-nav' }), h('div', { id: 'ms-page', class: 'ms-page' })]);
    },

    paint: function (view, online) {
      part(slotOf('ms-nav'), 'ms-nav', [app.page], function () { return webNav('ms-nav', true); });
      webPageFrame('ms', function () {
        return h('div', { class: 'ms-cols' }, [
          h('div', { class: 'ms-col' }, [h('div', { id: 'ms-status' }), h('div', { id: 'ms-toolhead' }), h('div', { id: 'ms-misc' })]),
          h('div', { class: 'ms-col' }, [h('div', { id: 'ms-camera' }), h('div', { id: 'ms-temps' }), h('div', { id: 'ms-cfs' })])
        ]);
      });
      if (app.page !== 'dashboard') { webListPage('ms', view, online, false); return; }

      webStatusPanel(slotOf('ms-status'), 'ms-status', view, online, false);
      toolheadPanel(slotOf('ms-toolhead'), 'ms-toolhead', view, online, false, function () {
        return [msCross(view, online), stepPicker(P.MOVE_STEPS)];
      });
      part(slotOf('ms-misc'), 'ms-misc', [view.fans, view.light, online], function () {
        var body = outputs(view, online);
        return body && panel({ icon: 'fan', title: t('misc_title') }, body);
      });
      part(slotOf('ms-camera'), 'ms-camera', [view.camera, app.cameraOn, app.host], function () {
        return view.camera ? panel({ icon: 'camera', title: t('camera_title'), tools: cameraTools(view) }, cameraScreen(view)) : null;
      });
      temperaturePanel(slotOf('ms-temps'), 'ms-temps', view, online, false);
      part(slotOf('ms-cfs'), 'ms-cfs', [view.boxes, view.cfsConnected, app.slot, app.slotRefresh,
        feedBarSignature(view, online), rfidActionBlock(view, online), rfidPendingKey(), online], function () {
        var body = cfsBody(view, online);
        return body && panel({ icon: 'spool', title: t('cfs_card_title'), tools: [spoolRefreshButton(online)] }, body);
      });
    }
  };

  // Mainsail's cross: X and Y around homing, Z in its own column; the step is chosen below it.
  function msCross(view, online) {
    function button(axis, direction, name, label) {
      return h('button', { class: 'btn cross-btn', type: 'button', disabled: Boolean(moveBlock(view, online, axis)), title: label,
                           'aria-label': label, onclick: function () { moveAxis(axis, direction); } }, [icon(name), h('span', { text: label })]);
    }
    var block = Boolean(moveBlock(view, online, ''));
    return h('div', { class: 'cross' }, [
      h('span'), button('y', 1, 'up', 'Y+'), h('span'), button('z', 1, 'up', 'Z+'),
      button('x', -1, 'left', 'X-'),
      h('button', { class: 'btn cross-btn home', type: 'button', disabled: block, title: t('move_home_xy'), 'aria-label': t('move_home_xy'),
                    onclick: function () { homeAxes('xy'); } }, [icon('home'), h('span', { text: 'XY' })]),
      button('x', 1, 'right', 'X+'),
      h('button', { class: 'btn cross-btn home', type: 'button', disabled: block, title: t('move_home_z'), 'aria-label': t('move_home_z'),
                    onclick: function () { homeAxes('z'); } }, [icon('home'), h('span', { text: 'Z' })]),
      h('span'), button('y', -1, 'down', 'Y-'), h('span'), button('z', -1, 'down', 'Z-')
    ]);
  }
