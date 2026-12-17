"""Per-printer connection settings and the Advanced check through the page bridge."""

import json

import creality_connect_driver as driver
from test_creality_connect import host, load_module, printer, say, wait_for  # noqa: F401


def test_advanced_settings_are_saved_for_the_selected_printer(host, monkeypatch):
    module = load_module(host)
    screen = module.CrealityConnectScreen()
    opened = []
    monkeypatch.setattr(screen, "_open_session", lambda ask=False: opened.append(screen._settings["address"]))
    say(screen, {"type": "connect", "tag": 4, "address": "K1C.local:8080"})
    options = {"cameraMode": "mjpeg", "mjpegPort": 8001, "wsPort": 9999,
               "webrtcPort": 65536, "moonrakerPort": True, "other": "ignored"}
    say(screen, {"type": "connection_options", "tag": 3, "options": {"wsPort": 9998}})
    assert "connections" not in screen._settings
    say(screen, {"type": "connection_options", "tag": 4, "options": options})
    expected = {"k1c.local:8080": {"cameraMode": "mjpeg", "mjpegPort": 8001}}
    stored = module.load_settings(module.storage_dir())
    assert stored["connections"] == expected
    assert module.connection_options(stored, "other-printer")["cameraMode"] == "auto"
    assert module.connection_options(stored, "k1c.local:8080")["webrtcPort"] == 8000
    assert opened == ["k1c.local:8080"]
    page = (module.storage_dir() / module.DEVICE_PAGE_FILE).read_text(encoding="utf-8")
    assert json.dumps(expected, separators=(",", ":")) in page.replace(" ", "")
    say(screen, {"type": "connection_options", "tag": 4, "options": {"wsPort": 9998}})
    assert opened == ["k1c.local:8080", "k1c.local:8080"]
    say(screen, {"type": "connection_options", "tag": 4, "options": {}})
    assert "connections" not in module.load_settings(module.storage_dir())


def test_probe_checks_the_actual_services_and_reports_protocol_status(printer):
    options = {"wsPort": printer.ws_port, "webrtcPort": printer.http_port,
               "mjpegPort": printer.http_port, "moonrakerPort": printer.http_port}
    result = driver.probe_connection("127.0.0.1", printer.http_port, options)
    assert result == {"ws": "ok", "http": "ok", "webrtc": 404,
                      "mjpeg": "reachable", "moonraker": 404}


def test_tab_and_window_merge_settings_without_switching_one_another(host, monkeypatch):
    module = load_module(host)
    tab, window = module.CrealityConnectScreen(), module.CrealityConnectLauncher()
    for screen in (tab, window):
        monkeypatch.setattr(screen, "_open_session", lambda ask=False: None)
        screen.get_ui()
    say(tab, {"type": "connect", "tag": 1, "address": "k1c.local"})
    say(window, {"type": "connect", "tag": 2, "address": "k2.local"})
    say(tab, {"type": "connection_options", "tag": 1, "options": {"mjpegPort": 9090}})
    say(window, {"type": "theme", "value": "mainsail"})
    settings = module.load_settings(module.storage_dir())
    assert settings["address"] == "k2.local"
    assert settings["theme"] == "mainsail"
    assert settings["connections"] == {"k1c.local": {"mjpegPort": 9090}}
    assert tab._settings["address"] == "k1c.local"
    page = (module.storage_dir() / module.DEVICE_PAGE_FILE).read_text(encoding="utf-8")
    assert '"mjpegPort":9090' in page.replace(" ", "")


def test_probe_reply_uses_selected_address_and_current_page(host, monkeypatch):
    module = load_module(host)
    screen = module.CrealityConnectScreen()
    monkeypatch.setattr(screen, "_open_session", lambda ask=False: None)
    checks = []
    messages = []
    monkeypatch.setattr(screen, "_post", messages.append)

    def probe(address, http_port, options, connected_port):
        checks.append((address, http_port, options["webrtcPort"], connected_port))
        return {"webrtc": 200}

    monkeypatch.setattr(module, "probe_connection", probe)
    say(screen, {"type": "connect", "tag": 7, "address": "k1c.local:8080"})
    say(screen, {"type": "probe_connection", "tag": 7, "requestId": 2, "address": "ignored.local",
                 "options": {"webrtcPort": 8002}})
    assert wait_for(lambda: bool(messages))
    assert checks == [("k1c.local", 8080, 8002, None)]
    assert messages == [{"type": "probe_connection", "tag": 7, "requestId": 2, "result": {"webrtc": 200}}]


def test_own_camera_address_is_saved_only_with_its_mode_and_only_when_plain(host, monkeypatch):
    module = load_module(host)
    screen = module.CrealityConnectScreen()
    monkeypatch.setattr(screen, "_open_session", lambda ask=False: None)
    say(screen, {"type": "connect", "tag": 1, "address": "k2pro.local"})
    url = "http://192.168.1.10:1984/api/stream.mjpeg?src=k2"
    say(screen, {"type": "connection_options", "tag": 1, "options": {"cameraMode": "custom", "cameraUrl": url}})
    stored = module.load_settings(module.storage_dir())
    assert stored["connections"] == {"k2pro.local": {"cameraMode": "custom", "cameraUrl": url}}
    assert module.connection_options(stored, "k2pro.local")["cameraUrl"] == url
    page = (module.storage_dir() / module.DEVICE_PAGE_FILE).read_text(encoding="utf-8")
    assert json.dumps(url) in page

    for bad in ("", "ftp://cam/", "http://user:pw@cam.local/", "http://user@cam.local/", "http://cam.local/a b",
                "http://cam.local/#x", "http://cam.local:0/", "http://cam.local:99999/", "//cam.local/",
                "http://" + "a" * 2050, "http://cam.local/</script>\x00", 42, None):
        assert module.custom_camera_url(bad) is None, bad
        options = module.normalize_connection_options({"cameraMode": "custom", "cameraUrl": bad})
        assert options == {}, bad
    # The address alone is dropped: it is shown only in the custom mode.
    assert module.normalize_connection_options({"cameraMode": "mjpeg", "cameraUrl": url}) == {"cameraMode": "mjpeg"}
    say(screen, {"type": "connection_options", "tag": 1, "options": {"cameraMode": "custom", "cameraUrl": "javascript:x"}})
    assert "connections" not in module.load_settings(module.storage_dir())
