"""CFS movement requests are checked again by the bridge worker before writing."""

import json
from collections import deque
from types import SimpleNamespace

import pytest

from creality_connect_driver import RequestRejected, checked_request
from fake_orca_host import FakeHost
from test_creality_connect import load_module


FEED = {"method": "set", "params": {"feedInOrOut": {"boxId": 1, "materialId": 0, "isFeed": 1}}}
RFID = {"method": "set", "params": {"refreshBox": {"boxId": 1, "materialId": 0}}}
EDIT = {"method": "set", "params": {"modifyMaterial": {"boxId": 1, "id": 0, "color": "#123456"}}}


def cfs_status(**changes):
    return {"state": 0, "feedState": 0, "boxsInfo": {"materialBoxs": [
        {"id": 1, "type": 0, "state": 1, "materials": [
            {"id": 0, "state": 2, "editStatus": 2, "selected": 0, "type": "PLA", "color": "#FFFFFF"},
            {"id": 1, "state": 0},
        ]},
        {"id": 0, "type": 1, "state": 1, "materials": [
            {"id": 0, "state": 2, "selected": 0, "type": "PETG", "color": "#222222"},
        ]},
    ]}, **changes}


@pytest.mark.parametrize("invalid", [1, 11, 101, None, False, "", "0", 14.5, {}])
def test_reported_busy_or_invalid_feed_state_rejects_an_idle_printer(invalid):
    with pytest.raises(RequestRejected) as error:
        checked_request(FEED, {"state": 0, "feedState": invalid})
    assert error.value.code == "feed_busy"


@pytest.mark.parametrize("ready", [{}, *({"feedState": state} for state in (0, 3, 14, 100))])
def test_feed_write_reaches_the_channel_only_if_both_bridge_checks_allow_it(ready):
    module = load_module(FakeHost())
    screen = module.CrealityConnectScreen()
    screen._page_code = "feed-test"
    screen._tag = 4
    posted = deque()
    screen._post = posted.append
    session = screen._session = module.PrinterSession("127.0.0.1", screen._post_from)
    session.state = "online"
    session.running = lambda: True
    session._resource_revisions["slots"] = 91

    def send(request_id):
        screen.on_message({"type": "request", "tag": 4, "code": "feed-test", "payload": FEED,
                           "resourceRevision": 91, "cfsRequestId": request_id})

    def rejection(request_id):
        return {"type": "rejected", "code": "feed_busy", "request": "resourceControl",
                "tag": 4, "cfsRequestId": request_id}

    session._status = {"state": 0, "feedState": 11}
    send(1)
    assert posted.popleft() == rejection(1)

    writes = []

    class Channel:
        def send_json(self, request):
            writes.append(request)

        def receive(self, timeout):
            if not writes:
                assert posted.popleft() == rejection(2)
                session._status = {"state": 0, **ready}
                send(3)
            else:
                session.stop()

    session._status = {"state": 0, **ready}
    send(2)
    session._status = {"state": 0, "feedState": 11}
    session._pump(Channel())
    assert writes == [FEED]
    assert not posted


@pytest.mark.parametrize(("changes", "code"), [
    ({"state": 1}, "rfid_busy"), ({"state": 5}, "rfid_busy"), ({"state": 8}, "rfid_busy"),
    ({"feedState": 11}, "rfid_busy"), ({"feedState": None}, "rfid_busy"),
    ({"materialStatus": 1}, "rfid_busy"), ({"materialDetector1": 0}, "rfid_occupied"),
    ({"refreshBox": -1}, "rfid_preloading"),
])
def test_rfid_refuses_legacy_print_and_filament_interlocks(changes, code):
    with pytest.raises(RequestRejected) as error:
        checked_request(RFID, cfs_status(**changes))
    assert error.value.code == code


