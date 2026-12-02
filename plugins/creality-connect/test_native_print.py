"""Drive the registered Orca agent through the real native HTTP and LAN paths."""

import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from creality_emulator import EmulatedPrinter
from fake_orca_host import FakeHost, NativeMachineState
from test_creality_connect import load_module, wait_for
from test_native_orca import set_ports


@contextmanager
def native_agent(tmp_path, profile="k1c_cfs", *, printer_setup=None, language="en"):
    host = FakeHost(storage=tmp_path, language=language)
    plugin = load_module(host)
    host.load_plugin()
    agent_type = next(cap for cap in host.capabilities
                      if issubclass(cap, host.module.printer_agent.PrinterAgentBase))
    agent = agent_type()
    # Orca installs or loads the capability on a worker, then activates it
    # through start_discovery on the GUI thread before selecting the device.
    with ThreadPoolExecutor(max_workers=1) as loader:
        loader.submit(agent.on_load).result(timeout=10)
    reports, messages = [], []
    machine = NativeMachineState()

    def receive(dev, body):
        message = json.loads(body)
        messages.append((dev, message))
        machine.ingest(message)
        if "print" in message:
            reports.append((dev, message["print"]))

    agent.set_on_local_connect_fn(machine.connect)
    agent.set_on_local_message_fn(receive)
    assert agent.start_discovery(True, False)
    with EmulatedPrinter(profile) as printer:
        if printer_setup is not None:
            printer_setup(printer)
        address = "127.0.0.1:%d" % printer.http_port
        set_ports(plugin, tmp_path, address, printer.ws_port)
        agent.set_user_selected_machine(address)
        assert agent.connect_printer(SimpleNamespace(host="127.0.0.1", port=str(printer.http_port), dev_id=address)) == 0
        try:
            assert wait_for(lambda: reports and any(report["sdcard"] for _, report in reports))
            yield SimpleNamespace(host=host, plugin=plugin, printer=printer, agent=agent, address=address,
                                  reports=reports, messages=messages, machine=machine,
                                  params=host.module.printer_agent.JobParams)
            assert not host.unknown
            assert not host.invalid_thread_calls
        finally:
            agent.on_unload()


