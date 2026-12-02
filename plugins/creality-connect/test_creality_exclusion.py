"""The Creality Print LAN object-list and single-object write contract."""

import json

import pytest

from test_creality_connect import driver, host, load_module, printer, say, session_for, wait_for


def status(**changes):
    return {
        "state": 1, "printFileName": "/a.gcode", "printId": "000000",
        "printStartTime": 12345, "objects": json.dumps([{"name": "base"}, {"name": "cap ①"}]),
        "current_object": "base", "excluded_objects": [], **changes,
    }


def exclude(*names):
    return {"method": "set", "params": {"excludeObjects": list(names)}}


@pytest.mark.parametrize("changes,names", [
    ({"state": 0}, ["cap ①"]), ({"state": 9}, ["cap ①"]),
    ({"printFileName": ""}, ["cap ①"]), ({"printStartTime": 0}, ["cap ①"]),
    ({"objects": None}, ["cap ①"]), ({"objects": "[invalid"}, ["cap ①"]),
    ({"objects": [{"name": "x"}, {"name": "x"}]}, ["x"]),
    ({"objects": [{"name": "x"}, {"name": "x\n"}]}, ["x\n"]),
    ({"excluded_objects": None}, ["cap ①"]), ({"current_object": None}, ["cap ①"]),
    ({"current_object": "unknown current object"}, ["cap ①"]),
    ({"excluded_objects": "[invalid"}, ["cap ①"]), ({"excluded_objects": "{}"}, ["cap ①"]),
    ({"excluded_objects": "[false]"}, ["cap ①"]), ({"excluded_objects": '["cap ①"]'}, ["cap ①"]),
    ({"excluded_objects": ["ghost"]}, ["cap ①"]), ({"excluded_objects": ["base"]}, ["cap ①"]),
    ({"excluded_objects": ["cap ①"]}, ["cap ①"]), ({}, ["base"]),
    ({}, ["unknown"]), ({}, ["base", "cap ①"]), ({}, []), ({}, [{}]),
])
def test_object_write_rejects_wrong_job_name_or_count(changes, names):
    with pytest.raises(driver.RequestRejected):
        driver.checked_request(exclude(*names), status(**changes))


def test_object_name_is_sent_verbatim_and_print_start_identifies_local_jobs():
    request = exclude("cap ①")
    assert driver.checked_request(request, status(state=5)) == request
    assert driver.checked_request(request, status(state=5, excluded_objects="[]")) == request


def test_job_token_normalizes_numeric_text_without_accepting_boolean_or_unsafe_timestamps():
    assert driver.object_job(status(state=" 1 ", printId=None, printStartTime="00123")) == ("/a.gcode", "", 123, "")
    assert driver.object_job(status(state=True)) is None
    for invalid in (True, 2.5, "1.5", "１２", 9007199254740992, float("inf")):
        assert driver.object_job(status(printStartTime=invalid)) is None
        assert driver.object_job(status(printStartTime=invalid, printId="job")) == ("/a.gcode", "job", None, "")


def test_object_list_and_confirmation_through_printer_session(host, printer):
    module = load_module(host)
    printer.begin_print()
    session, messages = session_for(module, printer)
    try:
        assert wait_for(lambda: session.snapshot().get("state") == 1)
        messages.clear()
        session.request({"method": "get", "params": {"reqPrintObjects": 1}})
        assert wait_for(lambda: any("objects" in msg.get("data", {}) for msg in messages))
        answer = next(msg["data"] for msg in messages if "objects" in msg.get("data", {}))
        assert answer["excluded_objects"] == "[]"
        objects = json.loads(answer["objects"])
        assert [item["name"] for item in objects] == ["base", "bracket", "cap"]
        assert all(len(item["center"]) == 2 and len(item["polygon"]) >= 3 for item in objects)
        assert session.snapshot()["bedSize_x"] == session.snapshot()["bedSize_y"] == 220
        original_job = list(driver.object_job(session.snapshot()))
        session.request(exclude("cap"), expected_object_job=original_job)
        assert wait_for(lambda: session.snapshot().get("excluded_objects") == ["cap"])
        assert wait_for(lambda: any(msg.get("data", {}).get("excluded_objects") == '["cap"]' for msg in messages))
        printer.push({"excluded_objects": "{"})
        assert wait_for(lambda: session.snapshot().get("excluded_objects") is None)
        with pytest.raises(driver.RequestRejected):
            session.request(exclude("bracket"), expected_object_job=original_job)
        printer.push({"excluded_objects": '["cap"]'})
        assert wait_for(lambda: session.snapshot().get("excluded_objects") == ["cap"])
        printer.push({"printStartTime": printer.status["printStartTime"] + 1})
        assert wait_for(lambda: "objects" not in session.snapshot())
        with pytest.raises(driver.RequestRejected):
            session.request(exclude("bracket"), expected_object_job=original_job)
        session.request({"method": "get", "params": {"reqPrintObjects": 1}})
        assert wait_for(lambda: "objects" in session.snapshot())
        # The new print has the same names. The old dialog still belongs to the previous print.
        with pytest.raises(driver.RequestRejected):
            session.request(exclude("bracket"), expected_object_job=original_job)
        with pytest.raises(driver.RequestRejected):
            session.request(exclude("bracket"))
        assert [r for r in printer.received if "excludeObjects" in r["params"]] == [exclude("cap")]
    finally:
        session.stop()


def test_object_command_requires_the_current_printer_tag(host, printer, monkeypatch):
    module = load_module(host)
    monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
    printer.begin_print()
    screen = host.load_plugin()
    say(screen, {"type": "ready"})
    say(screen, {"type": "connect", "address": "127.0.0.1", "tag": 4})
    try:
        assert wait_for(lambda: any("objects" in msg.get("data", {}) for msg in screen.posted))
        request = {"type": "request", "payload": exclude("bracket"),
                   "expectedObjectJob": list(driver.object_job(printer.status))}
        for tag in (None, 3, True):
            say(screen, dict(request, tag=tag))
            assert screen.posted[-1]["type"] == "rejected"
        say(screen, dict(request, tag=4))
        assert wait_for(lambda: printer.status.get("excluded_objects") == '["bracket"]')
        assert [r for r in printer.received if "excludeObjects" in r["params"]] == [exclude("bracket")]
    finally:
        say(screen, {"type": "disconnect"})


def test_same_basename_at_a_different_path_invalidates_old_objects_in_the_worker(host, printer):
    module = load_module(host)
    printer.begin_print()
    printer.push({"printFileName": "benchy.gcode", "filePath": "/first/benchy.gcode"})
    session, _messages = session_for(module, printer)
    try:
        assert wait_for(lambda: "objects" in session.snapshot())
        original_job = list(driver.object_job(session.snapshot()))
        new_path = "/second/benchy.gcode"
        printer.push({"filePath": new_path, "printStartTime": original_job[2]})
        assert wait_for(lambda: session.snapshot().get("filePath") == new_path)
        assert "objects" not in session.snapshot()
        session.request({"method": "get", "params": {"reqPrintObjects": 1}})
        assert wait_for(lambda: "objects" in session.snapshot())
        with pytest.raises(driver.RequestRejected):
            session.request(exclude("bracket"), expected_object_job=original_job)
        assert not printer.sent_requests("set")
    finally:
        session.stop()
