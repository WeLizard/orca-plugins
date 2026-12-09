"""Exercise the same registered capabilities Orca 2.5.2 calls for Pages, Script and CFS."""

import json
import re
from types import SimpleNamespace

import pytest

from creality_emulator import EmulatedPrinter
from fake_orca_host import FakeHost, _PresetTransaction
from test_creality_connect import load_module, say, wait_for


def boot(html):
    return json.loads(re.search(r'id="cc-boot">(.*?)</script>', html).group(1))


def config_boot(html):
    return json.loads(re.search(r'id="cc-config-boot">(.*?)</script>', html).group(1))


def set_ports(plugin, root, address, ws_port):
    (root / plugin.SETTINGS_FILE).write_text(
        json.dumps({"connections": {address: {"wsPort": ws_port}}}), encoding="utf-8")


def test_device_file_refreshed_at_activation_and_script_without_page(tmp_path):
    host = FakeHost(language="ru", storage=tmp_path)
    plugin = load_module(host)
    host.load_plugin()
    launcher = host.capabilities[1]()
    assert launcher.has_config_ui() and config_boot(launcher.get_config_ui())["hasPages"]
    set_ports(plugin, tmp_path, "printer.local", 9998)
    device = tmp_path / plugin.DEVICE_PAGE_FILE
    device.write_text("old cached page", encoding="utf-8")
    launcher.on_load()
    saved = boot(device.read_text(encoding="utf-8"))
    assert saved["mode"] == "direct" and saved["connections"]["printer.local"] == {"wsPort": 9998}
    assert not host.windows
    launcher.execute()
    assert boot(host.windows[0].options["html"])["mode"] == "bridge"
    host.windows[0].options["on_message"]({"type": "ready", "code": launcher._page_code})
    assert host.windows[0].posted[0]["devicePage"] == ""
    assert host.unknown == []


def test_config_theme_applies_on_open_and_copies_the_local_device_address(tmp_path):
    host = FakeHost(storage=tmp_path)
    plugin = load_module(host)
    screen = host.load_plugin()
    settings_file = tmp_path / plugin.SETTINGS_FILE
    settings_file.write_text(json.dumps({"theme": "fluidd", "address": "[::1]:8080"}), encoding="utf-8")
    assert screen.get_default_config() == {"theme": ""}
    host.configs[screen.get_name()] = {"theme": "mainsail"}
    screen.on_load()
    assert boot(screen.get_ui())["theme"] == "mainsail"
    screen._open_session = lambda: None
    say(screen, {"type": "ready", "tag": 1})
    assert screen.posted[0]["theme"] == "mainsail"
    saved = tmp_path / plugin.DEVICE_PAGE_FILE
    assert boot(saved.read_text(encoding="utf-8"))["theme"] == "fluidd"
    config = config_boot(screen.get_config_ui())
    assert config["savedTheme"] == "fluidd"
    assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/device/[0-9a-f]{32}", config["deviceUrl"])

    launcher = host.capabilities[1]()
    assert boot(launcher.get_ui())["theme"] == "fluidd"
    host.configs[launcher.get_name()] = {"theme": "unsupported"}
    assert boot(launcher.get_ui())["theme"] == "fluidd"
    assert host.unknown == []
    screen.on_unload()


def test_older_host_without_native_agent_still_registers_window(tmp_path):
    host = FakeHost(storage=tmp_path, pages=False, agent_api=False)
    plugin = load_module(host)
    screen = host.load_plugin()
    assert host.capabilities == [plugin.CrealityConnectScreen]
    assert screen.execute().status == "success"
    assert host.unknown == []