def test_rfid_needs_a_loaded_cfs_slot_and_an_unoccupied_path():
    status = cfs_status()
    status.pop("feedState")
    assert checked_request(RFID, status) == RFID
    for box_id, slot_id in [(0, 0), (1, 1), (4, 0)]:
        with pytest.raises(RequestRejected) as error:
            checked_request({"method": "set", "params": {"refreshBox": {"boxId": box_id, "materialId": slot_id}}}, status)
        assert error.value.code == "rfid_unavailable"
    for box in status["boxsInfo"]["materialBoxs"]:
        box["materials"][0]["selected"] = 1
        with pytest.raises(RequestRejected) as error:
            checked_request(RFID, status)
        assert error.value.code == "rfid_occupied"
        box["materials"][0]["selected"] = 0
    external = status["boxsInfo"]["materialBoxs"][1]
    external["type"] = "1"
    external["materials"][0]["selected"] = "1"
    with pytest.raises(RequestRejected) as error:
        checked_request(RFID, {**status, "materialDetector1": "1"})
    assert error.value.code == "rfid_occupied"
    external["materials"][0]["selected"] = 0
    status["boxsInfo"]["materialBoxs"][0]["state"] = 0
    with pytest.raises(RequestRejected) as error:
        checked_request(RFID, status)
    assert error.value.code == "rfid_unavailable"


def test_external_feed_needs_filament_and_a_defined_type_when_the_printer_reports_them():
    status = cfs_status()
    for load, reason in [(1, "feed_rack_insert"), (0, "feed_rack_no_filament")]:
        external = {"method": "set", "params": {"feedInOrOut": {"boxId": 0, "materialId": 0, "isFeed": load}}}
        assert checked_request(external, status) == external
        with pytest.raises(RequestRejected) as error:
            checked_request(external, {**status, "materialDetector1": 1})
        assert error.value.code == reason
        assert checked_request(FEED, {**status, "materialDetector1": 1}) == FEED
    status["boxsInfo"]["materialBoxs"][1]["materials"][0]["type"] = ""
    with pytest.raises(RequestRejected) as error:
        checked_request(external, status)
    assert error.value.code == "feed_rack_set_type"


def test_worker_rechecks_rfid_and_locks_competing_writes_until_raw_reply_and_fresh_slots(monkeypatch):
    module = load_module(FakeHost())
    posted, writes = [], []
    session = module.PrinterSession("127.0.0.1", lambda _, message: posted.append(message))
    session.state = "online"
    session.running = lambda: True
    session._status = cfs_status()
    session._resource_revisions["slots"] = 91
    session._resource_fingerprints["slots"] = module._slot_fingerprint(session._status["boxsInfo"])
    session._idle = lambda: False
    now = 0
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now))

    def queue(request, request_id):
        session.request(request, expected_resource_revision=session._resource_revisions["slots"], cfs_request_id=request_id)

    queue(RFID, 1)
    session._status = cfs_status(materialDetector1=0)

    class Channel:
        frames = iter([cfs_status(), {"cmd": "refreshBox", "result": {"code": -1}}, {"nozzleTemp": 210},
                       {**cfs_status(), "cmd": "refreshBox", "result": {"code": 23}},
                       {"boxsInfo": {"materialBoxs": [None]}}, cfs_status()])

        def send_json(self, request):
            writes.append(request)

        def receive(self, timeout):
            nonlocal now
            if not writes:
                assert posted == [{"type": "rejected", "code": "rfid_occupied", "request": "resourceControl", "cfsRequestId": 1}]
                session._status = cfs_status()
                queue(RFID, 2)
                queue(RFID, 3)
                queue(FEED, 4)
                session.request(EDIT)
                return None
            if len(writes) > 1:
                session.stop()
                return None
            snapshot = session.snapshot()
            frame = next(self.frames, None)
            if frame is None:
                assert snapshot.get("refreshBox") == 23 and "cmd" not in snapshot and "result" not in snapshot
                queue(FEED, 5)
                return None
            now += 21
            if snapshot.get("refreshBox") == -1:
                with pytest.raises(RequestRejected) as error:
                    queue(FEED, 6)
                assert error.value.code == "rfid_preloading"
            elif "cmd" not in frame:
                queue(FEED, 6)
            return json.dumps(frame)

    session._pump(Channel())
    assert writes == [RFID, FEED]
    assert posted[1] == {"type": "rfid_refresh_sent", "cfsRequestId": 2}
    assert posted[2:5] == [
        {"type": "rejected", "code": "rfid_preloading", "request": "resourceControl", "cfsRequestId": 3},
        {"type": "rejected", "code": "rfid_preloading", "request": "resourceControl", "cfsRequestId": 4},
        {"type": "rejected", "code": "rfid_preloading", "request": "modifyMaterial"},
    ]
    assert any(message.get("data", {}).get("result") == {"code": 23} for message in posted)
    assert any(message.get("cfsRequestId") == 6 and message.get("code") == "rfid_preloading" for message in posted)