def make_3mf(tmp_path, tools=(1,), *, plate=2):
    filename = tmp_path / "two plates.3mf"
    metadata = "".join(f'<filament id="{tool}" type="PETG" color="#{tool:06X}" used_m="1.1" used_g="0.1"/>'
                       for tool in tools)
    other = '<filament id="2" used_m="1.0" used_g="0.1"/>'
    plates = {1: other, 2: other}
    plates[plate] = metadata
    slice_info = "<config>" + "".join(
        f'<plate><metadata key="index" value="{index}"/>{data}</plate>'
        for index, data in plates.items()
    ) + "</config>"
    with zipfile.ZipFile(filename, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("Metadata/plate_1.gcode", b"; first plate\nG28\n")
        archive.writestr("Metadata/plate_2.gcode", b"; second plate\nG91\n")
        archive.writestr("Metadata/slice_info.config", slice_info)
    return str(filename)


def job(ctx, filename, **overrides):
    fields = dict(dev_id=ctx.address, project_name="Selected plate.gcode.3mf", filename=filename,
                  plate_index=2, connection_type="lan", dev_ip="127.0.0.1")
    fields.update(overrides)
    return ctx.params(**fields)


def starts(printer):
    return [request["params"] for request in printer.received
            if set(request["params"]) & {"opGcodeFile", "colorMatch", "multiColorPrint"}]


def run(ctx, params, *, start=False, cancel=None):
    assert wait_for(ctx.machine.is_info_ready if start else ctx.machine.can_send)
    updates = []
    update = lambda *args: updates.append(args)
    if start:
        code = ctx.agent.start_local_print(params, update, cancel)
    else:
        code = ctx.agent.start_send_gcode_to_sdcard(params, update, cancel, None)
    return code, updates


def test_orca_dialog_defaults_accept_reported_display_firmware_and_empty_storage(tmp_path):
    filename = make_3mf(tmp_path)

    def setup(printer):
        printer.files.clear()
        printer.status["modelVersion"] = "printer hw ver:;printer sw ver:;DWIN hw ver:CR4SU;DWIN sw ver:V1.1.0.26.20251029S;"

    with native_agent(tmp_path, printer_setup=setup) as ctx:
        assert wait_for(ctx.machine.can_send)
        assert ctx.machine.module_vers == {
            "dwin": {"name": "dwin", "hw_ver": "CR4SU", "sw_ver": "V1.1.0.26.20251029S",
                     "product_name": ctx.printer.status["model"]},
        }
        ctx.machine.reset_info()
        assert not ctx.machine.is_info_ready()
        assert not ctx.machine.can_send()
        version_query = '{"info":{"command":"get_version","sequence_id":"71"}}'
        full_query = '{"pushing":{"command":"pushall","sequence_id":"72","version":1,"push_target":1}}'
        assert ctx.agent.send_message_to_printer(ctx.address, version_query, 0, 0) == 0
        assert ctx.agent.send_message(ctx.address, full_query, 0, 0) == 0
        assert wait_for(ctx.machine.can_send)
        assert any(message.get("info", {}).get("sequence_id") == "71" for _, message in ctx.messages)
        assert ctx.agent.send_message_to_printer("wrong device", version_query, 0, 0) == -1
        assert ctx.agent.send_message_to_printer(ctx.address, '{"print":{"command":"stop"}}', 0, 0) == -7010
        assert run(ctx, job(ctx, filename))[0] == 0
        ctx.printer.drop_clients()
        assert wait_for(lambda: any(report["support_send_to_sd"] is False and report["home_flag"] == 0
                                   for _, report in ctx.reports[-2:]))


def test_no_firmware_identity_is_invented_from_empty_version_fields(tmp_path):
    def setup(printer):
        printer.status["modelVersion"] = "printer hw ver:;printer sw ver:;DWIN hw ver:;DWIN sw ver:;"

    with native_agent(tmp_path, printer_setup=setup) as ctx:
        assert ctx.machine.is_info_ready(check_version=False)
        assert not ctx.machine.is_info_ready()
        assert not ctx.machine.can_send()
        assert ctx.machine.module_vers == {}


@pytest.mark.parametrize("profile", ["k1c_cfs", "k2_plus"])
def test_send_uploads_only_the_selected_plate_and_finishes_after_fresh_listing(tmp_path, profile):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path, profile) as ctx:
        assert ctx.agent.start_send_gcode_to_sdcard(
            ctx.params(dev_id=ctx.address, project_name="verify_job"), None, None, None) == 0
        result, updates = run(ctx, job(ctx, filename))
        assert result == 0
        assert updates[-1] == (6, 0, "0")
        assert any(entry[0] == 1 and entry[1] > 0 for entry in updates)
        assert all(entry[1] < 100 for entry in updates if entry[0] == 1)
        assert ctx.printer.uploads == {"Selected plate.gcode": b"; second plate\nG91\n"}
        assert not starts(ctx.printer)
        assert any(report["home_flag"] == 256 for _, report in ctx.reports)


def test_print_starts_the_reported_k1_path_once(tmp_path):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path) as ctx:
        assert wait_for(lambda: any(report.get("gcode_state") == "IDLE" for _, report in ctx.reports))
        result, updates = run(ctx, job(ctx, filename), start=True)
        assert result == 0
        path = ctx.printer.gcode_root + "/Selected plate.gcode"
        assert starts(ctx.printer) == [{"opGcodeFile": "printprt:" + path, "enableSelfTest": 0}]
        assert ctx.printer.status["printFileName"] == path
        assert updates[-1][0] == 6


def test_print_cfs_keeps_sparse_tools_and_physical_box_ids(tmp_path):
    filename = make_3mf(tmp_path, tools=(1, 5, 9))

    def sparse_boxes(printer):
        printer.boxes["materialBoxs"][1]["id"] = 3
        printer.boxes["materialBoxs"][2]["id"] = 4

    with native_agent(tmp_path, "k2_plus", printer_setup=sparse_boxes) as ctx:
        assert wait_for(lambda: any(report.get("ams", {}).get("ams_exist_bits") == "C" for _, report in ctx.reports))
        v1, details = [None] * 9, [None] * 9
        for tool, unit, slot, color in [(0, 2, 1, "101820FF"), (4, 3, 0, "2f6fdeFF"), (8, 3, 2, "f6d7e0FF")]:
            v1[tool] = {"ams_id": unit, "slot_id": slot}
            details[tool] = {"ams": unit * 4 + slot, "targetColor": color, "filamentType": "PETG",
                             "sourceColor": f"{tool + 1:06X}FF"}
        params = job(ctx, filename, task_use_ams=True, ams_mapping2=json.dumps(v1),
                     ams_mapping_info=json.dumps(details))
        assert run(ctx, params, start=True)[0] == 0
        mapping, command = starts(ctx.printer)
        match = mapping["colorMatch"]
        assert [(entry["id"], entry["boxId"], entry["materialId"], entry["type"], entry["color"])
                for entry in match["list"]] == [
            ("T1A", 3, 1, "PETG", "#000001"), ("T2A", 4, 0, "PETG", "#000005"),
            ("T3A", 4, 2, "PETG", "#000009"),
        ]
        assert command["multiColorPrint"]["gcode"] == match["path"]


