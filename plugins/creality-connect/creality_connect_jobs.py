"""Read one Orca plate and send its G-code to Creality's local file endpoint."""

import http.client
import json
import os
import re
import socket
import stat
import struct
import threading
import time
import urllib.parse
import zipfile
import zlib


_NATIVE_JOB_SOURCE_LIMIT = 8 * 1024 ** 3
_NATIVE_JOB_GCODE_LIMIT = 2 * 1024 ** 3
_NATIVE_JOB_DIRECTORY_LIMIT = 16 * 1024 ** 2
_NATIVE_JOB_ENTRY_LIMIT = 4096
_NATIVE_JOB_CHUNK = 256 * 1024
_NATIVE_JOB_REPLY_LIMIT = 64 * 1024
_NATIVE_JOB_CANCEL_POLL = 0.1
_NATIVE_JOB_SLICE_INFO = "Metadata/slice_info.config"
_NATIVE_JOB_DOS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)", re.I)


class NativeJobError(Exception):
    def __init__(self, reason, detail=""):
        super().__init__(reason if not detail else f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def safe_gcode_basename(name):
    if not isinstance(name, str) or len(name) <= 6 or not name.lower().endswith(".gcode"):
        raise NativeJobError("bad_name")
    if (name != name.strip() or re.search(r'[\x00-\x1f\x7f"\\/:*?<>|]', name)
            or _NATIVE_JOB_DOS_DEVICE.fullmatch(name.split(".", 1)[0].rstrip())):
        raise NativeJobError("bad_name")
    try:
        if len(name.encode("utf-8")) > 220:
            raise NativeJobError("bad_name")
    except UnicodeError as error:
        raise NativeJobError("bad_name") from error
    return name


def _native_job_path(filename):
    try:
        path = os.fspath(filename)
    except TypeError as error:
        raise NativeJobError("bad_source") from error
    if (not isinstance(path, str) or not os.path.isabs(path)
            or path.replace("\\", "/").startswith("//") or re.search(r"[\x00-\x1f\x7f]", path)):
        raise NativeJobError("bad_source")
    drive, rest = os.path.splitdrive(path)
    if ((os.name == "nt" or drive) and not re.fullmatch(r"[A-Za-z]:", drive)) or ":" in rest:
        raise NativeJobError("bad_source")
    for part in re.split(r"[\\/]", rest):
        if _NATIVE_JOB_DOS_DEVICE.fullmatch(part.split(".", 1)[0].rstrip()):
            raise NativeJobError("bad_source")
        if part in (".", ".."):
            raise NativeJobError("bad_source")
    if os.path.splitext(path)[1].lower() not in (".3mf", ".gcode"):
        raise NativeJobError("bad_source")
    return path


def _native_job_open(path, flags):
    # Nonblocking open lets fstat reject a named pipe before reading from it.
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def _native_job_zip_directory(data, size):
    # EOCD and its comment are the final 22 + at most 65535 bytes. Include the
    # standard ZIP64 records immediately before it in the same bounded read.
    tail_at = max(0, size - (22 + 65535 + 20 + 56))
    data.seek(tail_at)
    tail = data.read(size - tail_at)
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or len(tail) - end < 22:
        raise NativeJobError("bad_archive")
    disk, directory_disk, here, count, length, offset, comment = struct.unpack_from("<4H2IH", tail, end + 4)
    if end + 22 + comment != len(tail) or disk or directory_disk or here != count:
        raise NativeJobError("bad_archive")
    boundary = tail_at + end
    if end >= 20 and tail[end - 20:end - 16] == b"PK\x06\x07":
        locator_disk, zip64_offset, disks = struct.unpack_from("<IQI", tail, end - 16)
        if locator_disk or disks != 1 or end < 76 or zip64_offset != boundary - 76:
            raise NativeJobError("bad_archive")
        sig, record_size, _, _, disk, directory_disk, here, count, length, offset = struct.unpack_from(
            "<4sQ2H2I4Q", tail, end - 76)
        if sig != b"PK\x06\x06" or record_size != 44 or disk or directory_disk or here != count:
            raise NativeJobError("bad_archive")
        boundary = zip64_offset
    if count > _NATIVE_JOB_ENTRY_LIMIT or length > _NATIVE_JOB_DIRECTORY_LIMIT:
        raise NativeJobError("source_too_large")
    if offset + length != boundary:
        raise NativeJobError("bad_archive")
    data.seek(offset)
    directory = data.read(length)
    if len(directory) != length:
        raise NativeJobError("bad_archive")
    cursor = 0
    actual_count = 0
    while cursor < length:
        actual_count += 1
        if actual_count > _NATIVE_JOB_ENTRY_LIMIT:
            raise NativeJobError("source_too_large")
        if cursor + 46 > length or directory[cursor:cursor + 4] != b"PK\x01\x02":
            raise NativeJobError("bad_archive")
        name, extra, comment_length = struct.unpack_from("<3H", directory, cursor + 28)
        cursor += 46 + name + extra + comment_length
    if cursor != length or actual_count != count:
        raise NativeJobError("bad_archive")
    return min(offset, tail_at), tail[:max(0, offset - tail_at)] + directory + tail[boundary - tail_at:]


class _NativeJobZipView:
    """Freeze the validated ZIP directory for the standard library's constructor."""

    def __init__(self, data, offset, directory):
        self.data = data
        self.offset = offset
        self.directory = directory

    def seek(self, offset, whence=os.SEEK_SET):
        return self.data.seek(offset, whence)

    def tell(self):
        return self.data.tell()

    def seekable(self):
        return True

    def read(self, length):
        if self.directory is None:
            return self.data.read(length)
        start = self.tell() - self.offset
        if length < 0 or start < 0 or start > len(self.directory):
            raise NativeJobError("bad_archive")
        result = self.directory[start:start + length]
        self.seek(len(result), os.SEEK_CUR)
        return result


class _NativeJobSource:
    def __init__(self, data, initial, size, name, archive=None, member=None):
        self._data = data
        self._initial = initial
        self._archive = archive
        self._member = member
        self.size = size
        self.suggested_name = name

    def _unchanged(self):
        current = os.fstat(self._data.fileno())
        if (current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
                self._initial.st_size, self._initial.st_mtime_ns, self._initial.st_ctime_ns):
            raise NativeJobError("source_changed")

    def iter_chunks(self):
        self._unchanged()
        consumed = 0
        if self._archive is None:
            self._data.seek(0)
            while consumed < self.size:
                chunk = self._data.read(min(_NATIVE_JOB_CHUNK, self.size - consumed))
                if not chunk:
                    raise NativeJobError("source_changed")
                consumed += len(chunk)
                yield chunk
        else:
            try:
                with self._archive.open(self._member) as plate:
                    while chunk := plate.read(_NATIVE_JOB_CHUNK):
                        consumed += len(chunk)
                        if consumed > self.size:
                            raise NativeJobError("bad_archive")
                        yield chunk
            except (zipfile.BadZipFile, RuntimeError, ValueError, EOFError, zlib.error) as error:
                raise NativeJobError("bad_archive") from error
            if consumed != self.size:
                raise NativeJobError("bad_archive")
        self._unchanged()

    def read_slice_info(self, max_bytes=1024 * 1024):
        if self._archive is None:
            return None
        if type(max_bytes) is not int or not 0 < max_bytes <= 1024 * 1024:
            raise NativeJobError("source_too_large")
        record = _native_job_member(self._archive, _NATIVE_JOB_SLICE_INFO, max_bytes)
        if record is None:
            return None
        self._unchanged()
        try:
            with self._archive.open(record) as metadata:
                contents = metadata.read(record.file_size + 1)
        except (zipfile.BadZipFile, RuntimeError, ValueError, EOFError, zlib.error) as error:
            raise NativeJobError("bad_archive") from error
        if len(contents) != record.file_size:
            raise NativeJobError("bad_archive")
        self._unchanged()
        return contents


def _native_job_member(archive, name, limit):
    found = [item for item in archive.infolist() if item.orig_filename == name or item.filename == name]
    if not found:
        return None
    if len(found) != 1:
        raise NativeJobError("bad_archive")
    item = found[0]
    kind = stat.S_IFMT(item.external_attr >> 16)
    if (item.orig_filename != name or item.filename != name or item.flag_bits & 1
            or kind not in (0, stat.S_IFREG) or item.file_size <= 0 or item.compress_size <= 0
            or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
        raise NativeJobError("bad_archive")
    # Incompressible DEFLATE can be slightly larger than its plain data.
    if item.file_size > limit or item.compress_size > limit + limit // 100 + 64:
        raise NativeJobError("source_too_large")
    return item


class _NativeJobReader:
    def __init__(self, filename, plate_index):
        self.filename = _native_job_path(filename)
        if type(plate_index) is not int or not 1 <= plate_index <= 2**31 - 1:
            raise NativeJobError("bad_plate")
        self.plate_index = plate_index
        self.data = None
        self.archive = None

    def __enter__(self):
        try:
            return self._read_source()
        except PermissionError:
            self.__exit__(None, None, None)
            raise
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError, EOFError, NotImplementedError) as error:
            self.__exit__(None, None, None)
            raise NativeJobError("bad_source" if self.data is None else "bad_archive") from error
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _read_source(self):
        if os.name == "nt":
            self.data = open(self.filename, "rb")
        else:
            self.data = open(self.filename, "rb", opener=_native_job_open)
        data = self.data
        initial = os.fstat(data.fileno())
        size = initial.st_size
        if not stat.S_ISREG(initial.st_mode) or size <= 0:
            raise NativeJobError("bad_source")
        if size > _NATIVE_JOB_SOURCE_LIMIT:
            raise NativeJobError("source_too_large")
        stem, extension = os.path.splitext(os.path.basename(self.filename))
        if extension.lower() == ".gcode":
            if self.plate_index != 1:
                raise NativeJobError("bad_plate")
            if size > _NATIVE_JOB_GCODE_LIMIT:
                raise NativeJobError("source_too_large")
            return _NativeJobSource(data, initial, size, safe_gcode_basename(stem + extension))

        offset, directory = _native_job_zip_directory(data, size)
        view = _NativeJobZipView(data, offset, directory)
        self.archive = archive = zipfile.ZipFile(view)
        view.directory = None
        member = _native_job_member(archive, f"Metadata/plate_{self.plate_index}.gcode", _NATIVE_JOB_GCODE_LIMIT)
        if member is None:
            raise NativeJobError("bad_plate")
        try:
            name = safe_gcode_basename(stem + ".gcode")
        except NativeJobError:
            name = f"plate_{self.plate_index}.gcode"
        return _NativeJobSource(data, initial, member.file_size, name, archive, member)

    def __exit__(self, *exc):
        try:
            if self.archive is not None:
                self.archive.close()
        finally:
            if self.data is not None:
                self.data.close()


def prepare_gcode(filename, plate_index):
    return _NativeJobReader(filename, plate_index)


def _native_job_peer_bytes(address):
    try:
        return socket.inet_pton(socket.AF_INET, address)
    except OSError:
        return socket.inet_pton(socket.AF_INET6, address)


def _native_job_upload_target(host, port, expected_peer):
    if (not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", host)
            or type(port) is not int or not 1 <= port <= 65535):
        raise NativeJobError("upload_failed")
    if expected_peer is not None:
        try:
            packed = _native_job_peer_bytes(expected_peer)
        except (OSError, TypeError, ValueError) as error:
            raise NativeJobError("peer_changed") from error
        # The live WebSocket has already selected the address. Use that address
        # directly while keeping the configured host in the HTTP Host header.
        family = socket.AF_INET if len(packed) == 4 else socket.AF_INET6
        if ":" in host or re.fullmatch(r"[0-9.]+", host):
            try:
                if _native_job_peer_bytes(host) != packed:
                    raise NativeJobError("peer_changed")
            except OSError as error:
                raise NativeJobError("peer_changed") from error
        return family, socket.IPPROTO_TCP, (expected_peer, port), packed
    family, _, protocol, _, address = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]
    return family, protocol, address, None