def test_native_sync_subscribes_before_toolbar_click_and_clears_old_printer(tmp_path):
    selected = [("Creality Hyper PLA @ Test", {"filament_type": "PLA", "filament_vendor": "Creality"}, "PLA001")]
    host = FakeHost(storage=tmp_path, filaments=selected)
    plugin = load_module(host)
    host.load_plugin()
    agent = host.capabilities[2]()
    events, reports = [], []
    agent.set_on_local_connect_fn(lambda state, dev, reason: events.append((state, dev)))
    def store_report(dev, raw):
        message = json.loads(raw)
        if "print" in message:
            reports.append((dev, message["print"]))

    agent.set_on_local_message_fn(store_report)
    assert agent.get_agent_info().id == "creality-connect-cfs"
    assert agent.get_filament_sync_mode() == host.module.printer_agent.FilamentSyncMode.Subscription
    with EmulatedPrinter("k1c_cfs") as emulated:
        addr = "127.0.0.1:%d" % emulated.http_port
        set_ports(plugin, tmp_path, addr, emulated.ws_port)
        params = SimpleNamespace(host="127.0.0.1", port=str(emulated.http_port), dev_id=addr)
        try:
            assert agent.start_discovery(True, False)
            assert agent.set_user_selected_machine(addr) == 0
            assert agent.connect_printer(params) == 0
            assert wait_for(lambda: reports and reports[-1][1].get("ams"))
            assert events == [(0, addr)] and reports[-1][0] == addr
            data = reports[-1][1]
            assert data["command"] == "push_status" and data["msg"] == 0
            # Clears a model name that 0.0.1 stored as the printer type when the printer was added.
            assert data["printer_type"] == ""
            assert data["ams"]["ams_exist_bits"] == "1" and data["ams"]["tray_exist_bits"] == "7"
            trays = data["ams"]["ams"][0]["tray"]
            assert [(t["id"], t["tray_type"]) for t in trays] == [("0", "PETG"), ("1", "PLA"),
                                                                  ("2", "PLA"), ("3", "")]
            assert trays[1]["tray_info_idx"] == "PLA001" and trays[1]["tray_color"] == "BA552AFF"
            assert trays[3]["tray_slot_placeholder"] == "1" and data["vt_tray"]["tray_type"] == "TPU"
            assert agent.start_send_gcode_to_sdcard(SimpleNamespace(project_name="verify_job", dev_id=addr), None, None, None) == 0
            old = agent._session
            assert not agent.fetch_filament_info("another printer", agent.get_filament_sync_mode())
            emulated.boxes = {"materialBoxs": []}
            assert agent.fetch_filament_info(addr, agent.get_filament_sync_mode())
            assert wait_for(lambda: reports[-1][1].get("ams", {}).get("ams_exist_bits") == "0")
        finally:
            agent.on_unload()
        count = len(reports)
        agent._deliver(old, {"type": "frame", "data": {"boxsInfo": {"materialBoxs": []}}})
        assert len(reports) == count
    assert host.unknown == []


def test_multi_box_mapping_keeps_holes_and_strips_firmware_colour_prefix(tmp_path):
    plugin = load_module(FakeHost(storage=tmp_path))
    spool = {"id": 3, "state": 2, "type": "ABS", "color": "#0aabbcc"}
    boxes = [{"id": 1, "type": 0, "state": 1, "materials": []},
             {"id": 2, "type": 0, "state": 1, "materials": [spool]}]
    ams = plugin._native_filament_report({"materialBoxs": boxes}, [])["ams"]
    assert ams["ams_exist_bits"] == "3" and ams["tray_exist_bits"] == "80"
    assert ams["ams"][1]["tray"][3]["tray_color"] == "AABBCCFF"


def orca_blocks_send(source_model_id, printer_type):
    """OrcaSlicer's DevPrinterConfigUtil::is_printer_model_compatible, negated (main 4c3743f, v2.5.3).

    The send dialog compares the profile's vendor model_id with the device's printer type,
    which the add-printer dialog takes from DetectResult.model_id. An empty side counts as an
    unknown model and never blocks; Creality models list no compatible machines.
    """
    return bool(source_model_id and printer_type) and source_model_id != printer_type


def test_explicit_rebinding_detects_real_telemetry_and_reports_an_unknown_model(tmp_path):
    with EmulatedPrinter("k1c_cfs") as printer:
        addr = "127.0.0.1:%d" % printer.http_port
        host = FakeHost(storage=tmp_path, presets=[("physical K1", {
            "print_host": "http://" + addr + "/", "printer_model": "Creality K1C CFS-C",
        })])
        plugin = load_module(host)
        host.load_plugin()
        set_ports(plugin, tmp_path, addr, printer.ws_port)
        agent = host.capabilities[2]()
        agent.start_discovery(True, False)
        detect = SimpleNamespace()
        assert not printer.received, "discovery should only read the selected local profile"
        assert agent.bind_detect(addr, "secure", detect) == 0
        assert (detect.dev_id, detect.model_id, detect.connect_type, detect.bind_state) == (
            addr, "", "lan", "free")
        # The printer_model name never equals a vendor model_id (Creality-K1C on 2.5.x,
        # creality-creality-k1c on main), so reporting it would switch Send off.
        assert orca_blocks_send("Creality-K1C", "Creality K1C CFS-C")
        assert not orca_blocks_send("creality-creality-k1c", detect.model_id)
        assert not printer.received, "binding must not send a printer command"
        assert agent.bind_detect("http://ignored/upload/private", "secure", detect) == -1


CREALITY_PRESET = {"host_type": "crealityprint", "print_host": "http://printer.local/", "printhost_port": "8080",
                   "printer_model": "Creality K1C CFS-C", "printer_agent": "crealityprint"}


def cfs_setup(host):
    plugin = load_module(host)
    host.load_plugin()
    setup = host.capabilities[-1]()
    assert isinstance(setup, plugin.CrealityCfsSetup)
    assert setup.get_name() == "Set up CFS synchronization"
    setup.on_load()
    return setup


