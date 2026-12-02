"""Look at the screen without OrcaSlicer and without a printer.

Starts an emulated printer and serves the screen on this computer, both ways
it runs in OrcaSlicer::

    python dev_preview.py --printing

    http://127.0.0.1:8970/bridge   the plugin's tab: the real plugin code behind a
                                   stand-in for OrcaSlicer's page bridge
    http://127.0.0.1:8970/direct   the page OrcaSlicer's Device tab opens

A development tool only: it is not part of the plugin package, and the server
it starts exists for this preview alone.
"""

import argparse
import http.server
import importlib.util
import json
import queue
import socketserver
import sys
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from creality_emulator import PROFILES, EmulatedPrinter  # noqa: E402
from fake_orca_host import FakeHost  # noqa: E402

# Stands in for the bridge OrcaSlicer adds to a plugin page.
_BRIDGE_SHIM = """<script>
(function () {
  var handlers = [];
  // Names this copy of the page; the server listens to the copy it met last.
  var copy = Date.now() + '-' + Math.random().toString(16).slice(2);
  window.orca = {
    postMessage: function (data) {
      fetch('/bridge/send?page=' + copy, { method: 'POST', body: JSON.stringify(data === undefined ? null : data) });
    },
    onMessage: function (callback) { handlers.push(callback); }
  };
  (function poll() {
    fetch('/bridge/poll?page=' + copy).then(function (r) {
      // A newer copy of the page has taken over: this one stops listening.
      return r.status === 410 ? null : r.json();
    }).then(function (messages) {
      if (!messages) return;
      messages.forEach(function (data) { handlers.forEach(function (handler) { handler(data); }); });
      poll();
    }, function () { setTimeout(poll, 1000); });
  })();
})();
</script>"""


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def serve(args):
    # Stands in for the plugin's folder in OrcaSlicer's data; dist/ is not in Git.
    storage = ROOT / "dist" / "preview-storage"
    storage.mkdir(parents=True, exist_ok=True)
    printer = EmulatedPrinter(args.profile, args.ws_port, args.printer_http_port, args.camera_port, tick=1.0)
    if args.printing:
        printer.begin_print()
    printer.start()
    address = "127.0.0.1:%d" % printer.http_port
    host = FakeHost(language=args.language, storage=storage, presets=(
        ("Emulated " + args.profile, {"host_type": "crealityprint", "print_host": address}),
    )).install()
    spec = importlib.util.spec_from_file_location("creality_connect_plugin", ROOT / "creality_connect_plugin.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.CC_WS_PORT = printer.ws_port
    screen = host.load_plugin()
    # The real host calls on_load after loading; it reads the interface language
    # here, on the main thread, where app_info is allowed.
    screen.on_load()
    lock = threading.Lock()
    # Only the copy of the page loaded last talks to the plugin, as in OrcaSlicer's tab.
    # Each copy gets its own queue, so a request left waiting by an older copy takes nothing.
    page = {"id": "", "outbox": queue.Queue(), "seen": set()}
    screen.post_message = lambda message: page["outbox"].put(message)

    def current(asked):
        """Whether ``asked`` names the newest copy of the page; a new name takes over."""
        with lock:
            if asked and asked not in page["seen"]:
                page["seen"].add(asked)
                page["id"] = asked
                page["outbox"] = queue.Queue()
            return asked == page["id"]

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send(self, body, content_type="text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            path = url.path
            asked = urllib.parse.parse_qs(url.query).get("page", [""])[0]
            if path == "/":
                self._send('<!doctype html><meta charset="utf-8"><title>Creality Connect preview</title>'
                           '<p><a href="/bridge">The plugin tab</a></p>'
                           '<p><a href="/direct#%s">The Device tab page</a></p>' % address)
            elif path == "/bridge":
                with lock:
                    html = screen.get_ui()
                self._send(html.replace("<body>", "<body>" + _BRIDGE_SHIM, 1))
            elif path == "/direct":
                self._send(module.render_page("direct", args.language, args.theme))
            elif path == "/bridge/poll":
                if not current(asked):
                    self.send_error(410)
                    return
                outbox = page["outbox"]
                messages = []
                try:
                    messages.append(outbox.get(timeout=20))
                    while True:
                        messages.append(outbox.get_nowait())
                except queue.Empty:
                    pass
                self._send(json.dumps(messages), "application/json")
            else:
                self.send_error(404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            url = urllib.parse.urlsplit(self.path)
            if url.path != "/bridge/send":
                self.send_error(404)
                return
            if current(urllib.parse.parse_qs(url.query).get("page", [""])[0]):
                with lock:
                    screen.on_message(json.loads(body.decode("utf-8")))
            self._send("{}", "application/json")

    server = _Server(("127.0.0.1", args.port), Handler)
    print("plugin tab   http://127.0.0.1:%d/bridge" % args.port)
    print("device tab   http://127.0.0.1:%d/direct#%s" % (args.port, address))
    print("printer      ws://127.0.0.1:%d  http://%s" % (printer.ws_port, address))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        screen.on_unload()
        printer.stop()
    return 0


def main():
    parser = argparse.ArgumentParser(description="Preview the Creality Connect screen with an emulated printer")
    parser.add_argument("--port", type=int, default=8970)
    parser.add_argument("--profile", choices=PROFILES, default="k1c_cfs")
    parser.add_argument("--language", default="ru")
    parser.add_argument("--theme", default="creality", help="starting look of the /direct page")
    parser.add_argument("--printing", action="store_true")
    parser.add_argument("--ws-port", type=int, default=9999, help="the page on /direct always uses 9999")
    parser.add_argument("--printer-http-port", type=int, default=8980)
    parser.add_argument("--camera-port", type=int, default=8000)
    return serve(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
