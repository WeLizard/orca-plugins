"""Bounded loopback-only Device page and the existing camera exchange."""

import http.server
import json
import os
import re
import socket
import threading
import time


_DEVICE_ROUTE = re.compile(r"/device/([0-9a-f]{32})(?:/(camera|camera-key))?")
_DEVICE_BODY_LIMIT = 132 * 1024
_DEVICE_CLIENT_LIMIT = 6
_DEVICE_KEY_LIMIT = 64
_DEVICE_KEY_SECONDS = 15 * 60


class DeviceCameraServer(http.server.HTTPServer):
    allow_reuse_address = os.name != "nt"
    _retired_lock = threading.Lock()
    _retired = set()

    def __init__(self, port, page, exchange):
        with self._retired_lock:
            self._retired.intersection_update(server for server in tuple(self._retired) if server.has_workers())
            if self._retired:
                raise RuntimeError("previous Device camera is closing")
        self.page = page
        self.exchange = exchange
        self._clients = threading.BoundedSemaphore(_DEVICE_CLIENT_LIMIT)
        self._lock = threading.Lock()
        self._keys = {}
        self._busy = set()
        self._sockets = set()
        self._workers = set()
        self.cancelled = threading.Event()
        self._closed = False
        self._worker = None
        super().__init__(("127.0.0.1", port), _DeviceRequest)
        self.authority = "127.0.0.1:%d" % self.server_address[1]
        self.origin = "http://" + self.authority

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def start(self):
        worker = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1},
                                  daemon=True, name="creality-device-http")
        worker.start()
        self._worker = worker

    def stop(self):
        with self._retired_lock:
            self._retired.add(self)
        with self._lock:
            self._closed = True
            self.cancelled.set()
            self._keys.clear()
            sockets = tuple(self._sockets)
            workers = tuple(self._workers)
        for transport in sockets:
            try:
                transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if self._worker is not None:
            self.shutdown()
            self._worker.join(timeout=1)
        self.server_close()
        deadline = time.monotonic() + 3
        for worker in workers:
            worker.join(timeout=max(0, deadline - time.monotonic()))
        if not self.has_workers():
            with self._retired_lock:
                self._retired.discard(self)

    def has_workers(self):
        with self._lock:
            return bool(self._workers)

    def process_request(self, request, client_address):
        if not self._clients.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self._lock:
            if self._closed:
                self._clients.release()
                self.shutdown_request(request)
                return
            self._sockets.add(request)
            worker = threading.Thread(target=self._serve_one, args=(request, client_address),
                                      daemon=True, name="creality-device-request")
            self._workers.add(worker)
            try:
                worker.start()
                return
            except (PermissionError, RuntimeError):
                self._workers.discard(worker)
        self._finish_request(request)

    def _serve_one(self, request, client_address):
        # Bound initial headers and body even when a local client trickles bytes.
        def expire():
            try:
                request.shutdown(socket.SHUT_RD)
            except OSError:
                pass

        timer = threading.Timer(3, expire)
        timer.daemon = True
        timer.name = "creality-device-deadline"
        try:
            request.settimeout(3)
            timer.start()
            self.finish_request(request, client_address)
        except (OSError, RuntimeError):
            pass
        finally:
            timer.cancel()
            if timer.ident is not None:
                timer.join()
            self._finish_request(request)
            with self._lock:
                self._workers.discard(threading.current_thread())

    def _finish_request(self, request):
        with self._lock:
            self._sockets.discard(request)
        self.shutdown_request(request)
        self._clients.release()

    def issue_key(self, profile_id):
        with self._lock:
            if self._closed:
                return ""
            now = time.monotonic()
            for key, (_, deadline, _) in tuple(self._keys.items()):
                if deadline <= now:
                    del self._keys[key]
            if len(self._keys) >= _DEVICE_KEY_LIMIT:
                del self._keys[next(iter(self._keys))]
            key = os.urandom(24).hex()
            self._keys[key] = (profile_id, now + _DEVICE_KEY_SECONDS, False)
            return key

    def claim(self, key, profile_id):
        with self._lock:
            lease = self._keys.get(key)
            if self._closed:
                return 429
            if lease is None or lease[0] != profile_id or lease[2]:
                return 403
            if lease[1] <= time.monotonic():
                return 409
            if profile_id in self._busy:
                return 429
            # One exchange per key. A successful reply carries the replacement.
            self._keys[key] = (profile_id, lease[1], True)
            self._busy.add(profile_id)
            return 200

    def finish_exchange(self, profile_id):
        with self._lock:
            self._busy.discard(profile_id)

    def handle_error(self, request, client_address):
        # Request headers and SDP must stay out of HTTP logs.
        pass


class _DeviceRequest(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, *, html=False):
        if not html:
            body = json.dumps(body, separators=(",", ":"))
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _route(self, write):
        host = self.headers.get_all("Host", [])
        origin = self.headers.get_all("Origin", [])
        fetch_site = self.headers.get_all("Sec-Fetch-Site", [])
        allowed_sites = ([], ["same-origin"]) if write else ([], ["same-origin"], ["none"])
        if (host != [self.server.authority]
                or (origin != [self.server.origin] if write else origin not in ([], [self.server.origin]))
                or fetch_site not in allowed_sites):
            self._send(403, {})
            return None
        route = _DEVICE_ROUTE.fullmatch(self.path)
        if route is None or write != bool(route[2]):
            self._send(404, {})
            return None
        return route

    def do_GET(self):
        route = self._route(False)
        if route is None:
            return
        if self.server.page(route[1], None) is None:
            self._send(404, {})
            return
        page = self.server.page(route[1], self.server.issue_key(route[1]))
        self._send(200, page, html=True) if page is not None else self._send(404, {})

    def do_POST(self):
        route = self._route(True)
        if route is None:
            return
        length = self.headers.get_all("Content-Length", [])
        if (self.headers.get_all("Content-Type", []) != ["application/json"]
                or self.headers.get("Transfer-Encoding") is not None
                or len(length) != 1 or not re.fullmatch(r"[0-9]{1,6}", length[0])):
            self._send(400, {})
            return
        length = int(length[0])
        if length > _DEVICE_BODY_LIMIT:
            self._send(413, {})
            return
        try:
            raw = self.rfile.read(length)
            body = json.loads(raw) if len(raw) == length else None
        except (ValueError, RecursionError):
            body = None
        profile_id = route[1]
        if route[2] == "camera-key":
            if body != {} or self.server.page(profile_id, None) is None:
                self._send(404, {})
                return
            self._send(200, {"key": self.server.issue_key(profile_id)})
            return
        key = self.headers.get_all("X-Creality-Camera-Key", [])
        if (len(key) != 1 or not re.fullmatch(r"[0-9a-f]{48}", key[0])
                or not isinstance(body, dict) or set(body) != {"sdp", "routeCandidate"}
                or not isinstance(body["sdp"], str) or not 0 < len(body["sdp"]) <= 65536
                or type(body["routeCandidate"]) is not bool):
            self._send(400, {})
            return
        status = self.server.claim(key[0], profile_id)
        if status != 200:
            self._send(status, {})
            return
        try:
            result = self.server.exchange(profile_id, body["sdp"], body["routeCandidate"], self.server.cancelled)
            self._send(200, {**result, "key": self.server.issue_key(profile_id)})
        finally:
            self.server.finish_exchange(profile_id)
