"""Creality Hi Combo against the emulator's Hi profile.

The profile follows a public report of a real Hi on firmware 1.1.0.60: the K2
family's wire format, the spool holder as box 0 with only id, editStatus and
rfid, one CFS as box 1, and slot writes that keep only float temperatures.
"""

import json

from creality_emulator import EmulatedPrinter
from test_creality_connect import FakeHost, load_module, say, wait_for
from test_native_print import job, make_3mf, native_agent, run, starts


def test_the_screen_reads_and_edits_the_hi_cfs(tmp_path, monkeypatch):
    host = FakeHost(storage=tmp_path)
    module = load_module(host)
    screen = host.load_plugin()
    with EmulatedPrinter("hi_combo") as printer:
        try:
            monkeypatch.setattr(module, "CC_WS_PORT", printer.ws_port)
            say(screen, {"type": "connect", "tag": 1, "address": f"127.0.0.1:{printer.http_port}"})
            assert wait_for(lambda: screen._session.state == "online")
            assert screen._session.snapshot()["model"] == "F018"
            say(screen, {"type": "request", "payload": {"method": "get", "params": {"boxsInfo": 1}}})
            assert wait_for(lambda: "boxsInfo" in screen._session.snapshot())

            edit = {"method": "set", "params": {"modifyMaterial": {"boxId": 1, "id": 3, "color": "#3287fa"}}}
            say(screen, {"type": "request", "tag": 1, "payload": edit})
            slot = printer.boxes["materialBoxs"][1]["materials"][3]
            # The Hi keeps the "#0rrggbb" form it reports.
            assert wait_for(lambda: slot["color"] == "#03287fa")
            written = printer.sent_requests("set")[-1]["params"]["modifyMaterial"]
            # A Hi stores whole-number temperatures as 0; only floats survive.
            assert type(written["minTemp"]) is float and type(written["maxTemp"]) is float
            assert (round(written["minTemp"]), round(written["maxTemp"])) == (190, 240)
            assert not [reply for reply in screen.posted if reply.get("type") == "rejected"]
        finally:
            screen.on_unload()


def test_orca_sees_one_cfs_and_the_spool_holder_of_a_hi(tmp_path):
    with native_agent(tmp_path, "hi_combo") as ctx:
        assert wait_for(lambda: any(report.get("ams", {}).get("ams_exist_bits") == "1" for _, report in ctx.reports))
        report = next(report for _, report in reversed(ctx.reports) if report.get("ams", {}).get("ams"))
        (unit,) = report["ams"]["ams"]
        assert unit["id"] == "0" and unit["display_name"] == "CFS 1"
        assert [tray["tray_color"] for tray in unit["tray"]] == ["F2F2F2FF", "1F6FD0FF", "00000000", "C0392BFF"]
        # Slot 3 is empty, so only slots 1, 2 and 4 count as loaded.
        assert report["ams"]["tray_exist_bits"] == "B"
        # The holder reports no material, so Orca shows an empty external spool.
        assert report["vt_tray"]["tray_type"] == ""


def test_send_uploads_to_the_hi(tmp_path):
    filename = make_3mf(tmp_path)
    with native_agent(tmp_path, "hi_combo") as ctx:
        assert ctx.agent.start_send_gcode_to_sdcard(
            ctx.params(dev_id=ctx.address, project_name="verify_job"), None, None, None) == 0
        result, updates = run(ctx, job(ctx, filename))
        assert result == 0 and updates[-1] == (6, 0, "0")
        assert ctx.printer.uploads == {"Selected plate.gcode": b"; second plate\nG91\n"}
        assert not starts(ctx.printer)


def test_print_through_the_hi_cfs_names_box_one(tmp_path):
    filename = make_3mf(tmp_path, tools=(1, 2))
    with native_agent(tmp_path, "hi_combo") as ctx:
        assert wait_for(lambda: any(report.get("ams", {}).get("ams_exist_bits") == "1" for _, report in ctx.reports))
        v1, details = [{}, {}], [{}, {}]
        for tool, slot, color in [(0, 1, "1f6fd0FF"), (1, 3, "c0392bFF")]:
            v1[tool] = {"ams_id": 0, "slot_id": slot}
            details[tool] = {"ams": slot, "targetColor": color, "filamentType": "PETG",
                             "sourceColor": f"{tool + 1:06X}FF"}
        params = job(ctx, filename, task_use_ams=True, ams_mapping2=json.dumps(v1),
                     ams_mapping_info=json.dumps(details))
        assert run(ctx, params, start=True)[0] == 0
        mapping, command = starts(ctx.printer)
        assert [(entry["boxId"], entry["materialId"]) for entry in mapping["colorMatch"]["list"]] == [(1, 1), (1, 3)]
        assert command["multiColorPrint"]["gcode"].startswith(ctx.printer.gcode_root + "/")
