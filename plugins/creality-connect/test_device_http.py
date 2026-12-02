"""The production Device HTTP surface, exercised without connecting hardware."""

import http.client
import http.server
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest

from creality_connect_local_http import DeviceCameraServer
from fake_orca_host import FakeHost
from test_creality_connect import load_module, say
from test_native_orca import boot, config_boot


_OFFER = "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"


def select(plugin, root, address, name, settings=None):
    if settings is None:
        settings = plugin.load_settings(root)
    settings.update(address=address, name=name)
    (root / plugin.SETTINGS_FILE).write_text(json.dumps(settings), encoding="utf-8")


@contextmanager
def device_screen(root):
    host = FakeHost(storage=root)
    plugin = load_module(host)
    screen = host.load_plugin()
    screen.on_load()
    try:
        yield plugin, screen, host
    finally:
        screen.on_unload()


def request(url, method="GET", suffix="", *, body=None, key=None, headers=None):
    parsed = urlsplit(url)
    defaults = {}
    if method == "POST":
        defaults = {"Origin": "http://" + parsed.netloc, "Content-Type": "application/json"}
        body = json.dumps(body if body is not None else {})
    if key is not None:
        defaults["X-Creality-Camera-Key"] = key
    if headers is not None:
        defaults.update(headers)
    defaults = {name: value for name, value in defaults.items() if value is not None}
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=3)
    try:
        connection.request(method, parsed.path + suffix, body, defaults)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read().decode("utf-8")
    finally:
        connection.close()


def url_for(screen):
    url = config_boot(screen.get_config_ui())["deviceUrl"]
    assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/device/[0-9a-f]{32}", url)
    return url


def test_device_camera_is_scoped_to_each_saved_device_and_strips_browser_headers(tmp_path, monkeypatch):
    with device_screen(tmp_path) as (plugin, screen, _):
        select(plugin, tmp_path, "one.local:8001", "First",
               {"connections": {"one.local:8001": {"webrtcPort": 9001}, "two.local": {"webrtcPort": 9002}}})
        assert plugin._device_service(tmp_path).listener is None
        first = url_for(screen)
        status, headers, markup = request(first)
        assert status == 200
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        page = boot(markup)
        device = page["deviceCamera"]
        assert (page["mode"], device["address"], device["name"]) == ("direct", "one.local:8001", "First")
        assert set(page["connections"]) == {"one.local:8001"}
        assert device["key"] not in first
        registry = (tmp_path / plugin._DEVICE_SETTINGS_FILE).read_text(encoding="utf-8")
        assert device["key"] not in registry

        calls = []
        monkeypatch.setattr(plugin, "_device_camera_exchange",
                            lambda *args: (calls.append(args[:4]), {"sdp": _OFFER, "canRouteCandidate": True})[1])
        select(plugin, tmp_path, "two.local", "Second")
        second = url_for(screen)
        payload = {"sdp": _OFFER, "routeCandidate": False}
        assert request(second, "POST", "/camera", body=payload, key=device["key"])[0] == 403
        assert request(first, "POST", "/camera", body=dict(payload, host="wrong"), key=device["key"])[0] == 400
        assert calls == []
        status, _, text = request(first, "POST", "/camera", body=payload, key=device["key"],
                                  headers={"X-API-Key": "never-forward"})
        assert status == 200 and json.loads(text)["sdp"] == _OFFER
        assert calls == [("one.local", _OFFER, 9001, False)]
        assert request(first, "POST", "/camera", body=payload, key=device["key"])[0] == 403


