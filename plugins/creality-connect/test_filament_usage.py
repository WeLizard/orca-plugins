import http.server
import threading
import urllib.parse

import pytest

import creality_connect_driver as driver
from fake_orca_host import FakeHost
from test_creality_connect import load_module, say, wait_for


NAME = "Test cube.gcode"
JOB = {"state": 1, "printFileName": NAME, "printId": "first", "printStartTime": 12345}
PLAN = {"mm": 6300, "grams": 21}
STATS = b"; filament used [mm] = 4800, 1500\r\n; filament used [g] = 15.00, 6.00\r\n"


@pytest.fixture
def printer_files():
    class Files(http.server.BaseHTTPRequestHandler):
        requests = []
        body = b"G1 X2\n" * 30000 + STATS
        behavior = "range"

        def log_message(self, *args):
            pass

        def do_GET(self):
            byte_range = self.headers["Range"]
            self.requests.append((self.path, byte_range))
            if self.behavior == "redirect":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            body = self.body
            if self.behavior == "range":
                start, end = byte_range.removeprefix("bytes=").split("-")
                if not start:
                    first, last = max(0, len(body) - int(end)), len(body) - 1
                else:
                    first, last = int(start), min(int(end), len(body) - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {first}-{last}/{len(body)}")
                body = body[first:last + 1]
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield Files, f"127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def test_reads_only_the_footer_for_a_normal_orca_print(printer_files):
    files, address = printer_files
    assert driver.read_filament_plan(address, driver.current_gcode_job(JOB)) == PLAN
    assert files.requests == [("/downloads/gcode/" + urllib.parse.quote(NAME), "bytes=-65536")]


def test_tries_a_bounded_header_when_the_footer_has_no_statistics(printer_files):
    files, address = printer_files
    files.body = STATS + b"G1 X2\n" * 30000
    assert driver.read_filament_plan(address, driver.current_gcode_job(JOB)) == PLAN
    assert [byte_range for _, byte_range in files.requests] == ["bytes=-65536", "bytes=0-65535"]


@pytest.mark.parametrize("behavior", ["redirect", "ignore"])
def test_does_not_follow_redirects_or_read_an_unbounded_body(printer_files, behavior):
    files, address = printer_files
    files.behavior = behavior
    assert driver.read_filament_plan(address, driver.current_gcode_job(JOB)) is None
    assert len(files.requests) == 1


def test_bridge_reads_the_printers_job_not_a_path_from_the_page(printer_files):
    files, address = printer_files
    plugin = load_module(FakeHost(language="en", presets=(), storage=None))
    screen = plugin.CrealityConnectScreen()
    screen.get_ui()
    screen._settings["address"] = address

    class Connected:
        host = "127.0.0.1"
        state = "online"
        status = dict(JOB, state=0)

        def running(self):
            return True

        def snapshot(self):
            return self.status

    screen._session = Connected()
    message = {
        "type": "read_filament_metadata", "tag": 0, "requestId": 8,
        "job": [NAME, None, "first", 12345], "path": "unrelated.gcode",
    }
    say(screen, message)
    assert not files.requests
    screen._session.status = JOB
    say(screen, dict(message, tag=1))
    say(screen, dict(message, job=[NAME, None, "old job", 12345]))
    say(screen, message)
    say(screen, dict(message, requestId=9))
    assert wait_for(lambda: bool(screen.posted))
    assert screen.posted == [{"type": "filament_metadata", "tag": 0, "requestId": 8, "plan": PLAN}]
    assert files.requests == [("/downloads/gcode/" + urllib.parse.quote(NAME), "bytes=-65536")]


@pytest.mark.parametrize("name", ["../private.gcode", "nested/../../private.gcode", "https://example.org/file.gcode"])
def test_ignores_unrelated_or_unsafe_job_paths(name):
    assert driver.current_gcode_job(dict(JOB, printFileName=name)) is None


def test_explicit_current_job_path_does_not_fall_back_to_its_base_name(printer_files):
    files, address = printer_files
    assert driver.current_gcode_job(dict(JOB, filePath=f"/different-volume/{NAME}")) is None
    job = driver.current_gcode_job(dict(JOB, filePath=f"/usr/data/printer_data/gcodes/subdir/{NAME}"))
    assert driver.read_filament_plan(address, job) == PLAN
    assert files.requests == [("/downloads/gcode/" + urllib.parse.quote(f"subdir/{NAME}", safe=""), "bytes=-65536")]
