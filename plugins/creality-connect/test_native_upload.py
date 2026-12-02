import contextlib
import http.server
import os
import queue
import socket
import struct
import threading
import time
import warnings
import zipfile

import pytest

import creality_connect_jobs as jobs


def make_3mf(path, entries, *, comment=b""):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Duplicate name")
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.comment = comment
            for name, data in entries:
                archive.writestr(name, data)
    return path


def test_reads_only_requested_plate_and_slice_metadata_from_one_open_file(tmp_path):
    chosen = (b"G1 X30 Y55\r\n" * 80000) + b"; tail"
    path = make_3mf(tmp_path / "A job.3mf", [
        ("Metadata/plate_1.gcode", b"G1 X1"),
        ("../../outside.gcode", b"not selected"),
        ("Metadata/plate_2.gcode", chosen),
        ("Metadata/slice_info.config", b"<config />"),
    ], comment=b"Orca plate fixture")
    with jobs.prepare_gcode(path, 2) as source:
        assert source.size == len(chosen)
        assert source.suggested_name == "A job.gcode"
        assert source.read_slice_info() == b"<config />"
        assert b"".join(source.iter_chunks()) == chosen
        assert b"".join(source.iter_chunks()) == chosen
        assert all(0 < len(chunk) <= jobs._NATIVE_JOB_CHUNK for chunk in source.iter_chunks())
    assert source._data.closed
    assert not (tmp_path / "outside.gcode").exists()


@pytest.mark.parametrize(("entries", "plate", "reason"), [
    ([("Metadata/plate_1.gcode", b"M105")], 2, "bad_plate"),
    ([("Metadata/plate_02.gcode", b"M105")], 2, "bad_plate"),
    ([("metadata/plate_2.gcode", b"M105")], 2, "bad_plate"),
    ([("Metadata/plate_2.gcode", b"")], 2, "bad_archive"),
    ([("Metadata/plate_2.gcode", b"M105"), ("Metadata/plate_2.gcode", b"M115")], 2, "bad_archive"),
])
def test_rejects_missing_ambiguous_and_empty_plates(tmp_path, entries, plate, reason):
    path = make_3mf(tmp_path / "part.3mf", entries)
    with pytest.raises(jobs.NativeJobError, match=reason):
        with jobs.prepare_gcode(path, plate):
            pytest.fail("archive must fail before upload")


def test_member_name_on_disk_must_be_exact(tmp_path):
    path = make_3mf(tmp_path / "part.3mf", [("Metadata/plate_2.gcode", b"M105")])
    path.write_bytes(path.read_bytes().replace(b"Metadata/plate_2.gcode", b"Metadata\\plate_2.gcode"))
    with pytest.raises(jobs.NativeJobError, match="bad_(plate|archive)"):
        with jobs.prepare_gcode(path, 2):
            pass


@pytest.mark.parametrize("raw", [
    "relative.gcode", "../part.3mf", "//server/share/part.gcode", r"\\server\share\part.gcode",
    r"\\?\C:\part.gcode", r"\\.\C:\part.gcode", "file:///printer.gcode",
])
def test_rejects_nonlocal_or_nonabsolute_sdk_paths(raw):
    with pytest.raises(jobs.NativeJobError, match="bad_source"):
        jobs.prepare_gcode(raw, 1)


def test_raw_gcode_plate_extension_and_source_permissions(tmp_path, monkeypatch):
    path = tmp_path / "part.GCODE"
    path.write_bytes(b"M105")
    with jobs.prepare_gcode(path, 1) as source:
        assert b"".join(source.iter_chunks()) == b"M105"
        assert source.read_slice_info() is None
    with pytest.raises(jobs.NativeJobError, match="bad_plate"):
        with jobs.prepare_gcode(path, 2):
            pass
    for special in (tmp_path / "part.gcode:stream.gcode", tmp_path / "CON.gcode", tmp_path / "part.txt"):
        with pytest.raises(jobs.NativeJobError, match="bad_source"):
            jobs.prepare_gcode(special, 1)

    def denied(*args, **kwargs):
        raise PermissionError("SDK permission")

    monkeypatch.setattr(jobs, "open", denied, raising=False)
    with pytest.raises(PermissionError, match="SDK permission"):
        with jobs.prepare_gcode(path, 1):
            pass


