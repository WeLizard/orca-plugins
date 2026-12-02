"""Tests of Creality Connect against an emulated printer and a strict host fake.

Run with ``python -m pytest`` in this folder. Nothing here reaches a real printer.
"""

import ast
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import build_package  # noqa: E402
import creality_connect_driver as driver  # noqa: E402
import validate_locales  # noqa: E402
from creality_emulator import EmulatedPrinter  # noqa: E402
from fake_orca_host import FakeHost  # noqa: E402

CREALITY = {"host_type": "crealityprint", "print_host": "http://192.0.2.10/", "printhost_apikey": "secret"}
PRESETS = (
    ("K1C at home", CREALITY),
    ("K1C at home (copy)", dict(CREALITY, print_host="192.0.2.10")),
    ("Voron", {"host_type": "octoprint", "print_host": "192.0.2.20"}),
    ("K2 Plus", {"host_type": "crealityprint", "print_host": "k2.local:8080"}),
    ("No address", {"host_type": "crealityprint", "print_host": ""}),
)


def load_module(host, path=ROOT / "creality_connect_plugin.py"):
    host.install()
    spec = importlib.util.spec_from_file_location("creality_connect_plugin_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wait_for(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


def links(messages):
    return [m["state"] for m in messages if m["type"] == "link"]


def say(screen, message):
    """Send ``message`` the way the page does: with the code the page was given."""
    if not screen._page_code:
        screen.get_ui()
    screen.on_message(dict(message, code=screen._page_code))


@pytest.fixture
def host(tmp_path):
    return FakeHost(language="ru", presets=PRESETS, storage=tmp_path)


@pytest.fixture
def printer():
    with EmulatedPrinter("k1c_cfs", tick=0.05, heartbeat=0.2, drop_silent=True) as emulated:
        yield emulated


# ---- addresses and requests ------------------------------------------------

@pytest.mark.parametrize("written, expected", [
    ("192.168.1.20", ("192.168.1.20", 80)),
    ("http://192.168.1.20/", ("192.168.1.20", 80)),
    ("K1C.local:8080", ("k1c.local", 8080)),
    ("[fe80::1]", ("fe80::1", 80)),
])
def test_an_address_as_orca_or_a_person_writes_it(written, expected):
    assert driver.printer_address(written) == expected


@pytest.mark.parametrize("written", [
    "", "a b", "http://x/upload", "x?y=1", "user@printer", "printer:0", "printer:70000",
    "ftp://printer", "-printer", "printer\r\nHost: evil", "x" * 400,
])
def test_what_is_not_a_plain_host_is_refused(written):
    assert driver.printer_address(written) is None


PAGE_REQUESTS = [
    {"method": "get", "params": {"boxsInfo": 1}},
    {"method": "get", "params": {"reqGcodeFile": 1}},
    {"method": "set", "params": {"pause": 1}},
    {"method": "set", "params": {"pause": 0}},
    {"method": "set", "params": {"stop": 1}},
    {"method": "set", "params": {"lightSw": 0}},
    {"method": "set", "params": {"nozzleTempControl": 215}},
    {"method": "set", "params": {"bedTempControl": {"num": 0, "val": 60}}},
    {"method": "set", "params": {"opGcodeFile": "printprt:/usr/data/printer_data/gcodes/benchy.gcode"}},
    {"method": "set", "params": {"colorMatch": {
        "path": "/usr/data/printer_data/gcodes/two_colours.gcode",
        "list": [{"id": "T1A", "type": "PLA", "color": "#ba552a", "boxId": 1, "materialId": 1},
                 {"id": "T1B", "type": "PETG", "color": "#7a92ac", "boxId": 1, "materialId": 0}]}}},
    {"method": "set", "params": {"multiColorPrint": {
        "gcode": "/usr/data/printer_data/gcodes/two_colours.gcode", "enableSelfTest": 1}}},
    # What Creality Print's own device page sends: moves, homing, fans, speed, feeding, deleting.
    {"method": "get", "params": {"reqHistory": 1}},
    {"method": "get", "params": {"reqElapseVideoList": 1}},
    {"method": "set", "params": {"setPosition": "X-10 F3000"}},
    {"method": "set", "params": {"setPosition": "Z0.1 F600"}},
    {"method": "set", "params": {"autohome": "X Y"}},
    {"method": "set", "params": {"autohome": "Z"}},
    {"method": "set", "params": {"fan": 1}},
    {"method": "set", "params": {"fanCase": 0}},
    {"method": "set", "params": {"fanAuxiliary": 1}},
    {"method": "set", "params": {"gcodeCmd": "M106 P2 S204"}},
    {"method": "set", "params": {"setFeedratePct": 125}},
    {"method": "set", "params": {"feedInOrOut": {"boxId": 1, "materialId": 2, "isFeed": 0}}},
    {"method": "set", "params": {"opGcodeFile": "deleteprt:/usr/data/printer_data/gcodes/benchy.gcode"}},
    # A line of the G-code console.
    {"method": "set", "params": {"gcodeCmd": "G28 X Y"}},
]


@pytest.mark.parametrize("request_", [
    {"method": "set", "params": {"setPosition": "X-10 F3000"}},
    {"method": "set", "params": {"autohome": "X Y"}},
    {"method": "set", "params": {"feedInOrOut": {"boxId": 1, "materialId": 2, "isFeed": 1}}},
])
def test_the_head_and_the_filament_stay_put_while_a_print_runs(request_):
    assert driver.checked_request(request_, {"state": 0}) == request_
    for busy in (1, 5, 9):
        with pytest.raises(driver.RequestRejected) as rejected:
            driver.checked_request(request_, {"state": busy})
        assert rejected.value.code == "busy"


CONSOLE_CASES = json.loads((ROOT / "fixtures" / "console_commands.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CONSOLE_CASES, ids=[case["line"][:40] or "(empty)" for case in CONSOLE_CASES])
def test_the_console_lets_through_only_its_list(case):
    # The page checks a console line first; the plugin checks it again by the same
    # rules, because a page in the plugin tab is not trusted with the printer.
    status = dict(case.get("limits", {}), state=case.get("state", 0))
    request = {"method": "set", "params": {"gcodeCmd": case["line"]}}
    if "expect" in case:
        assert driver.checked_request(request, status) == {"method": "set", "params": {"gcodeCmd": case["expect"]}}
    else:
        with pytest.raises(driver.RequestRejected) as rejected:
            driver.checked_request(request, status)
        assert rejected.value.code == case["refused"]


def test_the_file_of_the_running_print_is_not_deleted():
    path = "/usr/data/printer_data/gcodes/benchy.gcode"
    delete = {"method": "set", "params": {"opGcodeFile": "deleteprt:" + path}}
    assert driver.checked_request(delete, {"state": 1, "printFileName": "/usr/data/printer_data/gcodes/other.gcode"}) == delete
    with pytest.raises(driver.RequestRejected):
        driver.checked_request(delete, {"state": 1, "printFileName": path})


@pytest.mark.parametrize("request_", PAGE_REQUESTS)
def test_every_request_the_screen_builds_passes_unchanged(request_):
    # The same shapes are asserted on the page's side in test_protocol.js.
    assert driver.checked_request(request_) == request_


@pytest.mark.parametrize("request_", [
    {"method": "set", "params": {"gcodeCmd": "G92 X0"}},
    {"method": "set", "params": {"restartFirmware": 1}},
    {"method": "set", "params": {"pause": 1, "stop": 1}},
    {"method": "set", "params": {"stop": 0}},
    {"method": "set", "params": {"lightSw": True}},
    {"method": "set", "params": {"nozzleTempControl": 351}},
    {"method": "set", "params": {"nozzleTempControl": 200.5}},
    {"method": "set", "params": {"bedTempControl": {"num": 1, "val": 60}}},
    {"method": "set", "params": {"opGcodeFile": "printprt:/usr/data/printer_data/gcodes/../../etc/x.gcode"}},
    {"method": "set", "params": {"opGcodeFile": "printprt:/etc/passwd"}},
    {"method": "set", "params": {"opGcodeFile": "deleteprt:/usr/data/a.gcode"}},
    {"method": "set", "params": {"gcodeCmd": "M106 P0 S300"}},
    {"method": "set", "params": {"gcodeCmd": "M104 S400"}},
    {"method": "set", "params": {"gcodeCmd": "SAVE_CONFIG"}},
    {"method": "set", "params": {"gcodeCmd": "G28 ; then home"}},
    {"method": "set", "params": {"gcodeCmd": 28}},
    {"method": "set", "params": {"setPosition": "X500 F3000"}},
    {"method": "set", "params": {"setPosition": "Z10 F3000"}},
    {"method": "set", "params": {"autohome": "X Y Z"}},
    {"method": "set", "params": {"setFeedratePct": 1000}},
    {"method": "set", "params": {"feedInOrOut": {"boxId": 9, "materialId": 0, "isFeed": 1}}},
    {"method": "get", "params": {"reqPrinterCfg": 1}},
    {"method": "get", "params": {}},
    {"method": "run", "params": {"pause": 1}},
    {"method": "set", "params": {"pause": 1}, "extra": 1},
    "pause",
])
def test_a_request_the_plugin_does_not_offer_is_refused(request_):
    with pytest.raises(driver.RequestRejected):
        driver.checked_request(request_)


def cfs_match(path="/usr/data/printer_data/gcodes/a.gcode", **changed):
    entry = {"id": "T1A", "type": "PLA", "color": "#ff0000", "boxId": 1, "materialId": 0}
    entry.update(changed)
    return {"method": "set", "params": {"colorMatch": {"path": path, "list": [entry]}}}


@pytest.mark.parametrize("request_, code", [
    (cfs_match(boxId=0), "bad_mapping"),  # the spool holder is a plain start, not a mapping
    (cfs_match(boxId=5), "bad_mapping"),
    (cfs_match(boxId="1"), "bad_mapping"),
    (cfs_match(materialId=4), "bad_mapping"),
    (cfs_match(id="T1E"), "bad_mapping"),  # each bank holds exactly four source tools
    (cfs_match(id="T5A"), "bad_mapping"),
    (cfs_match(color="red"), "bad_mapping"),
    (cfs_match(color="#0ff0000"), "bad_mapping"),
    (cfs_match(type='PLA"}'), "bad_mapping"),
    (cfs_match(type=7), "bad_mapping"),
    (cfs_match(extra=1), "bad_mapping"),
    (cfs_match(path="/etc/passwd"), "bad_file"),
    (cfs_match(path="/usr/data/printer_data/gcodes/../../etc/x.gcode"), "bad_file"),
    ({"method": "set", "params": {"colorMatch": {"path": "/usr/data/printer_data/gcodes/a.gcode", "list": []}}},
     "bad_mapping"),
    ({"method": "set", "params": {"colorMatch": {
        "path": "/usr/data/printer_data/gcodes/a.gcode",
        "list": [{"id": "T1" + chr(ord("A") + i), "type": "PLA", "color": "#ff0000", "boxId": 1, "materialId": 0}
                 for i in range(17)]}}}, "bad_mapping"),
    ({"method": "set", "params": {"colorMatch": {"path": "/usr/data/printer_data/gcodes/a.gcode"}}}, "bad_value"),
    ({"method": "set", "params": {"multiColorPrint": {"gcode": "/etc/passwd", "enableSelfTest": 0}}}, "bad_file"),
    ({"method": "set", "params": {"multiColorPrint": {"gcode": "/usr/data/printer_data/gcodes/a.gcode"}}},
     "bad_value"),
    ({"method": "set", "params": {"multiColorPrint": {"gcode": "/usr/data/printer_data/gcodes/a.gcode",
                                                      "enableSelfTest": 2}}}, "bad_value"),
    ({"method": "set", "params": {"multiColorPrint": {"gcode": "/usr/data/printer_data/gcodes/a.gcode",
                                                      "enableSelfTest": 0, "extra": 1}}}, "bad_value"),
])
def test_a_print_through_the_cfs_names_real_slots_and_a_file_of_the_printer(request_, code):
    with pytest.raises(driver.RequestRejected) as rejected:
        driver.checked_request(request_, {"state": 0})
    assert rejected.value.code == code


@pytest.mark.parametrize("ids", [("T1A", "T1A"), ("T3A", "T2A")])
def test_cfs_tool_ids_reject_duplicates_and_reversed_banks(ids):
    request = cfs_match(id=ids[0])
    entries = request["params"]["colorMatch"]["list"]
    entries.append(dict(entries[0], id=ids[1]))
    with pytest.raises(driver.RequestRejected, match="bad_mapping"):
        driver.checked_request(request, {"state": 0})


def test_a_print_through_the_cfs_is_refused_while_the_printer_prints_or_is_paused():
    start = {"method": "set", "params": {"multiColorPrint": {
        "gcode": "/usr/data/printer_data/gcodes/a.gcode", "enableSelfTest": 0}}}
    for request_ in (cfs_match(), start):
        assert driver.checked_request(request_, {"state": 0}) == request_
        for busy in (1, 5):
            with pytest.raises(driver.RequestRejected) as rejected:
                driver.checked_request(request_, {"state": busy})
            assert rejected.value.code == "busy"


def test_a_start_is_refused_while_the_printer_prints_or_is_paused():
    start = {"method": "set", "params": {"opGcodeFile": "printprt:/usr/data/printer_data/gcodes/a.gcode",
                                         "enableSelfTest": 0}}
    assert driver.checked_request(start, {"state": 0}) == start
    assert driver.checked_request(start, {"state": 2}) == start
    for busy in (1, 5):
        with pytest.raises(driver.RequestRejected) as rejected:
            driver.checked_request(start, {"state": busy})
        assert rejected.value.code == "busy"


def test_heating_is_capped_by_what_the_printer_reports():
    status = {"maxNozzleTemp": 300, "maxBedTemp": 100}
    assert driver.checked_request({"method": "set", "params": {"nozzleTempControl": 300}}, status)
    with pytest.raises(driver.RequestRejected):
        driver.checked_request({"method": "set", "params": {"nozzleTempControl": 301}}, status)
    with pytest.raises(driver.RequestRejected):
        driver.checked_request({"method": "set", "params": {"bedTempControl": {"num": 0, "val": 101}}}, status)


def test_frames_split_across_packets_are_put_together_and_a_huge_one_is_refused():
    frame = bytes([0x81, 126, 0x01, 0x00]) + b"a" * 256
    first, rest = driver.ws_decode_frames(frame[:100])
    assert first == [] and rest == frame[:100]
    frames, rest = driver.ws_decode_frames(frame + frame[:3])
    assert frames == [(True, 1, b"a" * 256)] and rest == frame[:3]
    with pytest.raises(driver.ChannelError):
        driver.ws_decode_frames(bytes([0x81, 127]) + (1 << 40).to_bytes(8, "big"))


# ---- the channel on a worker thread ------------------------------------------

def session_for(module, printer, **options):
    messages = []
    options.setdefault("retry_seconds", (0.1,))
    session = module.PrinterSession("127.0.0.1", lambda _session, message: messages.append(message),
                                    port=printer.ws_port, **options)
    session.start()
    return session, messages


def test_a_session_reads_the_status_and_survives_the_heartbeat(host, printer):
    module = load_module(host)
    session, messages = session_for(module, printer)
    try:
        assert wait_for(lambda: session.snapshot().get("model") == "K1C 2025_CFS-C")
        printer.push({"boxTemp": 31})
        assert wait_for(lambda: session.snapshot().get("boxTemp") == 31)
        # The emulator drops a client that leaves a heartbeat unanswered, as a printer does.
        assert wait_for(lambda: printer.heartbeat_replies >= 3)
        assert session.state == "online"
        assert links(messages) == ["connecting", "online"]
    finally:
        session.stop()
    assert wait_for(lambda: not printer._clients), "stopping must close the connection"


def test_a_file_list_reaches_the_page_and_stays_out_of_the_status(host, printer):
    module = load_module(host)
    session, messages = session_for(module, printer)
    try:
        assert wait_for(lambda: session.state == "online")
        session.request({"method": "get", "params": {"reqGcodeFile": 1}})
        assert wait_for(lambda: any("retGcodeFileInfo" in m.get("data", {}) for m in messages))
        assert "retGcodeFileInfo" not in session.snapshot()
    finally:
        session.stop()


def test_a_command_reaches_the_printer_checked_and_a_refused_one_never_does(host, printer):
    module = load_module(host)
    printer.begin_print()
    session, _messages = session_for(module, printer)
    try:
        assert wait_for(lambda: session.state == "online")
        assert wait_for(lambda: session.snapshot().get("state") == 1)
        pause = {"method": "set", "params": {"pause": 1}}
        job = driver.print_control_job(pause["params"], session.snapshot())
        session.request(pause, expected_job=list(job))
        assert wait_for(lambda: printer.status["state"] == 5)
        with pytest.raises(module.RequestRejected):
            session.request({"method": "set", "params": {"gcodeCmd": "G28"}})
        time.sleep(0.3)
        assert printer.sent_requests("set") == [{"method": "set", "params": {"pause": 1}}]
    finally:
        session.stop()


def test_a_print_through_the_cfs_reaches_the_printer_as_the_mapping_then_the_start(host, printer):
    module = load_module(host)
    path = "/usr/data/printer_data/gcodes/benchy.gcode"
    mapping = [{"id": "T1A", "type": "PLA", "color": "#ba552a", "boxId": 1, "materialId": 1},
               {"id": "T1B", "type": "PETG", "color": "#7a92ac", "boxId": 1, "materialId": 0}]
    session, messages = session_for(module, printer)
    try:
        assert wait_for(lambda: session.state == "online")
        session.request({"method": "get", "params": {"reqGcodeFile": 1}})
        assert wait_for(lambda: any("files" in m.get("resourceRevisions", {}) for m in messages))
        revision = next(m["resourceRevisions"]["files"] for m in messages if "files" in m.get("resourceRevisions", {}))
        session.request({"method": "set", "params": {"colorMatch": {"path": path, "list": mapping}}},
                        expected_resource_revision=revision)
        session.request({"method": "set", "params": {"multiColorPrint": {"gcode": path, "enableSelfTest": 0}}},
                        expected_resource_revision=revision)
        assert wait_for(lambda: printer.status["state"] == 1)
        assert printer.status["printFileName"] == path
        assert printer.color_matches == {path: mapping}
        assert [list(request["params"]) for request in printer.sent_requests("set")] == [
            ["colorMatch"], ["multiColorPrint"]]
        # The printer now prints: a second mapping never leaves the plugin.
        assert wait_for(lambda: session.snapshot().get("state") == 1)
        with pytest.raises(module.RequestRejected):
            session.request({"method": "set", "params": {"colorMatch": {"path": path, "list": mapping}}})
    finally:
        session.stop()


def test_filament_editor_validates_live_state_slot_and_temperature_range():
    raw = {"id": 0, "state": 1, "editStatus": 1, "minTemp": 190, "maxTemp": 240}
    box = {"id": 0, "type": 1, "state": 0, "materials": [raw]}
    status = {"state": 0, "maxNozzleTemp": 280, "boxsInfo": {"materialBoxs": [box]}}

    def request(**changes):
        return {"method": "set", "params": {"modifyMaterial": {"boxId": 0, "id": 0, **changes}}}

    edit = request(color="#0fc0077", pressure=0, name="New PLA", minTemp=195)
    assert driver.checked_request(edit, status) == edit
    for bad_edit in (request(rfid="01001"), request(pressure=True), request(color="#12345"), request(id=1, type="PLA"),
                     request(minTemp=245), request(maxTemp=281), request(maxTemp=float("inf")), request()):
        with pytest.raises(driver.RequestRejected):
            driver.checked_request(bad_edit, status)
    with pytest.raises(driver.RequestRejected, match="slot_edit_busy"):
        driver.checked_request(edit, {**status, "state": 5})
    raw["editStatus"] = 0
    with pytest.raises(driver.RequestRejected, match="slot_edit_locked"):
        driver.checked_request(edit, status)
    raw.pop("editStatus")
    with pytest.raises(driver.RequestRejected, match="slot_edit_unavailable"):
        driver.checked_request(edit, status)


def test_filament_editor_confirms_the_values_reported_back_by_the_printer(host, printer):
    module = load_module(host)
    slots = {"method": "get", "params": {"boxsInfo": 1}}
    update = {"method": "set", "params": {"modifyMaterial": {"boxId": 1, "id": 0, "color": "#3287fa", "pressure": 0.08}}}
    session, _messages = session_for(module, printer)
    try:
        assert wait_for(lambda: session.state == "online")
        session.request(slots)
        assert wait_for(lambda: session.snapshot().get("boxsInfo"))
        session.request(update)
        session.request(slots)
        wire = {"method": "set", "params": {"modifyMaterial": {
            "boxId": 1, "id": 0, "rfid": "00001", "type": "PETG", "vendor": "Generic",
            "name": "Generic PETG", "color": "#03287fa", "minTemp": 190 + 1e-8, "maxTemp": 240 + 1e-8,
            "pressure": 0.08,
        }}}
        assert wait_for(lambda: printer.sent_requests("set") == [wire])
        def reported_slot():
            return session.snapshot()["boxsInfo"]["materialBoxs"][1]["materials"][0]
        assert wait_for(lambda: reported_slot()["color"] == "#3287fa")
        assert reported_slot()["pressure"] == 0.08
        assert reported_slot()["name"] == "Generic PETG"
        assert reported_slot()["rfid"] == "00001"
    finally:
        session.stop()


def test_a_request_without_a_connection_is_refused_instead_of_waiting(host):
    module = load_module(host)
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    messages = []
    session = module.PrinterSession("127.0.0.1", lambda _session, message: messages.append(message),
                                    port=port, retry_seconds=(0.1,))
    session.start()
    try:
        assert wait_for(lambda: "offline" in links(messages))
        assert [m["reason"] for m in messages if m["state"] == "offline"][0] == "connect_failed"
        with pytest.raises(module.RequestRejected) as rejected:
            session.request({"method": "set", "params": {"stop": 1}})
        assert rejected.value.code == "not_connected"
    finally:
        started = time.monotonic()
        session.stop()
        assert time.monotonic() - started < 2.0, "stop must not wait out a retry"


def test_the_session_reconnects_after_the_printer_closes_the_channel(host, printer):
    # K1-family firmware closes the channel right after it accepts a start.
    module = load_module(host)
    session, messages = session_for(module, printer, retry_seconds=(0.1, 0.6))
    try:
        assert wait_for(lambda: session.state == "online")
        printer.drop_clients()
        assert wait_for(lambda: links(messages)[-2:] == ["connecting", "online"] and "offline" in links(messages))
        assert wait_for(lambda: session.snapshot().get("hostname") == "K1C-0000")
        # A printer that accepts and at once closes again is asked less and less often.
        printer.drop_clients()
        assert wait_for(lambda: links(messages).count("offline") == 2)
        dropped = time.monotonic()
        assert wait_for(lambda: links(messages).count("online") == 3)
        assert time.monotonic() - dropped >= 0.5, "the second short connection must wait longer"
    finally:
        session.stop()


def test_a_screen_nobody_looks_at_holds_no_connection(host, printer):
    module = load_module(host)
    session, messages = session_for(module, printer, idle_seconds=0.4)
    assert wait_for(lambda: session.state == "online")
    assert wait_for(lambda: not session.running(), timeout=3.0)
    assert wait_for(lambda: not printer._clients)
    assert links(messages)[-1] == "idle"


def test_waiting_for_orcas_permission_is_shown_and_ends_when_it_is_given(host, printer, monkeypatch):
    module = load_module(host)
    real_connect = socket.create_connection
    allowed = []

    def audited(address, *args, **kwargs):
        if not allowed:
            raise PermissionError("plugin network access denied")
        return real_connect(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", audited)
    session, messages = session_for(module, printer, permission_wait=0.1)
    try:
        assert wait_for(lambda: "permission" in links(messages))
        allowed.append(True)
        assert wait_for(lambda: session.state == "online")
    finally:
        session.stop()


class OrcaPrompts:
    """OrcaSlicer's network permission prompt, as its audit hook behaves.

    On the UI thread the prompt opens and the call waits for the answer; on another
    thread the call is refused at once and the prompt is queued, unless the same one is
    already waiting. A Yes is remembered for the host.
    """

    def __init__(self, monkeypatch, answers):
        self.answers = list(answers)
        self.granted = set()
        self.shown = []
        self.waiting = set()
        real = socket.getaddrinfo

        def getaddrinfo(host, *args, **kwargs):
            if host not in self.granted:
                if threading.current_thread() is not threading.main_thread():
                    if host not in self.waiting:
                        self.waiting.add(host)
                        self.shown.append(host)
                    raise PermissionError("Plugin attempted audited operation without permission")
                self.shown.append(host)
                if not self.answers.pop(0):
                    raise PermissionError("Plugin attempted audited operation without permission")
                self.granted.add(host)
            return real(host, *args, **kwargs)

        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def test_the_printer_is_asked_about_once_and_a_no_is_not_asked_again(host, printer, monkeypatch):
    module = load_module(host)
    monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
    prompts = OrcaPrompts(monkeypatch, [False, True])
    screen = host.load_plugin()
    say(screen, {"type": "ready"})
    say(screen, {"type": "connect", "address": "127.0.0.1", "tag": 1})
    try:
        assert prompts.shown == ["127.0.0.1"]
        assert links(screen.posted)[-1] == "denied" and screen._session is None
        # The page keeps sending signs of life and reloads; neither asks again.
        say(screen, {"type": "alive"})
        say(screen, {"type": "ready"})
        time.sleep(0.3)
        assert prompts.shown == ["127.0.0.1"] and not printer._clients
        # Retry asks again; after a Yes the screen connects without another prompt.
        say(screen, {"type": "connect", "address": "127.0.0.1", "tag": 2})
        assert wait_for(lambda: screen._session is not None and screen._session.state == "online")
        assert prompts.shown == ["127.0.0.1", "127.0.0.1"]
    finally:
        screen.on_unload()


def test_a_name_needs_one_yes_for_the_whole_connection(host, printer, monkeypatch):
    # The connection reaches the printer by the name the person gave, not by its address.
    module = load_module(host)
    prompts = OrcaPrompts(monkeypatch, [True])
    assert module.may_reach("localhost") is True
    channel = module.PrinterChannel("localhost", printer.ws_port)
    try:
        channel.open()
    finally:
        channel.close()
    assert prompts.shown == ["localhost"]


def test_the_model_folder_is_orcas_own_and_comes_from_the_environment(host, monkeypatch, tmp_path):
    module = load_module(host)
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path))
    folder = module.orca_model_folder()
    assert folder.startswith(str(tmp_path)) and folder.endswith("orcaslicer_model")
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, "relative")
    if os.name == "nt":
        assert module.orca_model_folder() is None


# ---- the plugin in the host ----------------------------------------------------

def test_loading_uses_only_the_host_api_that_exists_and_declares_what_it_does(host):
    module = load_module(host)
    screen = host.load_plugin()
    assert host.capabilities == [module.CrealityConnectScreen, module.CrealityConnectLauncher,
                                 module.CrealityFilamentAgent, module.CrealityCfsSetup]
    assert host.permission_requests == [dict.fromkeys(
        ("fs_readwrite", "network_http", "network_socket", "process", "network",
         "fs_create", "fs_delete"), []) | {"threading": True, "fs_read": [module.orca_model_folder() + "/*"]}]
    assert host.preset_keys_read == set(), "nothing is read from the profiles while the plugin loads"
    assert screen.get_name() == "Creality Connect"
    assert Path(screen.get_icon()).read_text(encoding="utf-8").startswith("<svg")
    say(screen, {"type": "ready"})
    assert host.unknown == []


def test_a_message_without_the_pages_code_is_ignored(host, printer, monkeypatch):
    # The printer's camera page runs in a frame of the screen and may reach the same bridge.
    module = load_module(host)
    monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
    screen = host.load_plugin()
    screen.on_message({"type": "ready"})
    screen.on_message({"type": "connect", "address": "127.0.0.1"})
    screen.get_ui()
    screen.on_message({"type": "connect", "address": "127.0.0.1"})
    screen.on_message({"type": "connect", "address": "127.0.0.1", "code": "guess"})
    time.sleep(0.3)
    assert screen.posted == [] and screen._session is None and not printer._clients


def test_the_screen_lists_creality_printers_and_reads_nothing_else_from_the_profiles(host):
    load_module(host)
    screen = host.load_plugin()
    say(screen, {"type": "ready"})
    boot = screen.posted[0]
    assert boot["type"] == "boot"
    assert boot["printers"] == [
        {"name": "K1C at home", "address": "192.0.2.10"},
        {"name": "K2 Plus", "address": "k2.local:8080"},
    ]
    assert host.preset_keys_read == {"host_type", "print_host"}
    assert boot["address"] == "" and len(screen.posted) == 1, "nothing is connected before a printer is chosen"


def test_the_saved_page_for_the_device_tab_is_a_whole_screen_in_the_hosts_language(host, tmp_path):
    load_module(host)
    screen = host.load_plugin()
    screen.get_ui()
    say(screen, {"type": "ready"})
    saved = tmp_path / "creality-connect-device.html"
    assert screen.posted[0]["devicePage"] == ""
    boot = json.loads(re.search(r'id="cc-boot">(.*?)</script>', saved.read_text(encoding="utf-8"), re.S).group(1))
    assert boot["mode"] == "direct"
    assert boot["strings"]["state_printing"] == "Печатает"
    say(screen, {"type": "theme", "value": "mainsail"})
    assert '"theme": "mainsail"' in saved.read_text(encoding="utf-8")
    say(screen, {"type": "theme", "value": "<script>"})
    assert json.loads((tmp_path / "creality-connect-settings.json").read_text(encoding="utf-8"))["theme"] == "mainsail"


def test_choosing_a_printer_connects_passes_commands_and_is_remembered(host, tmp_path, printer, monkeypatch):
    module = load_module(host)
    monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
    printer.begin_print()
    screen = host.load_plugin()
    say(screen, {"type": "ready"})
    say(screen, {"type": "connect", "address": "http://127.0.0.1/", "name": "K1C at home"})
    try:
        assert wait_for(lambda: "online" in links(screen.posted[1:]))
        assert wait_for(lambda: any(m["type"] == "frame" and "model" in m["data"] for m in screen.posted))
        say(screen, {"type": "request", "payload": {"method": "set", "params": {"lightSw": 0}}, "tag": 0})
        assert wait_for(lambda: printer.status["lightSw"] == 0)
        say(screen, {"type": "request", "payload": {"method": "set", "params": {"gcodeCmd": "G92 X0"}}, "tag": 0})
        assert screen.posted[-1] == {"type": "rejected", "code": "not_allowed", "tag": 0}
        # A console line the console accepts still waits for the print to end.
        say(screen, {"type": "request", "payload": {"method": "set", "params": {"gcodeCmd": "M84"}}, "tag": 0})
        assert screen.posted[-1] == {"type": "rejected", "code": "busy", "tag": 0}
        start = {"opGcodeFile": "printprt:/usr/data/printer_data/gcodes/calibration_cube.gcode"}
        say(screen, {"type": "request", "payload": {"method": "set", "params": start}, "tag": 0})
        assert screen.posted[-1] == {"type": "rejected", "code": "busy", "tag": 0, "request": "resourceControl"}
        settings = json.loads((tmp_path / "creality-connect-settings.json").read_text(encoding="utf-8"))
        assert settings["address"] == "127.0.0.1" and settings["name"] == "K1C at home"

        # The tab was rebuilt: the page starts empty and gets what the plugin already knows.
        before = len(screen.posted)
        say(screen, {"type": "ready"})
        replay = [m for m in screen.posted[before:] if m["type"] != "frame"]
        assert [m["type"] for m in replay] == ["boot", "link", "snapshot"]
        assert replay[2]["status"]["printFileName"].endswith("benchy.gcode")

        say(screen, {"type": "disconnect"})
        assert wait_for(lambda: not printer._clients)
        assert json.loads((tmp_path / "creality-connect-settings.json").read_text(encoding="utf-8"))["address"] == ""
    finally:
        screen.on_unload()


def test_a_bad_address_from_the_page_is_answered_and_nothing_is_opened(host):
    load_module(host)
    screen = host.load_plugin()
    say(screen, {"type": "connect", "address": "http://printer/../x"})
    assert screen.posted == [{"type": "bad_address"}]
    for junk in (None, "ready", 5):
        screen.on_message(junk)
    for junk in ({"type": "request"}, {"type": "nope"}, {"no": "type"}):
        say(screen, junk)
    assert screen.posted[-1] == {"type": "rejected", "code": "not_connected", "tag": 0}


def test_on_an_orcaslicer_without_plugin_tabs_the_screen_opens_as_a_window(tmp_path):
    host = FakeHost(language="en", presets=PRESETS, storage=tmp_path, pages=False, permissions=False)
    load_module(host)
    screen = host.load_plugin()
    result = screen.execute()
    assert result.status == "success" and result.message == "Creality Connect is open."
    window = host.windows[0]
    assert window.options["title"] == "Creality Connect" and "cc-boot" in window.options["html"]
    window.options["on_message"]({"type": "ready", "code": screen._page_code})
    assert window.posted[0]["type"] == "boot"
    screen.execute()
    assert len(host.windows) == 1, "a second run must not open a second window"
    assert host.unknown == []


# ---- the page ------------------------------------------------------------------

def test_the_page_carries_its_texts_safely_and_names_every_text_it_shows(host, monkeypatch):
    module = load_module(host)
    monkeypatch.setitem(module.UI_TEXTS["en"], "plugin_title", "</script><script>alert(1)</script>")
    page = module.render_page("bridge", "en", "fluidd")
    blocks = re.findall(r'<script type="application/json" id="cc-boot">(.*?)</script>', page, re.S)
    assert len(blocks) == 1
    boot = json.loads(blocks[0])
    assert boot["strings"]["plugin_title"].startswith("</script>") and boot["theme"] == "fluidd"
    assert page.count("<script") == 3
    for name in module.SCRIPT_PARTS + module.STYLE_PARTS:
        assert (ROOT / "creality_connect_ui" / name).is_file()

    script = "\n".join((ROOT / "creality_connect_ui" / name).read_text(encoding="utf-8")
                        for name in module.SCRIPT_PARTS)
    english = set(json.loads((ROOT / "creality_connect_locales" / "en.json").read_text(encoding="utf-8")))
    # A text the page asks for by name must have an entry.
    asked = set(re.findall(r"\bt\('([a-z_]+)'", script))
    built = {key for key in asked if key.endswith("_")}
    heaters = ("nozzle", "bed", "chamber")
    families = {
        "state_": {"idle", "printing", "paused", "preparing", "finished", "failed", "cancelled", "unknown"},
        "theme_": set(module.THEMES),
        "temp_": set(heaters),
        "cr_temp_": set(heaters),
        "fan_": {"model", "case", "auxiliary"},
        "page_": {"dashboard", "files", "history", "timelapse", "console"},
        "console_": {"one_command", "not_allowed", "bad_value", "too_hot", "busy"},
        "cr_tab_": {"filament", "xyz", "files", "history", "timelapse"},
        "speed_": {"silent", "stable", "standard", "ultra", "turbo", "maximum"},
        "slot_catalog_": {"loading", "unavailable", "printer", "orca"},
        "fault_message_": {key.removeprefix("fault_message_") for key in english if key.startswith("fault_message_")},
    }
    assert built == set(families), "a new family of built keys needs its members listed here"
    members = {prefix + name for prefix, names in families.items() for name in names}
    members |= {"reason_" + r for r in ("connect_failed", "timeout", "handshake_failed", "closed")}
    members |= {"native_job_" + reason for reason in (
        "permission", "bad_name", "bad_source", "bad_plate", "bad_archive", "source_too_large",
        "source_changed", "upload_failed", "upload_rejected", "upload_timeout", "peer_changed",
        "wrong_device", "not_connected", "printer_busy", "printer_state_unknown", "storage_unavailable",
        "storage_readonly", "storage_full", "name_collision", "upload_unconfirmed", "cfs_mapping",
        "cfs_changed", "start_uncertain", "job_in_progress",
    )}
    assert (asked - built) | members <= english, "the page shows texts that have no translation entry"
    # Every entry must be used by a page, a generated key family or the Python host code.
    named = set(re.findall(r"'([a-z_]+)'", script))
    config_page = (ROOT / "creality_connect_ui" / "config.html").read_text(encoding="utf-8")
    config_keys = set(re.findall(r'data-string="([a-z_]+)"|strings\.([a-z_]+)', config_page))
    config_named = {attribute or property_name for attribute, property_name in config_keys}
    assert config_named <= english, "the Config page shows texts that have no translation entry"
    named.update(config_named)
    source = ast.parse((ROOT / "creality_connect_plugin.py").read_text(encoding="utf-8"))
    python_named = {
        node.slice.value for node in ast.walk(source)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == "strings"
        and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)
    }
    python_named.update(
        node.args[0].value for node in ast.walk(source)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
        and isinstance(node.func.value, ast.Call) and isinstance(node.func.value.func, ast.Name)
        and node.func.value.func.id == "ui_strings" and node.args
        and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
    )
    assert python_named <= english, "Python shows texts that have no translation entry"
    assert not english - named - members - python_named, "translation entries nothing shows"