def test_registered_setup_assigns_only_the_agent_after_confirmation(tmp_path):
    host = FakeHost(language="ru", storage=tmp_path, presets=[("K1C", CREALITY_PRESET)])
    setup = cfs_setup(host)
    host.answer_message = lambda: "yes"
    result = setup.execute()
    assert result.status == "success" and "Сохрани профиль" in result.message
    assert len(host.dialogs) == 1
    text, title, buttons, icon = host.dialogs[0]
    assert "K1C" in text and "printer.local:8080" in text
    assert (title, buttons, icon) == ("Настроить синхронизацию CFS", "yes_no", "question")
    assert host.preset_changes == [("K1C", {"printer_agent": "creality-connect-cfs"})]
    assert host.module.host.preset_bundle().current_printer_preset().config_value("print_host") == CREALITY_PRESET["print_host"]
    assert list(tmp_path.iterdir()) == []
    assert not host.unknown


@pytest.mark.parametrize("settings", [
    {"host_type": "octoprint"}, {"print_host": "http://printer.local/upload"}, {"printhost_port": "65536"},
])
def test_setup_skips_a_preset_without_the_creality_print_host(settings):
    host = FakeHost(presets=[("K1C", {**CREALITY_PRESET, **settings})])
    result = cfs_setup(host).execute()
    assert result.status == "skipped" and "valid address" in result.message
    assert not host.dialogs and not host.preset_changes


def test_setup_already_assigned_does_not_ask_or_write():
    host = FakeHost(presets=[("K1C", {**CREALITY_PRESET, "printer_agent": "creality-connect-cfs"})])
    result = cfs_setup(host).execute()
    assert result.status == "skipped" and "already selected" in result.message
    assert not host.dialogs and not host.preset_changes


def test_setup_explains_manual_selection_when_the_host_has_no_preset_transaction():
    host = FakeHost(presets=[("K1C", CREALITY_PRESET)])
    setup = cfs_setup(host)
    del host.module.host.preset
    host.absent.add("orca.host.preset")
    result = setup.execute()
    assert result.status == "skipped" and "under Printer Agent" in result.message
    assert not host.dialogs and not host.preset_changes and not host.unknown


@pytest.mark.parametrize("changed", ["cancel", "other_preset", "changed_address"])
def test_cancel_or_a_changed_preset_after_the_dialog_does_not_write(changed):
    host = FakeHost(presets=[("K1C", CREALITY_PRESET), ("Spare", CREALITY_PRESET)])
    setup = cfs_setup(host)

    def answer():
        if changed == "cancel":
            return "no"
        if changed == "other_preset":
            host.current_printer_index = 1
        else:
            host.module.host.preset_bundle().current_printer_preset()._config["printhost_port"] = "8081"
        return "yes"

    host.answer_message = answer
    result = setup.execute()
    assert result.status == "skipped" and ("cancelled" if changed == "cancel" else "changed") in result.message
    assert not host.preset_changes


@pytest.mark.parametrize("reject", [False, True])
def test_setup_does_not_claim_a_write_the_host_did_not_apply(monkeypatch, reject):
    host = FakeHost(presets=[("K1C", CREALITY_PRESET)])
    setup = cfs_setup(host)
    host.answer_message = lambda: "yes"

    def commit(_):
        if reject:
            raise RuntimeError("the preset changed before commit")

    monkeypatch.setattr(_PresetTransaction, "commit", commit)
    result = setup.execute()
    assert result.status == "skipped" and "Could not confirm" in result.message
    assert not host.preset_changes


def test_native_temperatures_preserve_integer_creality_edit_readback():
    plugin = load_module(FakeHost())
    spool = {"id": 0, "type": "PLA", "vendor": "Generic", "name": "PLA", "rfid": "01001", "state": 1,
             "editStatus": 1, "color": "#112233", "minTemp": 190, "maxTemp": 350, "pressure": 0}
    status = {"state": 0, "boxsInfo": {"materialBoxs": [{"id": 1, "type": 0, "state": 1, "materials": [spool]}]}}
    edit = plugin.material_write_request({"boxId": 1, "id": 0, "color": "#445566"}, status)["params"]["modifyMaterial"]
    assert (edit["minTemp"], edit["maxTemp"]) == (190 + 1e-8, 350 + 1e-8)
    tray = plugin._native_tray(0, {**spool, **edit}, [])
    assert (tray["nozzle_temp_min"], tray["nozzle_temp_max"]) == ("190", "350")
    tray = plugin._native_tray(0, {**spool, "minTemp": 190.25, "maxTemp": float("inf")}, [])
    assert "nozzle_temp_min" not in tray and "nozzle_temp_max" not in tray