def test_rejects_special_files_and_raw_truncation(tmp_path):
    special = tmp_path / "directory.gcode"
    special.mkdir()
    with pytest.raises((PermissionError, jobs.NativeJobError)):
        with jobs.prepare_gcode(special, 1):
            pass
    raw = tmp_path / "file.gcode"
    raw.write_bytes(b"old G-code")
    with jobs.prepare_gcode(raw, 1) as source:
        raw.write_bytes(b"short")
        with pytest.raises(jobs.NativeJobError, match="source_changed"):
            list(source.iter_chunks())
    assert source._data.closed


def test_limits_precede_zipfile_constructor_and_selected_gcode_open(tmp_path, monkeypatch):
    path = make_3mf(tmp_path / "part.3mf", [("Metadata/plate_1.gcode", b"M105"), ("extra", b"x")])
    with monkeypatch.context() as rules:
        rules.setattr(jobs, "_NATIVE_JOB_DIRECTORY_LIMIT", 30)
        rules.setattr(jobs.zipfile, "ZipFile", lambda *args: pytest.fail("ZipFile must not read an oversized directory"))
        with pytest.raises(jobs.NativeJobError, match="source_too_large"):
            with jobs.prepare_gcode(path, 1):
                pass
    with monkeypatch.context() as rules:
        rules.setattr(jobs, "_NATIVE_JOB_ENTRY_LIMIT", 1)
        rules.setattr(jobs.zipfile, "ZipFile", lambda *args: pytest.fail("ZipFile must not load unbounded entries"))
        with pytest.raises(jobs.NativeJobError, match="source_too_large"):
            with jobs.prepare_gcode(path, 1):
                pass
        data = bytearray(path.read_bytes())
        eocd = data.rindex(b"PK\x05\x06")
        struct.pack_into("<HH", data, eocd + 8, 1, 1)
        path.write_bytes(data)
        with pytest.raises(jobs.NativeJobError, match="source_too_large"):
            with jobs.prepare_gcode(path, 1):
                pass
    path = make_3mf(path, [("Metadata/plate_1.gcode", b"M105")])
    monkeypatch.setattr(jobs, "_NATIVE_JOB_GCODE_LIMIT", 3)
    with pytest.raises(jobs.NativeJobError, match="source_too_large"):
        with jobs.prepare_gcode(path, 1):
            pass
    monkeypatch.setattr(jobs, "_NATIVE_JOB_SOURCE_LIMIT", 3)
    with pytest.raises(jobs.NativeJobError, match="source_too_large"):
        with jobs.prepare_gcode(path, 1):
            pass


def test_bounded_slice_info_rejects_duplicates_large_and_encrypted_members(tmp_path):
    plate = ("Metadata/plate_1.gcode", b"M105")
    metadata = ("Metadata/slice_info.config", b"<config />")
    path = make_3mf(tmp_path / "part.3mf", [plate, metadata, metadata])
    with jobs.prepare_gcode(path, 1) as source:
        with pytest.raises(jobs.NativeJobError, match="bad_archive"):
            source.read_slice_info()
    path = make_3mf(path, [plate, metadata])
    with jobs.prepare_gcode(path, 1) as source:
        with pytest.raises(jobs.NativeJobError, match="source_too_large"):
            source.read_slice_info(5)
    data = bytearray(path.read_bytes())
    second = data.rindex(b"PK\x01\x02")
    data[second + 8] |= 1
    path.write_bytes(data)
    with jobs.prepare_gcode(path, 1) as source:
        with pytest.raises(jobs.NativeJobError, match="bad_archive"):
            source.read_slice_info()


def test_reads_standard_zip64_with_bounded_directory(tmp_path):
    path = make_3mf(tmp_path / "zip64.3mf", [("Metadata/plate_1.gcode", b"M105")])
    data = path.read_bytes()
    offset = data.rindex(b"PK\x05\x06")
    _, _, _, count, directory_size, directory_offset, _ = struct.unpack_from("<4H2IH", data, offset + 4)
    record = struct.pack("<4sQ2H2I4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, count, count,
                         directory_size, directory_offset)
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, offset, 1)
    path.write_bytes(data[:offset] + record + locator + data[offset:])
    with jobs.prepare_gcode(path, 1) as source:
        assert b"".join(source.iter_chunks()) == b"M105"


