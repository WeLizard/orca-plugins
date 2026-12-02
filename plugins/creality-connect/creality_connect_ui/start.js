  // ---- start ---------------------------------------------------------------

  function startBridge() {
    window.orca.onMessage(onPluginMessage);
    bridge.post({ type: 'ready', tag: app.tag });
    window.setInterval(function () { if (!document.hidden) bridge.post({ type: 'alive' }); }, ALIVE_MS);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) bridge.post({ type: 'alive' }); });
  }

  if (app.mode === 'bridge') {
    // OrcaSlicer adds window.orca before the page's own scripts; wait briefly in case it is late.
    var waited = 0;
    (function waitForHost() {
      if (window.orca && typeof window.orca.postMessage === 'function') { startBridge(); return; }
      waited += 1;
      if (waited < 80) window.setTimeout(waitForHost, 50);
    })();
  } else if (BOOT.deviceCamera) {
    var target = parseAddress(BOOT.deviceCamera.address);
    if (target) connectTo(target, BOOT.deviceCamera.name || '');
  } else {
    var saved = recall('cc-theme');
    if (THEMES.indexOf(saved) !== -1) app.theme = saved;
    var asked = '';
    try { asked = decodeURIComponent(window.location.hash.replace(/^#/, '')); } catch (error) { asked = ''; }
    var address = parseAddress(asked) || parseAddress(recall('cc-address'));
    if (address) connectTo(address, '');
  }
  if (!chartObserver) window.addEventListener('resize', redrawChart);
  if (typeof MutationObserver === 'function') {
    new MutationObserver(redrawChart).observe(document.documentElement, {
      attributes: true, attributeFilter: ['data-orca-theme']
    });
  }
  render();