def test_locale_catalogs_are_complete():
    assert validate_locales.validate_catalogs() == []


def test_the_pages_reading_of_the_printer():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed; test_protocol.js was not run")
    result = subprocess.run([node, "--test", "test_protocol.js"], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-2000:]


# ---- the package ---------------------------------------------------------------

def test_the_wheel_is_one_module_with_its_files_and_works_without_the_source_folder(tmp_path):
    wheel = build_package.build(tmp_path / "release")
    assert wheel.parent.name == "wheels" and wheel.name == "creality_connect-0.0.1-py3-none-any.whl"
    sums = (tmp_path / "release" / "SHA256SUMS").read_text(encoding="utf-8").split()
    assert sums == [hashlib.sha256(wheel.read_bytes()).hexdigest(), "wheels/" + wheel.name]
    again = build_package.build(tmp_path / "again")
    assert again.read_bytes() == wheel.read_bytes(), "two builds of the same sources must be identical"

    unpacked = tmp_path / "installed"
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert sorted(name for name in names if "/" not in name) == ["creality_connect_plugin.py"]
        assert {name.split("/")[0] for name in names if "/" in name} == {
            "creality_connect_locales", "creality_connect_ui", "creality_connect-0.0.1.dist-info"}
        # Orca Cloud's check skips files it finds too large; the module must stay readable to it.
        assert archive.getinfo("creality_connect_plugin.py").file_size < 600_000
        archive.extractall(unpacked)
    host = FakeHost(language="zh_CN", presets=PRESETS, storage=tmp_path / "storage")
    (tmp_path / "storage").mkdir()
    module = load_module(host, unpacked / "creality_connect_plugin.py")
    assert module._SOURCE_DIR == unpacked.resolve()
    assert set(module.UI_TEXTS) == set(module.ORCA_UI_LOCALES)
    assert 'id="cc-config-boot">' in module.CrealityConnectScreen().get_config_ui()
    screen = host.load_plugin()
    page = screen.get_ui()
    assert "打印中" in page
    assert len(module._BUILD_ID) == 10 and module._BUILD_ID in page
    say(screen, {"type": "ready"})
    assert screen.posted[0]["devicePage"] == ""
    assert host.unknown == []


def test_the_released_module_stays_within_its_limits():
    release = build_package.release_source()
    assert build_package.release_violations(release) == []
    assert build_package.release_violations("import subprocess\n") == ["import subprocess"]
    assert build_package.release_violations("s.bind(('', 9998))\neval('1')\n") == ["use of .bind", "use of eval"]
    for path in list(ROOT.glob("*.py")) + list(ROOT.glob("*.md")) + list(ROOT.glob("creality_connect_*/*")) \
            + list(ROOT.glob("fixtures/*")):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        assert "192.168.10." not in text and "F6BE" not in text, "%s names somebody's printer" % path.name