def test_device_camera_rejects_foreign_origins_and_renews_only_before_exchange(tmp_path, monkeypatch):
    with device_screen(tmp_path) as (plugin, screen, _):
        select(plugin, tmp_path, "camera.local", "Camera")
        url = url_for(screen)
        markup = request(url)[2]
        key = boot(markup)["deviceCamera"]["key"]
        server = plugin._device_service(tmp_path).listener
        calls = []
        monkeypatch.setattr(plugin, "_device_camera_exchange",
                            lambda *args: (calls.append(args[:4]), {"routeCandidateApplied": True})[1])
        payload = {"sdp": _OFFER, "routeCandidate": True}
        for headers in ({"Host": "attacker.example"}, {"Origin": "https://attacker.example"},
                        {"Origin": None}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            assert request(url, "POST", "/camera", body=payload, key=key, headers=headers)[0] == 403
        assert request(url, "POST", "/camera", body=payload)[0] == 400
        assert request(url, "POST", "/camera", body={"sdp": "x" * (132 * 1024), "routeCandidate": False},
                       key=key)[0] == 413
        assert request(url, headers={"Host": "attacker.example"})[0] == 403
        assert request(url, "OPTIONS", "/camera")[0] != 200
        assert not calls
        with server._lock:
            server._keys[key] = (urlsplit(url).path.rsplit("/", 1)[1], 0, False)
        assert request(url, "POST", "/camera", body=payload, key=key)[0] == 409
        assert not calls
        fresh = json.loads(request(url, "POST", "/camera-key")[2])["key"]
        assert fresh != key
        assert request(url, "POST", "/camera", body=payload, key=fresh)[0] == 200
        assert calls == [("camera.local", _OFFER, 8000, True)]


def test_primary_owns_listener_and_restarts_with_same_url(tmp_path):
    with device_screen(tmp_path) as (plugin, screen, host):
        select(plugin, tmp_path, "camera.local", "Camera")
        url = url_for(screen)
        server = plugin._device_service(tmp_path).listener
        screen.on_load()
        screen.get_ui()
        assert plugin._device_service(tmp_path).listener is server
        launcher = host.capabilities[1]()
        assert url_for(launcher) == url
        launcher.on_unload()
        assert plugin._device_service(tmp_path).listener is server
        assert request(url)[0] == 200
    assert not server._worker.is_alive()
    with device_screen(tmp_path) as (plugin, screen, _):
        assert plugin._device_service(tmp_path).listener is not None
        assert url_for(screen) == url
        assert request(url)[0] == 200


def test_one_camera_exchange_per_device_even_with_two_current_keys(tmp_path, monkeypatch):
    with device_screen(tmp_path) as (plugin, screen, _):
        select(plugin, tmp_path, "camera.local", "Camera")
        url = url_for(screen)
        first = boot(request(url)[2])["deviceCamera"]["key"]
        second = boot(request(url)[2])["deviceCamera"]["key"]
        running, finish = threading.Event(), threading.Event()

        def exchange(*_):
            running.set()
            assert finish.wait(3)
            return {}

        monkeypatch.setattr(plugin, "_device_camera_exchange", exchange)
        payload = {"sdp": _OFFER, "routeCandidate": False}
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(request, url, "POST", "/camera", body=payload, key=first)
            try:
                assert running.wait(2)
                assert request(url, "POST", "/camera", body=payload, key=second)[0] == 429
            finally:
                finish.set()
            assert pending.result(timeout=3)[0] == 200


def test_listener_closes_if_its_first_address_cannot_be_saved(tmp_path, monkeypatch):
    with device_screen(tmp_path) as (plugin, screen, _):
        select(plugin, tmp_path, "camera.local", "Camera")
        monkeypatch.setattr(plugin, "write_if_changed", lambda *_: False)
        assert config_boot(screen.get_config_ui())["deviceUrl"] == ""
        assert plugin._device_service(tmp_path).listener is None


def test_unload_cancels_the_real_upstream_exchange_before_restarting(tmp_path):
    started, ended = threading.Event(), threading.Event()

    class Camera(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            started.set()
            try:
                self.connection.settimeout(4)
                if self.connection.recv(1) == b"":
                    ended.set()
            except OSError:
                pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Camera) as camera:
        camera_thread = threading.Thread(target=camera.serve_forever, daemon=True)
        camera_thread.start()
        try:
            with device_screen(tmp_path) as (plugin, screen, _):
                select(plugin, tmp_path, "127.0.0.1", "Camera",
                       {"connections": {"127.0.0.1": {"webrtcPort": camera.server_port}}})
                url = url_for(screen)
                key = boot(request(url)[2])["deviceCamera"]["key"]
                listener = plugin._device_service(tmp_path).listener
                with ThreadPoolExecutor(max_workers=1) as worker:
                    pending = worker.submit(request, url, "POST", "/camera",
                                            body={"sdp": _OFFER, "routeCandidate": False}, key=key)
                    assert started.wait(2)
                    start = time.monotonic()
                    screen.on_unload()
                    assert time.monotonic() - start < 1.5
                    assert ended.wait(1)
                    assert not listener.has_workers() and not listener._worker.is_alive()
                    assert not any(thread.name in ("creality-device-request", "creality-device-deadline",
                                                   "creality-camera-deadline") for thread in threading.enumerate())
                    with pytest.raises(OSError):
                        pending.result(timeout=2)
            with device_screen(tmp_path) as (_, screen, _):
                assert url_for(screen) == url
        finally:
            camera.shutdown()
            camera_thread.join(timeout=1)


def test_connection_options_reply_keeps_the_live_printer_link(tmp_path):
    with device_screen(tmp_path) as (plugin, screen, host):
        select(plugin, tmp_path, "one.local", "First")
        first = url_for(screen)
        screen.get_ui()
        screen._open_session = lambda: None
        select(plugin, tmp_path, "two.local", "Second")
        launcher = host.capabilities[1]()
        second = url_for(launcher)
        assert first != second
        say(screen, {"type": "connection_options", "tag": 0, "options": {"webrtcPort": 9001}})
        assert screen.posted[-1]["devicePage"] == first
        assert plugin.load_settings(tmp_path)["address"] == "two.local"
        assert boot(request(first)[2])["connections"]["one.local"]["webrtcPort"] == 9001


def test_denied_bind_keeps_existing_capabilities_and_allows_explicit_retry(tmp_path, monkeypatch):
    with device_screen(tmp_path) as (plugin, screen, host):
        select(plugin, tmp_path, "camera.local", "Camera")

        def denied(*_):
            raise PermissionError("local socket denied")

        with monkeypatch.context() as patch:
            patch.setattr(plugin, "DeviceCameraServer", denied)
            config = config_boot(screen.get_config_ui())
            assert config["deviceSelected"] and config["deviceUrl"] == ""
            assert config["deviceStatus"] == "permission"
            assert host.capabilities[2]().get_agent_info().id == "creality-connect-cfs"
            assert boot(screen.get_ui())["mode"] == "bridge"
        say(screen, {"type": "device_link", "tag": 0})
        assert screen.posted[-1]["type"] == "device_link"
        assert request(screen.posted[-1]["devicePage"])[0] == 200


def test_occupied_saved_port_never_switches_device_address(tmp_path):
    with device_screen(tmp_path) as (plugin, screen, _):
        select(plugin, tmp_path, "camera.local", "Camera")
        url = url_for(screen)
    port = urlsplit(url).port
    occupier = DeviceCameraServer(port, lambda *_: None, lambda *_: {})
    try:
        with device_screen(tmp_path) as (plugin, screen, _):
            config = config_boot(screen.get_config_ui())
            assert config["deviceUrl"] == "" and config["deviceStatus"] == "port_busy"
            assert plugin._device_service(tmp_path).listener is None
            assert plugin._device_service(tmp_path).port == port
    finally:
        occupier.stop()
    with device_screen(tmp_path) as (_, screen, _):
        assert url_for(screen) == url


def test_confirmed_new_port_persists_only_after_successful_save(tmp_path, monkeypatch):
    with device_screen(tmp_path) as (plugin, screen, _):
        select(plugin, tmp_path, "camera.local", "Camera")
        old_url = url_for(screen)
        old_registry = (tmp_path / plugin._DEVICE_SETTINGS_FILE).read_bytes()
    old = urlsplit(old_url)
    occupier = DeviceCameraServer(old.port, lambda *_: None, lambda *_: {})
    try:
        with device_screen(tmp_path) as (plugin, screen, _):
            screen.get_ui()
            assert config_boot(screen.get_config_ui())["deviceStatus"] == "port_busy"
            say(screen, {"type": "device_link", "tag": 0})
            assert screen.posted[-1]["devicePage"] == ""
            with monkeypatch.context() as patch:
                patch.setattr(plugin, "write_if_changed", lambda *_: False)
                say(screen, {"type": "device_link", "tag": 0, "newPort": True})
                assert screen.posted[-1]["devicePage"] == ""
                assert (tmp_path / plugin._DEVICE_SETTINGS_FILE).read_bytes() == old_registry
                assert plugin._device_service(tmp_path).listener is None
            say(screen, {"type": "device_link", "tag": 0, "newPort": True})
            new_url = screen.posted[-1]["devicePage"]
            assert urlsplit(new_url).port != old.port and urlsplit(new_url).path == old.path
            assert request(new_url)[0] == 200
    finally:
        occupier.stop()
    with device_screen(tmp_path) as (_, screen, _):
        assert url_for(screen) == new_url
