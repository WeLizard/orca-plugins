"""Print controls are scoped to the job the person confirmed."""

import pytest

from creality_connect_driver import RequestRejected, print_control_job, reset_print_identity
from creality_emulator import EmulatedPrinter
from fake_orca_host import FakeHost
from test_creality_connect import load_module, say, wait_for


JOB_A = {"state": 1, "printFileName": "old.gcode", "printId": "000", "printStartTime": 1795000000}
JOB_B = dict(JOB_A, printStartTime=1795000060)
PAUSE = {"method": "set", "params": {"pause": 1}}
RESUME = {"method": "set", "params": {"pause": 0}}
STOP = {"method": "set", "params": {"stop": 1}}
FILE_PATH = "/usr/data/printer_data/gcodes/benchy.gcode"
DELETE = {"method": "set", "params": {"opGcodeFile": "deleteprt:" + FILE_PATH}}
FEED = {"method": "set", "params": {"feedInOrOut": {"boxId": 1, "materialId": 0, "isFeed": 1}}}
LIGHT = {"method": "set", "params": {"lightSw": 1}}


def test_job_control_uses_active_phase_and_requires_an_identity():
    expected = ("old.gcode", "000", 1795000000, "")
    assert print_control_job(PAUSE["params"], JOB_A) == expected
    assert print_control_job(RESUME["params"], dict(JOB_A, state=5)) == expected
    assert print_control_job(RESUME["params"], dict(JOB_A, pause="1")) == expected
    assert print_control_job(STOP["params"], dict(JOB_A, state=9)) == expected
    for request, status in ((RESUME, JOB_A), (PAUSE, dict(JOB_A, state=5)), (PAUSE, dict(JOB_A, state=9)),
                            (STOP, dict(JOB_A, state=0)), (STOP, dict(JOB_A, printStartTime=None))):
        with pytest.raises(RequestRejected):
            print_control_job(request["params"], status)


def test_partial_status_of_a_new_print_cannot_reuse_the_previous_identity():
    stale = dict(JOB_A, pause=1, isPaused=1)
    for update in ({"state": 0}, {"state": 1, "printFileName": "old.gcode"}):
        reset_print_identity(stale, update)
        stale.update(update)
    with pytest.raises(RequestRejected):
        print_control_job(PAUSE["params"], stale)
    assert "pause" not in stale and "isPaused" not in stale


def test_a_separate_filepath_change_updates_the_command_target():
    status = dict(JOB_A, filePath="/printer_data/gcodes/first/old.gcode", pause=1)
    old = print_control_job(RESUME["params"], status)
    update = {"filePath": "/printer_data/gcodes/second/old.gcode", "printStartTime": JOB_A["printStartTime"]}
    reset_print_identity(status, update)
    status.update(update)
    assert print_control_job(PAUSE["params"], status) != old
    assert "pause" not in status


def test_worker_rechecks_the_target_after_queueing_before_writing():
    module = load_module(FakeHost())
    messages = []
    session = module.PrinterSession("127.0.0.1", lambda _, message: messages.append(message))
    session.running = lambda: True
    session.state = "online"
    session._status = dict(JOB_A)
    expected = list(print_control_job(PAUSE["params"], JOB_A))
    with pytest.raises(RequestRejected):
        session.request(PAUSE)
    session.request(PAUSE, expected_job=expected)
    session._status = dict(JOB_B)

    class Channel:
        def send_json(self, request):
            pytest.fail(f"stale print command reached the channel: {request}")

        def receive(self, timeout):
            session.stop()

    session._pump(Channel())
    assert messages == [{"type": "rejected", "code": "bad_value", "request": "jobControl"}]


@pytest.mark.parametrize(("command", "resource"), [(DELETE, "files"), (FEED, "slots")])
def test_worker_drops_a_resource_command_if_the_list_changes_after_queueing(command, resource):
    module = load_module(FakeHost())
    messages = []
    session = module.PrinterSession("127.0.0.1", lambda _, message: messages.append(message))
    session.running = lambda: True
    session.state = "online"
    session._status = {"state": 0}
    session._resource_revisions[resource] = 91
    session.request(command, expected_resource_revision=91)
    session._resource_revisions[resource] = 92

    class Channel:
        def send_json(self, request):
            pytest.fail(f"stale resource command reached the channel: {request}")

        def receive(self, timeout):
            session.stop()

    session._pump(Channel())
    assert messages == [{"type": "rejected", "code": "bad_value", "request": "resourceControl"}]


def test_late_writes_leave_both_printers_unchanged_until_current_confirmation(tmp_path):
    host = FakeHost(storage=tmp_path)
    module = load_module(host)
    screen = host.load_plugin()
    say(screen, {"type": "ready", "tag": 0})

    def revisions(tag, resource):
        return [message["resourceRevisions"][resource] for message in screen.posted
                if message.get("tag") == tag and resource in message.get("resourceRevisions", {})]

    def collect(printer, tag):
        module.CC_WS_PORT = printer.ws_port
        say(screen, {"type": "connect", "address": f"127.0.0.1:{printer.http_port}", "tag": tag})
        assert wait_for(lambda: any(message.get("state") == "online" and message.get("tag") == tag for message in screen.posted))
        say(screen, {"type": "request", "payload": {"method": "get", "params": {"reqGcodeFile": 1, "boxsInfo": 1}}})
        assert wait_for(lambda: revisions(tag, "files") and revisions(tag, "slots"))
        return {resource: revisions(tag, resource)[-1] for resource in ("files", "slots")}

    with EmulatedPrinter("k1c_cfs") as first, EmulatedPrinter("k1c_cfs") as second:
        try:
            old = collect(first, 1)
            current = collect(second, 2)
            assert old != current
            for command, resource in ((DELETE, "files"), (FEED, "slots")):
                for tag, revision in ((1, old[resource]), (1, current[resource]), (2, old[resource])):
                    say(screen, {"type": "request", "payload": command, "tag": tag, "resourceRevision": revision})
                    assert any(message.get("request") == "resourceControl" and message.get("tag") == tag
                               for message in screen.posted)
            say(screen, {"type": "request", "payload": LIGHT, "tag": 1})
            assert not first.sent_requests("set")
            assert not second.sent_requests("set")
            assert "benchy.gcode" in first.files and "benchy.gcode" in second.files

            say(screen, {"type": "request", "payload": {"method": "get", "params": {"reqGcodeFile": 1, "boxsInfo": 1}}})
            assert wait_for(lambda: all(len(revisions(2, resource)) >= 2 for resource in current))
            assert all(revisions(2, resource)[-1] == value for resource, value in current.items())
            for command, resource in ((FEED, "slots"), (DELETE, "files")):
                say(screen, {"type": "request", "payload": command, "tag": 2, "resourceRevision": current[resource]})
            assert wait_for(lambda: second.sent_requests("set") == [FEED, DELETE])
            assert "benchy.gcode" in first.files and "benchy.gcode" not in second.files
        finally:
            say(screen, {"type": "disconnect", "tag": 3})