@contextlib.contextmanager
def capture_upload(status=200, reply=b'{"code":200}', *, response_headers=None, delay=0, chunked=False, respond=None):
    received = queue.SimpleQueue()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.put((self.path, self.headers, body))
            if respond is not None:
                return respond(self.connection)
            if delay:
                time.sleep(delay)
            try:
                self.send_response(status)
                for name, value in (response_headers or {}).items():
                    self.send_header(name, value)
                if chunked:
                    self.send_header("Transfer-Encoding", "chunked")
                else:
                    self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                if chunked:
                    self.wfile.write(f"{len(reply):X}\r\n".encode("ascii") + reply + b"\r\n0\r\n\r\n")
                else:
                    self.wfile.write(reply)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield server.server_port, received
        finally:
            server.shutdown()
            thread.join()


def test_exact_multipart_path_host_bytes_progress_and_length(tmp_path):
    path = tmp_path / "sample.3mf"
    gcode = b"G1 X55\r\n\x00; test bytes"
    make_3mf(path, [("Metadata/plate_1.gcode", b"wrong"), ("Metadata/plate_2.gcode", gcode)])
    name = "Деталь #2.gcode"
    progress = []
    with capture_upload() as (port, received), jobs.prepare_gcode(path, 2) as source:
        assert jobs.upload_gcode(source, "printer.test", port, name, expected_peer="127.0.0.1",
                                 check_active=lambda: None, progress=lambda sent, total: progress.append((sent, total))) is None
        target, headers, body = received.get(timeout=2)
        assert received.empty()
    assert target == "/upload/%D0%94%D0%B5%D1%82%D0%B0%D0%BB%D1%8C%20%232.gcode"
    assert headers["Host"] == f"printer.test:{port}"
    assert int(headers["Content-Length"]) == len(body)
    marker = headers["Content-Type"].split("boundary=")[1].encode("ascii")
    assert body == (b"--" + marker + b'\r\nContent-Disposition: form-data; name="file"; filename="'
                    + name.encode("utf-8") + b'"\r\nContent-Type: application/octet-stream\r\n\r\n'
                    + gcode + b"\r\n--" + marker + b"--\r\n")
    assert progress == [(len(gcode), len(gcode))]


@pytest.mark.parametrize(("status", "body", "headers", "chunked", "detail"), [
    (403, b"", {}, False, "403"),
    (307, b"", {"Location": "http://127.0.0.1:3/another"}, False, "307"),
    (200, b'{"code":-1}', {}, False, "response_error"),
    (200, b'{"success":false}', {}, False, "response_error"),
    (200, b"Failed to save file", {}, False, "response_error"),
    pytest.param(200, b"x" * (64 * 1024 + 1), {}, False, "response_too_large", id="oversized-length"),
    pytest.param(200, b"x" * (64 * 1024 + 1), {}, True, "response_too_large", id="oversized-chunked"),
])
def test_rejection_redirect_and_response_limits(tmp_path, status, body, headers, chunked, detail):
    path = tmp_path / "part.gcode"
    path.write_bytes(b"M105")
    with capture_upload(status, body, response_headers=headers, chunked=chunked) as (port, received):
        with jobs.prepare_gcode(path, 1) as source:
            with pytest.raises(jobs.NativeJobError, match="upload_rejected") as failure:
                jobs.upload_gcode(source, "127.0.0.1", port, "part.gcode", check_active=lambda: None)
            assert failure.value.detail == detail
        assert source._data.closed
        assert received.get(timeout=2)[0] == "/upload/part.gcode"
        assert received.empty()


def test_deadline_closes_silent_response_and_peer_mismatch_sends_nothing(tmp_path):
    path = tmp_path / "part.gcode"
    path.write_bytes(b"M105")
    with capture_upload(delay=0.3) as (port, received), jobs.prepare_gcode(path, 1) as source:
        with pytest.raises(jobs.NativeJobError, match="peer_changed"):
            jobs.upload_gcode(source, "127.0.0.1", port, "part.gcode", expected_peer="127.0.0.2",
                             check_active=lambda: None)
        assert received.empty()
        with pytest.raises(jobs.NativeJobError, match="upload_timeout"):
            jobs.upload_gcode(source, "127.0.0.1", port, "part.gcode", check_active=lambda: None,
                             deadline_seconds=0.18)
        assert received.get(timeout=2)[0] == "/upload/part.gcode"


