import copy
import json

import pytest

from test_creality_connect import ROOT, EmulatedPrinter, FakeHost, driver, load_module, say, wait_for


def captured_slots():
    capture = json.loads((ROOT / "fixtures" / "k1c_2025_cfs_printing.json").read_text(encoding="utf-8"))
    return {"state": 0, "boxsInfo": capture["boxsInfo"]}


def test_spool_write_uses_latest_metadata_from_the_real_k1c_shape():
    status = captured_slots()
    request = {"method": "set", "params": {"modifyMaterial": {"boxId": 1, "id": 0, "color": "#3287fa"}}}
    validated = driver.checked_request(request, status)
    newer = copy.deepcopy(status)
    slot = newer["boxsInfo"]["materialBoxs"][1]["materials"][0]
    slot.update({"type": "PLA+", "vendor": "Other", "minTemp": 195, "rfid": "00000"})
    assert driver.material_write_request(validated["params"]["modifyMaterial"], newer) == {
        "method": "set", "params": {"modifyMaterial": {
            "boxId": 1, "id": 0, "rfid": "00000", "type": "PLA+", "vendor": "Other", "name": "Hyper PLA",
            "color": "#03287fa", "minTemp": 195 + 1e-8, "maxTemp": 240 + 1e-8, "pressure": 0.05,
        }},
    }
    with pytest.raises(driver.RequestRejected, match="slot_edit_busy"):
        driver.material_write_request(validated["params"]["modifyMaterial"], {**newer, "feedState": 1})
    with pytest.raises(driver.RequestRejected, match="bad_value"):
        driver.material_write_request({**validated["params"]["modifyMaterial"], "rfid": "forged"}, newer)
    del slot["rfid"]
    with pytest.raises(driver.RequestRejected, match="slot_edit_unavailable"):
        driver.material_write_request(validated["params"]["modifyMaterial"], newer)


def test_late_spool_edit_cannot_reach_another_printer_with_the_same_slot(tmp_path, monkeypatch):
    host = FakeHost(storage=tmp_path)
    module = load_module(host)
    screen = host.load_plugin()
    with EmulatedPrinter("k1c_cfs") as first, EmulatedPrinter("k1c_cfs") as second:
        try:
            for tag, printer in enumerate((first, second), 1):
                monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
                say(screen, {"type": "connect", "tag": tag, "address": f"127.0.0.1:{printer.http_port}"})
                assert wait_for(lambda: screen._session.state == "online")
                say(screen, {"type": "request", "payload": {"method": "get", "params": {"boxsInfo": 1}}})
                assert wait_for(lambda: "boxsInfo" in screen._session.snapshot())
            stale = {"method": "set", "params": {"modifyMaterial": {"boxId": 1, "id": 0, "color": "#012345"}}}
            say(screen, {"type": "request", "tag": 1, "payload": stale})
            say(screen, {"type": "request", "payload": stale})
            assert [(reply["tag"], reply["code"]) for reply in screen.posted
                    if reply.get("request") == "modifyMaterial"] == [(1, "bad_value"), (None, "bad_value")]
            current = {"method": "set", "params": {"modifyMaterial": {"boxId": 1, "id": 0, "color": "#3287fa"}}}
            say(screen, {"type": "request", "tag": 2, "payload": current})
            assert wait_for(lambda: second.boxes["materialBoxs"][1]["materials"][0]["color"] == "#3287fa")
            edits = [request["params"]["modifyMaterial"]["color"] for request in second.sent_requests("set")]
            assert edits == ["#03287fa"]
            assert first.sent_requests("set") == []
        finally:
            screen.on_unload()


@pytest.mark.parametrize(("minimum", "maximum", "encoded"), [
    (190, 350, (190 + 1e-8, 350 + 1e-8)),
    (195.25, 240.75, (195.25, 240.75)),
])
def test_spool_temperature_stays_stable_when_the_printer_echoes_two_colour_edits(minimum, maximum, encoded):
    status = captured_slots()
    slot = status["boxsInfo"]["materialBoxs"][1]["materials"][0]
    slot.update({"minTemp": minimum, "maxTemp": maximum})
    for color in ("#012345", "#3287fa"):
        wire = driver.material_write_request({"boxId": 1, "id": 0, "color": color}, status)
        record = wire["params"]["modifyMaterial"]
        slot.update({"minTemp": record["minTemp"], "maxTemp": record["maxTemp"]})
        assert (record["minTemp"], record["maxTemp"]) == encoded


def test_filament_choices_use_visible_compatible_orca_presets_only(tmp_path):
    host = FakeHost(storage=tmp_path, filament_presets=[
        ("Installed PLA", {"filament_type": "PLA", "filament_vendor": '"Maker A"', "unrelated": "secret",
                           "nozzle_temperature_range_low": "185", "nozzle_temperature_range_high": 235}, True, True),
        ("Installed ABS", {"filament_type": "ABS", "filament_vendor": "Maker B", "nozzle_temperature": "250"}, True, True),
        ("Installed ABS", {"filament_type": "ABS", "filament_vendor": "Maker B"}, True, True),
        ("Hidden PETG", {"filament_type": "PETG", "filament_vendor": "Hidden"}, False, True),
        ("Incompatible PC", {"filament_type": "PC", "filament_vendor": "Incompatible"}, True, False),
    ])
    load_module(host)
    screen = host.load_plugin()
    say(screen, {"type": "filament_choices", "requestId": 1, "tag": 7})
    assert screen.posted == []
    say(screen, {"type": "filament_choices", "requestId": 2, "tag": 0})
    assert screen.posted == [{"type": "filament_choices", "requestId": 2, "tag": 0, "choices": [
        {"source": "orca", "type": "PLA", "vendor": "Maker A", "name": "Installed PLA", "minTemp": 185, "maxTemp": 235},
        {"source": "orca", "type": "ABS", "vendor": "Maker B", "name": "Installed ABS", "minTemp": None, "maxTemp": None},
    ]}]
    assert host.unknown == []
    assert host.preset_keys_read == {"filament_type", "filament_vendor", "nozzle_temperature_range_low",
                                     "nozzle_temperature_range_high"}


def test_previous_orca_host_returns_no_filament_choices(tmp_path):
    host = FakeHost(storage=tmp_path, filament_presets=None)
    module = load_module(host)
    assert module.orca_filament_choices() == []
    assert host.preset_keys_read == set()
