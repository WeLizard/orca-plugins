import copy
import json

from test_creality_connect import EmulatedPrinter, FakeHost, ROOT, load_module, say, wait_for


def source_fixture():
    return json.loads((ROOT / "fixtures" / "creality_lan_catalog_source_fixture.json").read_text(encoding="utf-8"))


def test_catalog_sanitization_bounds_and_keeps_distinct_ranges(tmp_path):
    module = load_module(FakeHost(storage=tmp_path))
    fixture = source_fixture()
    fragment = copy.deepcopy(fixture[0])
    fragment["base"].update({"name": "Single bound", "minTemp": "215.00000001", "maxTemp": "240.5"})
    reversed_range = copy.deepcopy(fixture[0])
    reversed_range["base"].update({"name": "Invalid bounds", "minTemp": 300, "maxTemp": 200})
    profiles = module.printer_filament_catalog(fixture + fixture + [fragment, reversed_range])
    assert [(entry["name"], entry["minTemp"], entry["maxTemp"]) for entry in profiles] == [
        ("Hyper PLA", 190, 240), ("Hyper PLA", 200, 250), ("Workshop PETG", 220, 265),
        ("Single bound", 215, None), ("Invalid bounds", None, None),
    ]
    assert all(set(entry) == {"source", "type", "vendor", "name", "minTemp", "maxTemp"} for entry in profiles)
    assert all(entry["source"] == "printer" for entry in profiles)
    assert module.printer_filament_catalog({"Creality": fixture}) is None
    assert module.printer_filament_catalog([None] * 512 + fixture) == []
    assert module.printer_filament_catalog([{"base": {"name": "A" * 61, "meterialType": "PLA"}}]) == []
    assert module.printer_filament_catalog([{"base": {"name": "Bad\nname", "meterialType": "PLA"}}]) == []
    assert module.printer_filament_catalog([{"base": {"name": "A", "meterialType": "evil;type"}}]) == []
    for invalid in (True, 214.99999999, 215.00000002, "215.25"):
        assert module._catalog_temperature(invalid) is None
    assert module._catalog_temperature(350 + 1e-8) == 350


def test_orca_limit_counts_only_valid_unique_profiles(tmp_path):
    hidden = ("Hidden", {"filament_type": "Hidden"}, False, True)
    incompatible = ("Incompatible", {"filament_type": "Incompatible"}, True, False)
    duplicate = ("Duplicate", {"filament_type": "PLA"}, True, True)
    invalid = ("Invalid", {"filament_type": "bad/type"}, True, True)
    last = ("Late flexible filament", {"filament_type": "TPU"}, True, True)
    more = [(f"PETG {index}", {"filament_type": "PETG"}, True, True) for index in range(512)]
    host = FakeHost(storage=tmp_path, filament_presets=[hidden, incompatible] * 256
                    + [invalid, duplicate] * 256 + [last] + more)
    profiles = load_module(host).orca_filament_choices()
    assert len(profiles) == 512
    assert [(entry["type"], entry["name"]) for entry in profiles[:3]] == [
        ("PLA", "Duplicate"), ("TPU", "Late flexible filament"), ("PETG", "PETG 0"),
    ]
    assert profiles[-1]["name"] == "PETG 509"


def test_bridge_queries_catalog_for_current_tag_and_delivers_only_sanitized_profiles(tmp_path, monkeypatch):
    host = FakeHost(storage=tmp_path)
    module = load_module(host)
    screen = host.load_plugin()
    fixture = source_fixture()
    request = {"type": "request", "payload": {"method": "get", "params": {"reqMaterials": 1}}}
    with EmulatedPrinter("k1c_cfs", filament_catalog=fixture) as printer:
        monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
        try:
            say(screen, {"type": "connect", "tag": 3, "address": f"127.0.0.1:{printer.http_port}"})
            assert wait_for(lambda: screen._session.state == "online")
            say(screen, {**request, "tag": 2})
            say(screen, {**request, "tag": 3})
            assert wait_for(lambda: any("filamentCatalog" in message for message in screen.posted))
            frames = [message for message in screen.posted if "filamentCatalog" in message]
            assert frames == [{"type": "frame", "tag": 3, "data": {},
                               "filamentCatalog": module.printer_filament_catalog(fixture)}]
            assert printer.sent_requests("get").count(request["payload"]) == 1
            assert "pressure_advance" not in json.dumps(screen.posted)
            assert "retMaterials" not in screen._session.snapshot()
        finally:
            screen.on_unload()