def _native_job_upload_result(response, check_active):
    check_active()
    if not 200 <= response.status < 300:
        raise NativeJobError("upload_rejected", str(response.status))
    if response.length is not None and response.length > _NATIVE_JOB_REPLY_LIMIT:
        raise NativeJobError("upload_rejected", "response_too_large")
    body = bytearray()
    while True:
        check_active()
        chunk = response.read1(min(8192, _NATIVE_JOB_REPLY_LIMIT + 1 - len(body)))
        if not chunk:
            break
        body.extend(chunk)
        if len(body) > _NATIVE_JOB_REPLY_LIMIT:
            raise NativeJobError("upload_rejected", "response_too_large")
    check_active()
    if response.length not in (None, 0):
        raise NativeJobError("upload_rejected", "incomplete_response")

    content = body.strip()
    if not content:
        return
    try:
        result = json.loads(content)
    except (ValueError, RecursionError):
        if (content[:1] in (b"{", b"[") or re.match(
            rb"(?:error|failed|failure|invalid|rejected|forbidden|false)(?:\b|:)", content, re.I
        )):
            raise NativeJobError("upload_rejected", "response_error")
        return
    if isinstance(result, str):
        result = {"status": result}
    if result is False or (isinstance(result, dict) and (
        result.get("success") is False or result.get("ok") is False or result.get("error")
        or ("code" in result and not _native_job_success_code(result["code"]))
        or (isinstance(result.get("status"), str)
            and result["status"].lower() in {"error", "failed", "failure", "rejected"})
    )):
        raise NativeJobError("upload_rejected", "response_error")