def test_read_permission_requires_another_explicit_action(tmp_path, monkeypatch):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path, language="ru") as ctx:
        ctx.host.language = "en"
        assert ctx.agent.start_discovery(False, False)

        def denied(*_):
            raise PermissionError("hidden path")

        monkeypatch.setattr(ctx.plugin, "prepare_gcode", denied)
        with ThreadPoolExecutor(max_workers=1) as worker:
            result, updates = worker.submit(run, ctx, job(ctx, filename)).result(timeout=10)
        assert result == -5010
        assert updates[-1][0] == 7
        assert updates[-1][2] == ctx.plugin.ui_strings("ru")["native_job_permission"]
        assert "hidden path" not in updates[-1][2]
        assert not ctx.printer.uploads


@pytest.mark.parametrize("case", ["wrong_device", "cancel", "busy", "unknown"])
def test_rejected_job_does_not_upload_or_start(tmp_path, case):
    filename = make_3mf(tmp_path)

    def setup(printer):
        if case in ("busy", "unknown"):
            printer.status["state"] = 1 if case == "busy" else 99

    with native_agent(tmp_path, printer_setup=setup) as ctx:
        params = job(ctx, filename, dev_id="another" if case == "wrong_device" else ctx.address)
        result, _ = run(ctx, params, start=case in ("busy", "unknown"),
                        cancel=(lambda: True) if case == "cancel" else None)
        assert result < 0
        if case == "cancel":
            assert result == -18
        assert not ctx.printer.uploads
        assert not starts(ctx.printer)


def test_collision_uses_available_name_without_overwriting_existing_file(tmp_path):
    filename = make_3mf(tmp_path)

    def setup(printer):
        printer.files["SELECTED PLATE.gcode"] = 17
        printer.files["Selected plate-2.gcode"] = 27

    with native_agent(tmp_path, printer_setup=setup) as ctx:
        assert run(ctx, job(ctx, filename))[0] == 0
        assert ctx.printer.uploads == {"Selected plate-3.gcode": b"; second plate\nG91\n"}
        assert ctx.printer.files["SELECTED PLATE.gcode"] == 17
        assert ctx.printer.files["Selected plate-2.gcode"] == 27


@pytest.mark.parametrize("interrupt", ["cancel", "selection", "reconnect"])
def test_after_http_stale_job_never_starts(tmp_path, monkeypatch, interrupt):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path) as ctx:
        session = ctx.agent._session
        epoch = session.native_snapshot().epoch
        upload = ctx.plugin.upload_gcode
        cancelled = False

        def interrupted_upload(*args, **kwargs):
            nonlocal cancelled
            upload(*args, **kwargs)
            if interrupt == "cancel":
                cancelled = True
            elif interrupt == "selection":
                ctx.agent.set_user_selected_machine("different device")
                ctx.agent.set_user_selected_machine(ctx.address)
            else:
                ctx.printer.drop_clients()
                assert wait_for(lambda: session.native_snapshot().epoch > epoch)

        monkeypatch.setattr(ctx.plugin, "upload_gcode", interrupted_upload)
        result, _ = run(ctx, job(ctx, filename), start=True, cancel=lambda: cancelled)
        assert result == (-18 if interrupt == "cancel" else -4020)
        assert ctx.printer.uploads
        assert not starts(ctx.printer)


