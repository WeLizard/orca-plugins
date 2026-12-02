"""Creality LAN print history and its distinct wire operation."""

import pytest

from creality_connect_driver import RequestRejected, checked_request, history_ids
from creality_emulator import EmulatedPrinter
from fake_orca_host import FakeHost
from test_creality_connect import load_module, session_for, wait_for


def delete_history(value):
    return {"method": "set", "params": {"deleteHistory": value}}


def test_delete_history_accepts_the_exact_single_id_from_a_complete_list():
    ids = history_ids([{"id": "003", "filename": "old.gcode"}, {"id": 9, "filename": "new.gcode"}])
    for valid in (["003"], [9]):
        assert checked_request(delete_history(valid), current_history=ids) == delete_history(valid)
    for invalid in ([], [3], ["9"], ["003", 9], [True], [9.0], [None], ["../old.gcode"], 9):
        with pytest.raises(RequestRejected):
            checked_request(delete_history(invalid), current_history=ids)
    with pytest.raises(RequestRejected):
        checked_request({"method": "set", "params": {"deleteHistory": [9], "opGcodeFile": "deleteprt:new.gcode"}},
                        current_history=ids)


@pytest.mark.parametrize("invalid", [None, 11, {}, {"id": 2}, {"id": "001", "filename": "duplicate.gcode"}])
def test_incomplete_or_ambiguous_history_list_cannot_authorize_deletion(invalid):
    ids = history_ids([{"id": 1, "filename": "valid.gcode"}, invalid])
    assert not ids
    with pytest.raises(RequestRejected):
        checked_request(delete_history([1]), current_history=ids)


def test_emulated_history_deletion_leaves_original_gcode_and_refreshes_real_history():
    module = load_module(FakeHost())
    with EmulatedPrinter("k1c_cfs", tick=0.05) as printer:
        original_files = dict(printer.files)
        session, messages = session_for(module, printer)
        get_history = {"method": "get", "params": {"reqHistory": 1}}

        def histories():
            return [message["data"]["historyList"] for message in messages if "historyList" in message.get("data", {})]

        try:
            assert wait_for(lambda: session.state == "online")
            with pytest.raises(RequestRejected):
                session.request(delete_history([3]))
            session.request(get_history)
            assert wait_for(lambda: len(histories()) == 1)
            assert [entry["id"] for entry in histories()[0]] == [3, 2]
            assert histories()[0][0]["filename"].endswith("/calibration_cube.gcode")
            assert "calibration_cube.gcode" in original_files
            assert "historyList" not in session.snapshot()

            session.request(delete_history([3]))
            assert wait_for(lambda: {"type": "history_delete_sent", "id": 3} in messages)
            with pytest.raises(RequestRejected):
                session.request(delete_history([3]))
            session.request(get_history)
            assert wait_for(lambda: len(histories()) == 2)
            assert [entry["id"] for entry in histories()[1]] == [2]
            assert printer.sent_requests("set") == [delete_history([3])]
            assert printer.files == original_files
        finally:
            session.stop()