def _native_job_success_code(value):
    if isinstance(value, str) and re.fullmatch(r"0|2[0-9]{2}", value):
        return True
    return type(value) is int and (value == 0 or 200 <= value <= 299)


def upload_gcode(source, host, port, remote_name, *, check_active, progress=None, expected_peer=None,
                 timeout=5, deadline_seconds=1200):
    """Stream one file. A successful return describes the HTTP reply only.

    The socket watchdog also calls check_active. That callback must only read
    thread-safe cancellation and connection state. Progress stays on the caller.
    """
    name = safe_gcode_basename(remote_name)
    total = source.size
    if type(total) is not int or not 0 < total <= _NATIVE_JOB_GCODE_LIMIT:
        raise NativeJobError("source_too_large")
    deadline = time.monotonic() + deadline_seconds
    stop_watchdog = threading.Event()
    activity_lock = threading.Lock()
    interruption = None

    def active():
        nonlocal interruption
        with activity_lock:
            if interruption is not None:
                raise interruption
            try:
                check_active()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise NativeJobError("upload_timeout")
                return min(timeout, remaining)
            except Exception as error:
                interruption = error
                raise

    boundary = "CrealityConnect" + os.urandom(16).hex()
    prefix = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    suffix = f"\r\n--{boundary}--\r\n".encode("ascii")
    path = "/upload/" + urllib.parse.quote(name, safe="")
    connection = None
    transport = None
    watchdog = None
    try:
        active()
        family, protocol, address, peer = _native_job_upload_target(host, port, expected_peer)
        connection = http.client.HTTPConnection(host, port)
        connection.auto_open = 0
        transport = socket.socket(family, socket.SOCK_STREAM, protocol)
        transport.settimeout(active())
        transport.connect(address)
        if peer is not None and _native_job_peer_bytes(transport.getpeername()[0]) != peer:
            raise NativeJobError("peer_changed")
        connection.sock = transport

        def watch_transport():
            try:
                while not stop_watchdog.wait(min(_NATIVE_JOB_CANCEL_POLL, max(0, deadline - time.monotonic()))):
                    active()
            except Exception:
                # active() already retained the reason. Wake a blocking
                # socket write or HTTP parser, even when bytes keep arriving.
                try:
                    transport.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        transport.settimeout(active())
        worker = threading.Thread(target=watch_transport, name="creality-upload-watchdog", daemon=True)
        try:
            worker.start()
        except RuntimeError as error:
            raise NativeJobError("upload_failed") from error
        watchdog = worker
        connection.putrequest("POST", path, skip_accept_encoding=True)
        connection.putheader("Content-Type", "multipart/form-data; boundary=" + boundary)
        connection.putheader("Content-Length", str(len(prefix) + total + len(suffix)))
        connection.putheader("Connection", "close")
        connection.endheaders()

        def send(chunk):
            transport.settimeout(active())
            connection.send(chunk)

        send(prefix)
        sent = 0
        for chunk in source.iter_chunks():
            if not isinstance(chunk, bytes) or not 0 < len(chunk) <= _NATIVE_JOB_CHUNK or sent + len(chunk) > total:
                raise NativeJobError("source_changed")
            send(chunk)
            sent += len(chunk)
            if progress is not None:
                progress(sent, total)
        if sent != total:
            raise NativeJobError("source_changed")
        # Iteration has reached EOF, which also verifies the ZIP entry CRC.
        send(suffix)
        transport.settimeout(active())
        with connection.getresponse() as response:
            _native_job_upload_result(response, active)
    except PermissionError:
        raise
    except TimeoutError as error:
        active()
        raise NativeJobError("upload_timeout") from error
    except (OSError, http.client.HTTPException, IndexError) as error:
        active()  # Preserve an elapsed deadline or a cancellation during I/O.
        raise NativeJobError("upload_failed") from error
    finally:
        if watchdog is not None:
            stop_watchdog.set()
            # The Orca callback can hold a reference to the C++ job stack.
            watchdog.join()
        if connection is not None:
            connection.close()
        if transport is not None:
            transport.close()
    active()
