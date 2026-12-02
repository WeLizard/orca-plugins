  /*
   * The Fluidd look: a narrow rail of page icons and a dashboard of cards in
   * up to three columns, each card folding away from its header. The toolhead
   * moves by rows of distances per axis, the print shows a progress ring.
   */
  var FL_DISTANCES = [100, 10, 1, 0.1];

  LOOKS.fluidd = {
    // The mark in the bar, drawn for this plugin in the manner of Fluidd's layers.
    mark: '<svg viewBox="0 50 1000 900"><path fill="#0146a6" d="M496.1672,64.289c-8.2432,1.2904-17.1643,8.4571-21.5481,15.4232L255.4324,446.059 c-7.4043,12.2882,2.8642,25.1982,16.4457,19.4438c67.2745-29.8115,133.4228-62.5333,200.8909-91.8765 c14.021-6.098,27.8511-14.3745,43.3225-6.9984l214.1679,99.5823c10.5255,4.5889,21.4664-0.5749,19.882-12.8786 c-70.1221-124.3611-144.173-246.8741-216.3288-370.2128C525.9784,69.0621,512.3616,61.754,496.1672,64.289z M496.1843,410.0342 c-7.4101,1.008-17.3809,6.3506-24.4141,9.5557c-69.7266,31.7753-139.3976,65.0094-208.5162,98.2392 c-21.545,10.3581-44.4139,18.1153-58.4198,38.5029c-28.1695,41.0049-50.2735,89.9886-78.288,131.5446 c-6.1125,13.9672,2.1669,24.4223,17.1402,19.1395c17.4628-6.1611,38.7895-18.6935,56.3002-26.6345 c70.4343-31.9417,141.0375-63.7999,211.8342-94.9212c24.145-10.6138,52.8153-25.3483,76.9238-33.9879 c2.9313-1.0505,9.2967-2.7821,12.2268-2.8358c9.3793-0.1718,36.0202,13.337,46.0916,17.8356 c104.4731,46.665,207.5216,96.8496,311.6978,144.018c12.2579,0.6719,16.4215-9.5322,11.9143-19.987 c-27.3962-42.0848-49.1275-91.4608-77.0695-132.7632c-10.4496-15.4461-18.8771-19.7455-35.0291-27.9207 c-56.4943-28.5939-114.7654-54.5293-171.9002-81.8974c-22.3501-10.7059-47.0753-25.2008-69.584-34.3331 C510.1332,410.7656,503.8007,408.9982,496.1843,410.0342z M496.182,593.8898c-6.8215,0.8869-17.4386,6.8204-24.087,9.8785 C372.0328,649.7943,272.615,698.845,173.3257,746.6467c-23.4206,11.2756-50.303,22.656-72.6049,35.3091 c-42.2975,23.9977-60.1436,72.517-89.7444,109.097C0.9101,906.1171,8.5943,927.2709,27.2605,929.4 c80.4885-0.9132,161.2429,1.6498,241.5686-1.3184c10.1296-1.5656,19.4174-6.2807,27.2806-12.6876l179.0063-177.7093 c19.1807-13.7927,39.9529-10.8716,56.7771,4.8292l146.9905,169.757c9.3555,8.6899,20.9348,14.7909,33.8347,16.1255 c85.1313-0.9222,170.6403,1.6772,255.5529-1.3143c15.1644-4.8395,19.9281-22.375,12.3011-35.7237 c-26.5274-34.7686-41.5932-82.3874-81.4452-104.4066c-126.4503-60.0013-249.3244-128.6541-376.508-187.0426 C513.7845,595.8534,506.3157,592.5723,496.182,593.8898z"/><path fill="#0199fb" d="M898.127,786.9518c-126.4503-60.0013-249.3244-128.6541-376.508-187.0426 c-7.1791-3.2958-13.4564-6.08-20.9948-6.3007v135.266c10.6666,0.2908,21.0596,5.045,30.2689,13.6394l146.9905,169.757 c9.3555,8.6899,20.9348,14.7908,33.8347,16.1255c85.1313-0.9222,170.6403,1.6772,255.5529-1.3143 c15.1644-4.8395,19.928-22.375,12.3011-35.7238C953.0447,856.5898,937.9789,808.971,898.127,786.9518z"/><path fill="#019bfc" d="M792.6054,557.7403c-10.4496-15.4461-18.8771-19.7455-35.0292-27.9207 c-56.4943-28.5939-114.7654-54.5293-171.9001-81.8975c-22.3501-10.7059-47.0754-25.2007-69.584-34.3331 c-5.2391-2.1256-10.1237-3.6515-15.4679-3.8344v138.8986c9.899,0.4092,35.5885,13.4194,45.4387,17.8192 c104.4731,46.665,207.5216,96.8496,311.6978,144.018c12.2579,0.6719,16.4215-9.5322,11.9142-19.987 C842.2787,648.4187,820.5474,599.0427,792.6054,557.7403z"/><path fill="#0099fc" d="M532.8126,83.1188c-6.9368-12.4465-18.4091-19.5956-32.1884-19.3119v299.9733 c4.6937-0.2708,9.4954,0.4773,14.4672,2.8477l214.168,99.5823c10.5255,4.5889,21.4664-0.5749,19.882-12.8786 C679.0193,328.9705,604.9684,206.4575,532.8126,83.1188z"/></svg>',

    frame: function () {
      return h('div', { class: 'fl-shell' }, [h('div', { id: 'fl-nav' }), h('div', { id: 'fl-page', class: 'fl-page' })]);
    },

    paint: function (view, online) {
      part(slotOf('fl-nav'), 'fl-nav', [app.page], function () { return webNav('fl-rail', false); });
      webPageFrame('fl', function () {
        return h('div', { class: 'fl-cols' }, [
          h('div', { class: 'fl-col' }, [h('div', { id: 'fl-status' }), h('div', { id: 'fl-camera' })]),
          h('div', { class: 'fl-col' }, [h('div', { id: 'fl-toolhead' }), h('div', { id: 'fl-outputs' })]),
          h('div', { class: 'fl-col' }, [h('div', { id: 'fl-temps' }), h('div', { id: 'fl-cfs' })])
        ]);
      });
      if (app.page !== 'dashboard') { webListPage('fl', view, online, false); return; }

      webStatusPanel(slotOf('fl-status'), 'fl-status', view, online, true);
      part(slotOf('fl-camera'), 'fl-camera', [view.camera, app.cameraOn, app.host, app.folded.camera], function () {
        return view.camera ? panel({ icon: 'camera', title: t('camera_title'), tools: cameraTools(view), key: 'camera', foldable: true }, cameraScreen(view)) : null;
      });
      toolheadPanel(slotOf('fl-toolhead'), 'fl-toolhead', view, online, true, function () {
        return flRows(view, online);
      });
      part(slotOf('fl-outputs'), 'fl-outputs', [view.fans, view.light, online, app.folded.outputs], function () {
        var body = outputs(view, online);
        return body && panel({ icon: 'fan', title: t('outputs_title'), key: 'outputs', foldable: true }, body);
      });
      temperaturePanel(slotOf('fl-temps'), 'fl-temps', view, online, true);
      part(slotOf('fl-cfs'), 'fl-cfs', [view.boxes, view.cfsConnected, app.slot, app.slotRefresh,
        feedBarSignature(view, online), rfidActionBlock(view, online), rfidPendingKey(), online, app.folded.cfs], function () {
        var body = cfsBody(view, online);
        return body && panel({ icon: 'spool', title: t('cfs_card_title'), tools: [spoolRefreshButton(online)], key: 'cfs', foldable: true }, body);
      });
    }
  };

  // Fluidd's rows: each axis with its distances, back on the left and forward on the right.
  function flRows(view, online) {
    return h('div', { class: 'jog-rows' }, ['x', 'y', 'z'].map(function (axis) {
      var block = Boolean(moveBlock(view, online, axis));
      function button(distance) {
        return h('button', { class: 'btn jog' + (distance < 0 ? ' back' : ''), type: 'button', disabled: block,
                             'aria-label': axis.toUpperCase() + (distance > 0 ? '+' : '') + distance,
                             onclick: function () { moveBy(axis, distance); }, text: (distance > 0 ? '+' : '') + distance });
      }
      return h('div', { class: 'jog-row' }, [h('span', { class: 'jog-axis', text: axis.toUpperCase() })]
        .concat(FL_DISTANCES.map(function (d) { return button(-d); }))
        .concat(FL_DISTANCES.slice().reverse().map(function (d) { return button(d); })));
    }));
  }
