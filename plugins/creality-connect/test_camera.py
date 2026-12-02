import base64
import http.server
import json
import socket
import threading
import time
from types import SimpleNamespace

import pytest

import creality_connect_driver as driver
from fake_orca_host import FakeHost
from test_creality_connect import load_module, say, wait_for


OFFER = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 102\r\na=recvonly\r\n"
ANSWER = OFFER.replace("recvonly", "sendonly")
MDNS = "12345678-1234-4123-8123-1234567890ab.local"
CANDIDATE = f"a=candidate:abc 1 udp 2122260223 {MDNS} 50300 typ host generation 0 network-id 1\r\n"
ROUTABLE = OFFER + f"a=ice-pwd:{MDNS}\r\n" + CANDIDATE


@pytest.fixture
def camera(monkeypatch):
    class Camera(http.server.BaseHTTPRequestHandler):
        requests = []
        body = base64.b64encode(json.dumps({"type": "answer", "sdp": ANSWER}).encode())
        status = 200
        slow_headers = False

        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            self.requests.append((self.path, self.headers["Content-Type"], json.loads(base64.b64decode(raw))))
            if self.slow_headers:
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                try:
                    for _ in range(100):
                        time.sleep(0.025)
                        self.wfile.write(b"a")
                except OSError:
                    pass
                return
            self.send_response(self.status)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(self.body)))
            self.end_headers()
            self.wfile.write(self.body)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Camera) as server:
        monkeypatch.setattr(driver, "_CC_CAMERA_PORT", server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield Camera
        finally:
            server.shutdown()
            thread.join()


def test_camera_uses_printers_native_mime_and_both_answer_encodings(camera):
    for body in (camera.body, json.dumps({"type": "answer", "sdp": ANSWER}).encode()):
        camera.body = body
        assert driver.camera_answer("127.0.0.1", OFFER) == {
            "sdp": ANSWER, "canRouteCandidate": False, "routeCandidateApplied": False,
        }
    assert camera.requests == [("/call/webrtc_local", "plain/text", {"type": "offer", "sdp": OFFER})] * 2


def use_camera_routes(monkeypatch, routes):
    """Keep the real HTTP exchange local and substitute only route metadata."""
    connect = driver.http.client.HTTPConnection.connect
    connected = []

    class RouteSocket:
        def __init__(self, transport, local, peer):
            self.transport, self.local, self.peer = transport, local, peer

        def __getattr__(self, name):
            return getattr(self.transport, name)

        def getsockname(self):
            return self.local, self.transport.getsockname()[1]

        def getpeername(self):
            return self.peer, self.transport.getpeername()[1]

    def open_connection(connection):
        connect(connection)
        local, peer = routes[len(connected)]
        connected.append(connection)
        connection.sock = RouteSocket(connection.sock, local, peer)

    monkeypatch.setattr(driver.http.client.HTTPConnection, "connect", open_connection)
    return connected


def test_camera_bridge_reports_route_support_without_touching_first_offer(camera, monkeypatch):
    local, peer = "192.168.8.2", "192.168.8.3"
    connected = use_camera_routes(monkeypatch, [(local, peer)] * 2)
    assert driver.camera_answer("127.0.0.1", ROUTABLE) == {
        "sdp": ANSWER, "canRouteCandidate": True, "routeCandidateApplied": False,
    }
    assert driver.camera_answer("127.0.0.1", ROUTABLE, route_candidate=True) == {
        "sdp": ANSWER, "canRouteCandidate": True, "routeCandidateApplied": True,
    }
    assert len(connected) == 2
    assert [request[2]["sdp"] for request in camera.requests] == [
        ROUTABLE, ROUTABLE.replace(CANDIDATE, CANDIDATE.replace(MDNS, local)),
    ]


def test_camera_route_rechecks_the_second_http_socket_and_skips_post_if_unsafe(camera, monkeypatch):
    connected = use_camera_routes(monkeypatch, [("10.4.0.2", "10.4.0.3"), ("10.4.0.2", "100.64.0.4")])
    assert driver.camera_answer("127.0.0.1", ROUTABLE)["canRouteCandidate"] is True
    assert driver.camera_answer("127.0.0.1", ROUTABLE, route_candidate=True) == {
        "canRouteCandidate": False, "routeCandidateApplied": False, "routeCandidateSkipped": True,
    }
    assert len(connected) == 2
    assert len(camera.requests) == 1


@pytest.mark.parametrize("sdp", [
    OFFER, ROUTABLE + CANDIDATE, ROUTABLE.replace("abc 1", "abc 2"),
    ROUTABLE.replace("1 udp", "1 tcp"), ROUTABLE.replace("typ host", "typ srflx"),
    ROUTABLE.replace("50300", "0"), ROUTABLE.replace("50300", "65536"),
    ROUTABLE.replace(MDNS, "printer.local"),
    "v=0\r\n" + CANDIDATE + OFFER.split("\r\n", 1)[1],
])
def test_camera_route_does_not_guess_malformed_or_ambiguous_candidates(sdp):
    sock = SimpleNamespace(family=socket.AF_INET, getsockname=lambda: ("10.0.1.2", 30000),
                           getpeername=lambda: ("10.0.1.3", 8000))
    assert driver._camera_routed_offer(sdp, sock) is None


@pytest.mark.parametrize("family,local,peer", [
    (socket.AF_INET6, "fd00::1", "fd00::2"), (socket.AF_INET, "127.0.0.1", "10.0.1.2"),
    (socket.AF_INET, "169.254.1.2", "10.0.1.2"), (socket.AF_INET, "10.0.1.2", "127.0.0.1"),
    (socket.AF_INET, "10.0.1.2", "172.32.1.3"), (socket.AF_INET, "203.0.113.2", "192.168.1.1"),
])
def test_camera_route_rejects_non_rfc1918_or_non_ipv4_endpoints(family, local, peer):
    sock = SimpleNamespace(family=family, getsockname=lambda: (local, 30000), getpeername=lambda: (peer, 8000))
    assert driver._camera_routed_offer(ROUTABLE, sock) is None


def test_camera_rejects_redirect_wrong_answer_and_oversized_reply(camera):
    camera.status = 302
    with pytest.raises(driver.CameraOfferRejected):
        driver.camera_answer("127.0.0.1", OFFER)
    assert len(camera.requests) == 1
    camera.status = 200
    for invalid in (b"", b"{}", b"<html>not a camera</html>", b"x" * 100000):
        camera.body = invalid
        with pytest.raises(driver.CameraOfferRejected):
            driver.camera_answer("127.0.0.1", OFFER)


def test_slow_camera_headers_release_the_request_at_the_deadline(camera, monkeypatch):
    monkeypatch.setattr(driver, "_CC_CAMERA_TIMEOUT", 0.15)
    camera.slow_headers = True
    start = time.monotonic()
    with pytest.raises(ValueError) as failure:
        driver.camera_answer("127.0.0.1", OFFER)
    assert not isinstance(failure.value, driver.CameraOfferRejected)
    assert time.monotonic() - start < 1.5


@pytest.mark.parametrize("invalid", [None, "x" * 65537, "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n",
                                     OFFER + "m=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n"],
                         ids=["missing", "oversized", "audio", "data_channel"])
def test_camera_only_sends_a_bounded_video_offer(camera, invalid):
    with pytest.raises(ValueError):
        driver.camera_answer("127.0.0.1", invalid)
    assert not camera.requests


def test_camera_bridge_matches_request_and_uses_only_connected_printer(camera):
    host = FakeHost(language="en", presets=(), storage=None)
    plugin = load_module(host)
    screen = plugin.CrealityConnectScreen()
    screen.get_ui()

    class Connected:
        host = "127.0.0.1"
        state = "online"

        def running(self):
            return True

    screen._session = Connected()
    msg = {"type": "camera_offer", "requestId": 12, "tag": 0, "sdp": OFFER, "host": "example.invalid"}
    say(screen, dict(msg, tag=8))
    say(screen, dict(msg, routeCandidate="true"))
    assert not camera.requests
    say(screen, msg)
    assert wait_for(lambda: bool(screen.posted))
    assert screen.posted[-1] == {"type": "camera_answer", "requestId": 12, "tag": 0, "sdp": ANSWER,
                                 "canRouteCandidate": False, "routeCandidateApplied": False}
    assert len(camera.requests) == 1
    camera.status = 415
    say(screen, dict(msg, requestId=13))
    assert wait_for(lambda: len(screen.posted) == 2)
    assert screen.posted[-1] == {"type": "camera_answer", "requestId": 13, "tag": 0, "offerRejected": True}
    say(screen, dict(msg, requestId=14, routeCandidate=True))
    assert wait_for(lambda: len(screen.posted) == 3)
    assert screen.posted[-1] == {"type": "camera_answer", "requestId": 14, "tag": 0,
                                 "canRouteCandidate": False, "routeCandidateApplied": False,
                                 "routeCandidateSkipped": True}
    assert len(camera.requests) == 2


def test_replacing_webview_drops_a_late_camera_answer(monkeypatch):
    module = load_module(FakeHost(language="en", presets=(), storage=None))
    screen = module.CrealityConnectScreen()
    screen.get_ui()
    started = threading.Event()
    finish = threading.Event()

    class Connected:
        host = "127.0.0.1"
        state = "online"

        def running(self):
            return True

    def exchange(host, sdp, port, *, route_candidate):
        started.set()
        assert finish.wait(3)
        return {"sdp": ANSWER, "canRouteCandidate": False, "routeCandidateApplied": False}

    monkeypatch.setattr(module, "camera_answer", exchange)
    screen._session = Connected()
    msg = {"type": "camera_offer", "requestId": 1, "tag": 0, "sdp": OFFER}
    try:
        say(screen, msg)
        assert started.wait(2)
        old_lock = screen._camera_offer_lock
        say(screen, dict(msg, requestId=2))
        assert screen.posted == [{"type": "camera_answer", "requestId": 2, "tag": 0}]
        screen.get_ui()
    finally:
        finish.set()
    assert screen._camera_offer_lock is not old_lock
    assert wait_for(lambda: not old_lock.locked())
    assert len(screen.posted) == 1