def test_changed_cfs_slot_prevents_both_cfs_commands(tmp_path, monkeypatch):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path) as ctx:
        assert wait_for(lambda: any(report.get("ams", {}).get("ams_exist_bits") == "1" for _, report in ctx.reports))
        upload = ctx.plugin.upload_gcode

        def moved_spool(*args, **kwargs):
            upload(*args, **kwargs)
            with ctx.printer._lock:
                ctx.printer.boxes["materialBoxs"][1]["materials"][1]["rfid"] = "different"

        monkeypatch.setattr(ctx.plugin, "upload_gcode", moved_spool)
        params = job(ctx, filename, task_use_ams=True, ams_mapping2='[{"ams_id":0,"slot_id":1}]',
                     ams_mapping_info='[{"ams":1,"targetColor":"BA552AFF","sourceColor":"000001FF","filamentType":"PETG"}]')
        code, updates = run(ctx, params, start=True)
        assert code == -4020
        assert updates[-1][2] == ctx.plugin.ui_strings("en")["native_job_cfs_changed"]
        assert ctx.printer.uploads
        assert not starts(ctx.printer)


def test_removed_box_does_not_map_old_dialog_choice_to_identical_spool(tmp_path):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path) as ctx:
        assert wait_for(lambda: any(report.get("ams", {}).get("ams_exist_bits") == "1" for _, report in ctx.reports))
        params = job(ctx, filename, task_use_ams=True, ams_mapping2='[{"ams_id":0,"slot_id":1}]',
                     ams_mapping_info='[{"ams":1,"targetColor":"BA552AFF","sourceColor":"000001FF","filamentType":"PETG"}]')
        with ctx.printer._lock:
            ctx.printer.boxes["materialBoxs"][1]["id"] = 3
        assert ctx.agent.fetch_filament_info(ctx.address, ctx.host.module.printer_agent.FilamentSyncMode.Subscription)
        assert wait_for(lambda: ctx.reports[-1][1].get("ams", {}).get("ams_exist_bits") == "4")
        code, updates = run(ctx, params, start=True)
        assert code == -4020
        assert updates[-1][2] == ctx.plugin.ui_strings("en")["native_job_cfs_mapping"]
        assert not ctx.printer.uploads
        assert not starts(ctx.printer)


@pytest.mark.parametrize("key,value", [("sourceColor", "FFFFFF"), ("filamentType", "ABS")])
def test_mapping_source_fields_must_match_the_selected_slice(tmp_path, key, value):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path) as ctx:
        assert wait_for(lambda: any(report.get("ams", {}).get("ams_exist_bits") == "1" for _, report in ctx.reports))
        detail = {"ams": 1, "targetColor": "BA552AFF", "sourceColor": "000001FF", "filamentType": "PETG"}
        detail[key] = value
        params = job(ctx, filename, task_use_ams=True, ams_mapping2='[{"ams_id":0,"slot_id":1}]',
                     ams_mapping_info=json.dumps([detail]))
        assert run(ctx, params, start=True)[0] == -4020
        assert not ctx.printer.uploads
        assert not starts(ctx.printer)


def test_successful_http_with_no_list_entry_does_not_start(tmp_path, monkeypatch):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path) as ctx:
        reply = ctx.printer._file_listing()
        monkeypatch.setattr(ctx.printer, "_file_listing", lambda: reply)
        monkeypatch.setattr(ctx.plugin, "_NATIVE_REPLY_TIMEOUT", 0.6)
        result, updates = run(ctx, job(ctx, filename), start=True)
        assert result == -4020
        assert updates[-1][2] == ctx.plugin.ui_strings("en")["native_job_upload_unconfirmed"]
        assert ctx.printer.uploads
        assert not starts(ctx.printer)


def test_lost_start_confirmation_does_not_retry_on_reconnect(tmp_path):
    filename = make_3mf(tmp_path)

    def setup(printer):
        printer.close_after_start = True

    with native_agent(tmp_path, printer_setup=setup) as ctx:
        assert wait_for(lambda: any(report.get("gcode_state") == "IDLE" for _, report in ctx.reports))
        session = ctx.agent._session
        epoch = session.native_snapshot().epoch
        result, updates = run(ctx, job(ctx, filename), start=True)
        assert result == -4030
        assert updates[-1][0] == 7
        assert wait_for(lambda: session.native_snapshot().epoch > epoch)
        assert ctx.agent._session is session
        assert len(starts(ctx.printer)) == 1