@pytest.mark.parametrize(("drip", "reason"), [(False, "cancelled"), (True, "stale")])
def test_cancel_waiting_for_response_interrupts_the_socket_and_preserves_reason(tmp_path, drip, reason):
    path = tmp_path / "part.gcode"
    path.write_bytes(b"M105")
    waiting = threading.Event()
    cancelled = threading.Event()
    peer_closed = threading.Event()
    watchdog_called = threading.Event()
    caller = threading.get_ident()

    def respond(transport):
        transport.settimeout(0.05)
        try:
            if drip:
                transport.sendall(b"HTTP/1.1 200 OK\r\nX-Drip: ")
            waiting.set()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                try:
                    if not transport.recv(1):
                        peer_closed.set()
                        return
                except TimeoutError:
                    if drip:
                        transport.sendall(b"x")
        except OSError:
            peer_closed.set()

    def cancel():
        if waiting.wait(2):
            # Let the client enter its blocking status-line/header receive.
            time.sleep(0.08)
            cancelled.set()

    def check():
        if threading.get_ident() != caller:
            watchdog_called.set()
        if cancelled.is_set():
            raise jobs.NativeJobError(reason)

    thread = threading.Thread(target=cancel, daemon=True)
    with capture_upload(respond=respond) as (port, received), jobs.prepare_gcode(path, 1) as source:
        thread.start()
        started = time.monotonic()
        try:
            with pytest.raises(jobs.NativeJobError, match=reason):
                jobs.upload_gcode(source, "127.0.0.1", port, "part.gcode", check_active=check,
                                 timeout=0.8, deadline_seconds=3)
            assert time.monotonic() - started < 0.55
            assert watchdog_called.is_set()
            assert peer_closed.wait(0.5)
            assert not any(thread.name == "creality-upload-watchdog" for thread in threading.enumerate())
            assert received.get(timeout=0.5)[0] == "/upload/part.gcode"
            assert received.empty()
        finally:
            thread.join()


def test_cancellation_partial_read_and_crc_failure_never_send_final_boundary(tmp_path):
    class Short:
        size = 10

        def iter_chunks(self):
            yield b"short"

    path = make_3mf(tmp_path / "bad.3mf", [("Metadata/plate_1.gcode", b"M105")])
    data = bytearray(path.read_bytes())
    central = data.rindex(b"PK\x01\x02")
    data[central + 16] ^= 0x01
    path.write_bytes(data)
    raw = tmp_path / "raw.gcode"
    raw.write_bytes(b"M105")

    with capture_upload() as (port, received):
        def upload(source, check_active=lambda: None, progress=None):
            jobs.upload_gcode(source, "127.0.0.1", port, "part.gcode",
                             check_active=check_active, progress=progress)

        with pytest.raises(jobs.NativeJobError, match="source_changed"):
            upload(Short())
        with jobs.prepare_gcode(path, 1) as source:
            with pytest.raises(jobs.NativeJobError, match="bad_archive"):
                upload(source)
        assert source._data.closed

        cancelled = threading.Event()

        def check():
            if cancelled.is_set():
                raise jobs.NativeJobError("cancelled")

        with jobs.prepare_gcode(raw, 1) as source:
            with pytest.raises(jobs.NativeJobError, match="cancelled"):
                upload(source, check, lambda sent, total: cancelled.set())
        for _ in range(3):
            _, headers, body = received.get(timeout=2)
            marker = headers["Content-Type"].split("boundary=")[1].encode("ascii")
            assert len(body) < int(headers["Content-Length"])
            assert not body.endswith(marker + b"--\r\n")


@pytest.mark.parametrize("filename", ["", ".gcode", "CON.gcode", "../part.gcode", 'part".gcode',
                                     "part\r\n.gcode", "part:bad.gcode", "x" * 220 + ".gcode"])
def test_remote_basename_rejects_nonfile_names(filename):
    with pytest.raises(jobs.NativeJobError, match="bad_name"):
        jobs.safe_gcode_basename(filename)
