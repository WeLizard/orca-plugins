"""Creality LAN channel for the Creality Connect plugin.

The stock firmware of the K1 and K2 families and of the newer Ender-3 models
talks over an unauthenticated WebSocket on port 9999. It sends its whole status
when a client connects, then only what changed, and it drops a client that does
not answer its heartbeat.

This module is the plugin's only path to that port. It does three things:

* opens the channel and reads its text messages (``PrinterChannel``);
* answers the heartbeat;
* checks every request before it is written (``checked_request``), so the page
  can ask the printer only for what the plugin offers.

What the status fields mean is decided in one place, ``creality_connect_ui/
protocol.js``, because the same page also runs without Python (see README).

Sources of the wire facts:

* OrcaSlicer/OrcaSlicer 808dd7df, ``src/slic3r/Utils/CrealityPrint.cpp`` and
  ``src/slic3r/GUI/PrintHostDialogs.cpp``: text frames only for the K1 family,
  the heartbeat answer, ``boxsInfo``, ``reqGcodeFile``, ``opGcodeFile`` and the
  pair that starts a print through the CFS, ``colorMatch`` and ``multiColorPrint``;
* 3dg1luk43/ha_creality_ws 58c00818 and DaviBe92/k2-websocket-re bc33fd2b:
  ``pause``, ``stop``, ``lightSw``, ``nozzleTempControl``, ``bedTempControl``.
  These five are not confirmed on a printer by this project.

Definitions only: no threads, no module state, no reference to OrcaSlicer.
``build_package.py`` merges this file into the single installable module.
"""

import base64
import collections
import hashlib
import http.client
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.parse

__all__ = [
    "CC_WS_PORT",
    "CC_HTTP_PORT",
    "CC_HEARTBEAT_REPLY",
    "CC_NOZZLE_LIMIT",
    "CC_BED_LIMIT",
    "ChannelError",
    "RequestRejected",
    "TimelapseDownloadError",
    "PrinterChannel",
    "printer_address",
    "address_text",
    "camera_answer",
    "CameraOfferRejected",
    "probe_connection",
    "current_gcode_job",
    "download_timelapse",
    "is_heartbeat",
    "read_filament_plan",
    "parse_message",
    "rfid_refresh_reply",
    "checked_request",
    "history_ids",
    "object_job",
    "normalize_excluded_objects",
    "print_control_job",
    "reset_print_identity",
    "checked_console",
    "ws_handshake_request",
    "ws_handshake_accepted",
    "ws_encode_frame",
    "ws_decode_frames",
]

CC_WS_PORT = 9999
CC_HTTP_PORT = 80
_CC_CAMERA_PORT = 8000
_CC_CAMERA_SDP_LIMIT = 65536
_CC_CAMERA_REPLY_LIMIT = 98304
_CC_CAMERA_TIMEOUT = 11
# The printer drops a client that does not answer its heartbeat with this text.
CC_HEARTBEAT_REPLY = "ok"
# Ceilings for a heating request when the printer has not reported its own.
CC_NOZZLE_LIMIT = 350
CC_BED_LIMIT = 130

_CC_WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_CC_MAX_TIMELAPSE_BYTES = 2 * 1024 * 1024 * 1024
_CC_MAX_TIMELAPSE_SECONDS = 20 * 60
_CC_MAX_MESSAGE_BYTES = 8 * 1024 * 1024
_CC_MAX_HANDSHAKE_BYTES = 16 * 1024
_CC_OPCODE_TEXT = 0x1
_CC_OPCODE_CLOSE = 0x8
_CC_OPCODE_PING = 0x9
_CC_OPCODE_PONG = 0xA
_CC_GET_KEYS = frozenset({"boxsInfo", "reqGcodeFile", "reqHistory", "reqElapseVideoList", "reqPrintObjects",
                          "reqMaterials"})
_CC_BUSY_STATES = (1, 5)
_CC_ACTIVE_STATES = _CC_BUSY_STATES + (9,)
# A print through the CFS names each filament of the file by its place: T1A, T1B, ...
_CC_MAX_FILAMENTS = 16
_CC_MAX_BOXES = 4
_CC_SLOTS_PER_BOX = 4
_CC_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
# The commands Creality Print's own device page sends over the local network
# (CrealityOfficial/CrealityPrint 9c930d8, resources/web/deviceMgr).
_CC_MOVE = re.compile(r"([XYZ])(-?)(\d{1,3}(?:\.\d)?) F(3000|600)")
_CC_MOVE_LIMIT = 100
_CC_FAN_SWITCHES = ("fan", "fanCase", "fanAuxiliary")
# The G-code console: one command a line, each with its letters and ranges. A range
# is (low, high, whole numbers only) or the name of a heater whose limit applies.
# protocol.js checks a line by the same rules before it is sent; both are tested
# against fixtures/console_commands.json.
_CC_CONSOLE_LINE_LIMIT = 96
_CC_CONSOLE_NUMBER = re.compile(r"-?\d{1,5}(?:\.\d{1,3})?")
_CC_MOVE_LETTERS = {"X": (-500, 500), "Y": (-500, 500), "Z": (-500, 500), "E": (-100, 100), "F": (1, 12000)}
_CC_CONSOLE_RULES = {
    "G0": {"params": _CC_MOVE_LETTERS, "one_of": "XYZE", "idle": True},
    "G1": {"params": _CC_MOVE_LETTERS, "one_of": "XYZE", "idle": True},
    "G28": {"flags": "XYZ", "idle": True},
    "G90": {"idle": True},
    "G91": {"idle": True},
    "M82": {"idle": True},
    "M83": {"idle": True},
    "M84": {"idle": True},
    "M18": {"idle": True},
    "M104": {"params": {"S": "nozzle", "T": (0, 0, True)}, "required": "S"},
    "M109": {"params": {"S": "nozzle", "T": (0, 0, True)}, "required": "S", "idle": True},
    "M140": {"params": {"S": "bed"}, "required": "S"},
    "M190": {"params": {"S": "bed"}, "required": "S", "idle": True},
    "M106": {"params": {"P": (0, 2, True), "S": (0, 255)}, "required": "S"},
    "M107": {"params": {"P": (0, 2, True)}},
    "M220": {"params": {"S": (10, 300)}, "required": "S"},
    "M221": {"params": {"S": (50, 150)}, "required": "S"},
}
_CC_SPEED_RANGE = (10, 300)
_CC_MATERIAL = re.compile(r"[^\x00-\x1f\x7f\"\\]{0,40}")
# A file the printer lists: an absolute path under its G-code folder.
_CC_GCODE_PATH = re.compile(r"/[^\x00-\x1f\x7f\"\\]{1,480}\.gcode", re.IGNORECASE)


class ChannelError(Exception):
    """The channel could not be opened or was lost; ``code`` says why."""

    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail) if detail else code)
        self.code = code


class RequestRejected(ValueError):
    """A request the plugin does not send; ``code`` names the rule it broke."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def printer_address(value):
    """Return ``(host, upload_port)`` from what a person or OrcaSlicer wrote, or ``None``.

    OrcaSlicer keeps ``print_host`` as ``192.168.1.20``, ``http://192.168.1.20/``
    or a name. A port written there is where OrcaSlicer uploads files, so the
    page uploads there too; the channel's port is fixed. Anything that is not a
    plain host is refused.
    """
    raw = str(value or "").strip()
    if not raw or len(raw) > 300 or any(ch in raw for ch in "\\\r\n\t ?#@\"'<>"):
        return None
    try:
        parsed = urllib.parse.urlsplit(raw if "://" in raw else "//" + raw)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in {"", "http", "https"} or parsed.path not in {"", "/"}:
        return None
    host = host.strip().rstrip(".")
    if not host or len(host) > 253 or port == 0:
        return None
    if ":" in host:
        # An IPv6 literal: hex digits, colons and dots.
        if not re.fullmatch(r"[0-9a-f:.]+", host):
            return None
    elif not re.fullmatch(r"[a-z0-9]([a-z0-9._-]*[a-z0-9])?", host):
        return None
    return host, port or CC_HTTP_PORT


def address_text(address):
    """``(host, upload_port)`` the way a person writes it."""
    host, port = address
    name = "[%s]" % host if ":" in host else host
    return name if port == CC_HTTP_PORT else "%s:%d" % (name, port)


def may_reach(host):
    """Ask OrcaSlicer whether the plugin may reach this printer, and wait for the answer.

    OrcaSlicer judges a network call against the plugin's saved grants and asks the
    person about a new host. Called on OrcaSlicer's UI thread, its prompt opens at once
    and the call waits for Yes or No; on any other thread the call is refused straight
    away and the prompt is queued, and every retry after a No asks again. This raises
    the same check the connection will raise, for the same host, without a lookup and
    without waiting on the network. False means the person refused.
    """
    try:
        socket.getaddrinfo(host, None, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)
    except PermissionError:
        return False
    except (OSError, UnicodeError, ValueError):
        pass
    return True


def open_tcp(host, port, timeout):
    """Open a TCP connection to the printer by the name the person gave it.

    OrcaSlicer checks ``http.client`` connections against the host name and covers the
    address lookup and connect inside them, so one Yes for a name such as
    ``k2plus.local`` also covers its address. A bare socket would be checked against the
    resolved IP address and could ask a second time.
    """
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.connect()
        sock, connection.sock = connection.sock, None
    finally:
        connection.close()
    return sock


def probe_connection(host, http_port, options, connected_port=None):
    """Check the configured services of this printer in parallel, on request."""
    results = {}

    def check_http(port, path, expected):
        connection = http.client.HTTPConnection(host, port, timeout=1.5)
        watchdog = None
        try:
            connection.connect()
            transport = connection.sock

            def interrupt():
                try:
                    transport.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            watchdog = threading.Timer(1.5, interrupt)
            watchdog.daemon = True
            watchdog.start()
            connection.request("GET", path, headers={"Connection": "close"})
            with connection.getresponse() as reply:
                if reply.status != 200:
                    return reply.status
                if expected is None:
                    return "reachable"
                data = json.loads(reply.read(8193))
                if isinstance(data, dict) and isinstance(data.get("result"), dict):
                    data = data["result"]
                return "ok" if isinstance(data, dict) and expected in data else "unknown"
        finally:
            if watchdog is not None:
                watchdog.cancel()
            connection.close()

    def websocket():
        port = options["wsPort"]
        if port == connected_port:
            return "ok"
        channel = PrinterChannel(host, port, connect_timeout=1.5)
        try:
            channel.open()
            return "ok"
        finally:
            channel.close()

    def mjpeg():
        with open_tcp(host, options["mjpegPort"], 1.5):
            return "reachable"

    def run(name, check):
        try:
            results[name] = check()
        except (ChannelError, OSError, RuntimeError, ValueError, http.client.HTTPException):
            results[name] = "unreachable"

    checks = {
        "ws": websocket,
        "http": lambda: check_http(http_port, "/info", "model"),
        "webrtc": lambda: check_http(options["webrtcPort"], "/", None),
        "mjpeg": mjpeg,
        "moonraker": lambda: check_http(options["moonrakerPort"], "/server/info", "klippy_connected"),
    }
    threads = []
    for name, check in checks.items():
        thread = threading.Thread(target=run, args=(name, check), daemon=True)
        try:
            thread.start()
        except (PermissionError, RuntimeError):
            results[name] = "unreachable"
        else:
            threads.append(thread)
    deadline = time.monotonic() + 2.5
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return {name: results.get(name, "unreachable") for name in checks}


class CameraOfferRejected(ValueError):
    """The signaling server replied, but did not return a usable SDP answer."""


def _camera_private_ipv4(address):
    try:
        octets = socket.inet_pton(socket.AF_INET, address)
    except (OSError, TypeError):
        return False
    return octets[0] == 10 or octets[:2] == b"\xc0\xa8" or (octets[0] == 172 and 16 <= octets[1] <= 31)


def _camera_routed_offer(sdp, transport):
    """Adapt one unambiguous browser host candidate to the existing HTTP route."""
    if transport.family != socket.AF_INET:
        return None
    candidates = list(re.finditer(r"(?m)^a=candidate:[^\r\n]*", sdp))
    video = sdp.find("\nm=video ")
    if video < 0 or len(candidates) != 1 or candidates[0].start() < video:
        return None
    line = candidates[0]
    candidate = re.fullmatch(
        r"a=candidate:[A-Za-z0-9+/]{1,32}[ \t]+1[ \t]+(?i:udp)[ \t]+[0-9]{1,10}[ \t]+"
        r"(?P<host>[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\.local)[ \t]+"
        r"(?P<port>[0-9]{1,5})[ \t]+typ[ \t]+host(?:[ \t]+[\t -~]*)?",
        line[0],
    )
    if candidate is None or not 1 <= int(candidate["port"]) <= 65535:
        return None
    try:
        local, peer = transport.getsockname()[0], transport.getpeername()[0]
    except (OSError, IndexError, TypeError):
        return None
    if not _camera_private_ipv4(local) or not _camera_private_ipv4(peer):
        return None
    start, end = candidate.span("host")
    return sdp[:line.start() + start] + local + sdp[line.start() + end:]


def camera_answer(host, offer_sdp, port=None, *, route_candidate=False, cancel_event=None):
    """Exchange one video-only offer and report whether the route can adapt it."""
    def video_sdp(value):
        if not isinstance(value, str) or not 0 < len(value) <= _CC_CAMERA_SDP_LIMIT or not value.isascii():
            return False
        lines = value.splitlines()
        media = [line for line in lines if line.startswith("m=")]
        return lines[0] == "v=0" and len(media) == 1 and media[0].startswith("m=video ")

    if not video_sdp(offer_sdp) or (cancel_event is not None and cancel_event.is_set()):
        raise ValueError("invalid camera offer")
    connection = http.client.HTTPConnection(host, _CC_CAMERA_PORT if port is None else port,
                                            timeout=6 if cancel_event is None else 2)
    deadline = time.monotonic() + _CC_CAMERA_TIMEOUT
    watchdog = None
    complete = threading.Event()
    try:
        connection.connect()
        if cancel_event is not None and cancel_event.is_set():
            raise ValueError("camera exchange cancelled")
        # HTTPConnection drops its socket reference as soon as a closing HTTP
        # response begins. Keep the live socket so the deadline covers headers
        # and body even when the server drips bytes inside the read timeout.
        transport = connection.sock
        if cancel_event is not None:
            transport.settimeout(6)
        if time.monotonic() >= deadline:
            raise ValueError("camera connection timed out")
        routed = _camera_routed_offer(offer_sdp, transport)
        result = {"canRouteCandidate": routed is not None, "routeCandidateApplied": False}
        if route_candidate and routed is None:
            return dict(result, routeCandidateSkipped=True)
        if route_candidate:
            offer_sdp = routed
            result["routeCandidateApplied"] = True
        offer = json.dumps({"type": "offer", "sdp": offer_sdp}, separators=(",", ":")).encode("ascii")
        def interrupt():
            try:
                transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        def watch():
            while not complete.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (cancel_event is not None and cancel_event.is_set()):
                    interrupt()
                    return
                complete.wait(remaining if cancel_event is None else min(remaining, 0.05))

        watchdog = threading.Thread(target=watch, daemon=True, name="creality-camera-deadline")
        watchdog.start()
        # The firmware viewer uses this unconventional MIME type. Sending it from
        # Python also works on devices that omit cross-origin response headers.
        connection.request("POST", "/call/webrtc_local", base64.b64encode(offer),
                           {"Content-Type": "plain/text", "Connection": "close"})
        with connection.getresponse() as reply:
            if reply.status != 200 or (reply.length is not None and reply.length > _CC_CAMERA_REPLY_LIMIT):
                raise CameraOfferRejected("invalid camera response")
            body = bytearray()
            while time.monotonic() < deadline:
                chunk = reply.read1(min(8192, _CC_CAMERA_REPLY_LIMIT + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > _CC_CAMERA_REPLY_LIMIT:
                    raise CameraOfferRejected("camera response too large")
            else:
                raise ValueError("camera response timed out")
            if reply.length not in (None, 0):
                raise CameraOfferRejected("incomplete camera response")
            body = body.strip()
            try:
                if not body.startswith(b"{"):
                    body = base64.b64decode(body, validate=True)
                answer = json.loads(body)
            except ValueError as error:
                raise CameraOfferRejected("invalid camera answer") from error
            if not isinstance(answer, dict) or answer.get("type") != "answer" or not video_sdp(answer.get("sdp")):
                raise CameraOfferRejected("invalid camera answer")
            return dict(result, sdp=answer["sdp"])
    except CameraOfferRejected as error:
        if time.monotonic() >= deadline:
            raise ValueError("camera response timed out") from error
        raise
    except (http.client.HTTPException, RuntimeError, OSError) as error:
        raise ValueError("camera connection failed") from error
    finally:
        complete.set()
        connection.close()
        if watchdog is not None and watchdog.ident is not None:
            watchdog.join()


class TimelapseDownloadError(ValueError):
    """A requested printer video could not be saved safely."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


_CC_GCODE_EDGE_BYTES = 64 * 1024
_CC_GCODE_READ_SECONDS = 8


def current_gcode_job(status):
    """Identify the current print and the relative name used by Creality's file endpoint."""
    state = status.get("state")
    if isinstance(state, bool) or state not in (1, 2, 3, 4, 5, "1", "2", "3", "4", "5"):
        return None
    name = status.get("printFileName")
    if not isinstance(name, str) or not name or len(name) > 480:
        return None
    path = status.get("filePath")
    if "/" not in name and isinstance(path, str) and "/" in path and path.rsplit("/", 1)[-1] == name:
        name = path
    if name.startswith("/"):
        if "/printer_data/gcodes/" not in name:
            return None
        name = name.split("/printer_data/gcodes/", 1)[1]
    if (not re.fullmatch(r'[^\\:\x00-\x1f\x7f]{1,480}\.gcode', name, re.IGNORECASE)
            or any(part in {"", ".", ".."} for part in name.split("/"))):
        return None
    return (name, status.get("printId"), status.get("printStartTime"))


def _filament_stats(data):
    def total(label):
        matches = re.findall(rb"^;[ \t]*" + re.escape(label) + rb"[ \t]*=[ \t]*([^\r\n]*)", data, re.MULTILINE)
        if not matches or len(matches[-1]) > 1024:
            return None
        parts = [part.strip() for part in matches[-1].split(b",")]
        if len(parts) > 64 or any(not re.fullmatch(rb"\d+(?:\.\d+)?", part) for part in parts):
            return None
        amount = sum(float(part) for part in parts)
        return amount if 0 < amount <= 1e9 else None

    mm = total(b"filament used [mm]")
    grams = total(b"total filament used [g]") or total(b"filament used [g]")
    return {"mm": mm, "grams": grams} if mm is not None and grams is not None else None


def _read_gcode_edge(host, port, path, tail, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return b"", False
    connection = http.client.HTTPConnection(host, port, timeout=min(remaining, 3))
    watchdog = None
    limit = _CC_GCODE_EDGE_BYTES
    try:
        connection.connect()
        transport = connection.sock

        def interrupt():
            try:
                transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        watchdog = threading.Timer(max(0, deadline - time.monotonic()), interrupt)
        watchdog.daemon = True
        watchdog.start()
        byte_range = "-%d" % limit if tail else "0-%d" % (limit - 1)
        connection.request("GET", path, headers={"Range": "bytes=" + byte_range, "Connection": "close"})
        with connection.getresponse() as reply:
            if reply.status not in (200, 206):
                return b"", False
            # A printer ignoring Range sends the file from the start. Keep only a
            # bounded prefix, then close the stream rather than fetching the full file.
            if reply.status == 206:
                match = re.fullmatch(r"bytes (\d{1,12})-(\d{1,12})/(\d{1,12})", reply.getheader("Content-Range", ""))
                if not match:
                    return b"", False
                start, end, size = map(int, match.groups())
                expected = (max(0, size - limit), size - 1) if tail else (0, min(size, limit) - 1)
                if not 0 <= start <= end < size or (start, end) != expected:
                    return b"", False
                limit = end - start + 1
            data = reply.read(limit)
            if reply.status == 206 and len(data) != limit:
                return b"", False
            if reply.status == 200 and len(data) == limit and reply.length != 0:
                # The last line can be incomplete when only the prefix is read.
                data = data[:data.rfind(b"\n") + 1]
            return data, tail and reply.status == 206 and start > 0
    except (OSError, http.client.HTTPException):
        return b"", False
    finally:
        if watchdog is not None:
            watchdog.cancel()
        connection.close()


def read_filament_plan(address, job):
    """Read Orca's consumption comments from at most two edges of the active G-code."""
    target = printer_address(address)
    if target is None or job is None:
        return None
    host, port = target
    path = "/downloads/gcode/" + urllib.parse.quote(job[0], safe="")
    deadline = time.monotonic() + _CC_GCODE_READ_SECONDS
    data, partial_tail = _read_gcode_edge(host, port, path, True, deadline)
    if partial_tail:
        # This byte range may start inside a comment or a G-code instruction.
        data = data[data.find(b"\n") + 1:] if b"\n" in data else b""
    plan = _filament_stats(data)
    if plan is None and partial_tail:
        data, _ = _read_gcode_edge(host, port, path, False, deadline)
        plan = _filament_stats(data)
    return plan


def _timelapse_video_path(value):
    """Validate the relative video path returned by the selected printer."""
    if not isinstance(value, str) or not value or len(value) > 300:
        raise TimelapseDownloadError("bad_video_path")
    path = value.replace("\\", "/")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in path):
        raise TimelapseDownloadError("bad_video_path")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise TimelapseDownloadError("bad_video_path")
    return path


def _timelapse_filename(video_path, display_name):
    """Make a bounded portable MP4 name, then add a collision-resistant suffix."""
    source_name = video_path.rsplit("/", 1)[-1]
    stem = source_name.rsplit(".", 1)[0] if "." in source_name else str(display_name or "timelapse")
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", stem).strip(" .")[:80]
    if not stem:
        stem = "timelapse"
    if stem.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?:COM|LPT)[1-9]", stem.upper()):
        stem = "_" + stem
    return "%s-%s.mp4" % (stem, os.urandom(6).hex())


def download_timelapse(address, video_path, display_name, storage_root, cancel_event, is_current):
    """Stream one selected printer video into the plugin's private storage.

    The callback stops transfers when the page leaves the connection that began
    them. A response is limited to 2 GiB and 20 minutes, and redirects are refused.
    """
    parsed_address = printer_address(address)
    if parsed_address is None:
        raise TimelapseDownloadError("bad_address")
    host, port = parsed_address
    relative_path = _timelapse_video_path(video_path)
    output_dir = os.path.join(os.fspath(storage_root), "timelapses")
    filename = _timelapse_filename(relative_path, display_name)
    output_path = os.path.join(output_dir, filename)
    part_path = output_path + ".part"
    request_path = "/downloads/video/" + urllib.parse.quote(relative_path, safe="")
    connection = http.client.HTTPConnection(host, port, timeout=10)
    deadline = time.monotonic() + _CC_MAX_TIMELAPSE_SECONDS
    maximum_bytes = _CC_MAX_TIMELAPSE_BYTES
    written = 0
    created_part = False

    def check_active():
        if cancel_event.is_set() or not is_current():
            raise TimelapseDownloadError("cancelled")
        if time.monotonic() >= deadline:
            raise TimelapseDownloadError("timeout")

    try:
        check_active()
        connection.request("GET", request_path, headers={"Accept": "video/mp4", "Connection": "close"})
        response = connection.getresponse()
        try:
            if response.status != 200:
                raise TimelapseDownloadError("http_status")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type and content_type not in {"video/mp4", "application/octet-stream"}:
                raise TimelapseDownloadError("not_video")
            declared_size = response.getheader("Content-Length")
            expected_size = None
            if declared_size:
                try:
                    expected_size = int(declared_size)
                except ValueError as error:
                    raise TimelapseDownloadError("bad_length") from error
                if expected_size < 0:
                    raise TimelapseDownloadError("bad_length")
                if expected_size > maximum_bytes:
                    raise TimelapseDownloadError("too_large")
            check_active()
            os.makedirs(output_dir, exist_ok=True)
            with open(part_path, "xb") as target:
                created_part = True
                while True:
                    check_active()
                    chunk = response.read1(64 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > maximum_bytes:
                        raise TimelapseDownloadError("too_large")
                    target.write(chunk)
            if expected_size is not None and written != expected_size:
                raise TimelapseDownloadError("truncated_video")
            if written == 0:
                raise TimelapseDownloadError("empty_video")
        finally:
            response.close()
        check_active()
        os.replace(part_path, output_path)
        created_part = False
        return output_path
    except TimelapseDownloadError:
        raise
    except http.client.IncompleteRead as error:
        raise TimelapseDownloadError("truncated_video") from error
    except Exception as error:
        raise TimelapseDownloadError("download_failed") from error
    finally:
        if created_part:
            try:
                os.remove(part_path)
            except OSError:
                pass
        connection.close()


def _cc_host_header(host, port):
    return "%s:%d" % ("[%s]" % host if ":" in host else host, port)


def ws_handshake_request(host, port, key_bytes):
    """The opening request of the channel; ``key_bytes`` is 16 random bytes."""
    return (
        "GET / HTTP/1.1\r\n"
        "Host: %s\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n"
    ) % (_cc_host_header(host, port), base64.b64encode(key_bytes).decode("ascii"))


def ws_handshake_accepted(response_head, key_bytes):
    """Whether the printer's answer to the opening request accepts this client."""
    try:
        lines = response_head.decode("iso-8859-1").split("\r\n")
    except AttributeError:
        return False
    status = lines[0].split(" ")
    if len(status) < 2 or status[1] != "101":
        return False
    expected = base64.b64encode(
        hashlib.sha1(base64.b64encode(key_bytes) + _CC_WS_GUID).digest()
    ).decode("ascii")
    for line in lines[1:]:
        name, separator, value = line.partition(":")
        if separator and name.strip().lower() == "sec-websocket-accept":
            return value.strip() == expected
    return False


def ws_encode_frame(payload, mask_bytes, opcode=_CC_OPCODE_TEXT):
    """One masked client frame. The K1 family reads text frames only."""
    data = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
    size = len(data)
    if size < 126:
        head = struct.pack("!BB", 0x80 | opcode, 0x80 | size)
    elif size < 65536:
        head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, size)
    else:
        head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, size)
    mask = bytes(mask_bytes[:4])
    return head + mask + bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))


def ws_decode_frames(buffer):
    """Split received bytes into whole frames: ``([(final, opcode, payload)], rest)``.

    Raises ``ChannelError("too_large")`` for a frame no status message can fill.
    """
    frames = []
    offset = 0
    available = len(buffer)
    while available - offset >= 2:
        first, second = buffer[offset], buffer[offset + 1]
        size = second & 0x7F
        head = 2
        if size == 126:
            if available - offset < 4:
                break
            size = struct.unpack_from("!H", buffer, offset + 2)[0]
            head = 4
        elif size == 127:
            if available - offset < 10:
                break
            size = struct.unpack_from("!Q", buffer, offset + 2)[0]
            head = 10
        if size > _CC_MAX_MESSAGE_BYTES:
            raise ChannelError("too_large")
        masked = bool(second & 0x80)
        if masked:
            head += 4
        if available - offset < head + size:
            break
        payload = bytes(buffer[offset + head:offset + head + size])
        if masked:
            mask = buffer[offset + head - 4:offset + head]
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        frames.append((bool(first & 0x80), first & 0x0F, payload))
        offset += head + size
    return frames, bytes(buffer[offset:])


def parse_message(text):
    """One received text as a status object, or ``None`` for anything else."""
    try:
        message = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        # RecursionError: a message nested deeper than any status is.
        return None
    return message if isinstance(message, dict) else None


def is_heartbeat(message):
    return isinstance(message, dict) and message.get("ModeCode") == "heart_beat"


def rfid_refresh_reply(message):
    """Decode the LAN RFID reply, whose code has no documented success semantics."""
    result = message.get("result") if message.get("cmd") == "refreshBox" else None
    return _cc_int(result.get("code"), -(2**53 - 1), 2**53 - 1) if isinstance(result, dict) else None


def _cc_int(value, low, high):
    """``value`` as an int within ``low..high``, or ``None``. A bool is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    number = int(value)
    return number if low <= number <= high else None


def _cc_reported_limit(status, key, ceiling):
    limit = _cc_int(status.get(key) if isinstance(status, dict) else None, 1, ceiling)
    return limit if limit is not None else ceiling


def _cc_gcode_path(path, status):
    """``path`` when it is a file the printer can start now; raises otherwise."""
    if (
        not isinstance(path, str)
        or not _CC_GCODE_PATH.fullmatch(path)
        or "/printer_data/gcodes/" not in path
        or ".." in path.split("/")
    ):
        raise RequestRejected("bad_file")
    if _print_phase(status) in _CC_ACTIVE_STATES:
        raise RequestRejected("busy")
    return path


def native_file_list(message):
    """Read one K1 or K2 LAN file response, including an empty directory."""
    if "retGcodeFileInfo2" in message:
        files = message["retGcodeFileInfo2"]
        if not isinstance(files, list):
            return None
        records = [(f.get("path"), f.get("file_size", f.get("size")))
                   for f in files if isinstance(f, dict)]
    else:
        listing = message.get("retGcodeFileInfo")
        if not isinstance(listing, dict) or not isinstance(listing.get("fileInfo"), str):
            return None
        files = re.split(r";(?=/)", listing["fileInfo"].rstrip(";")) if listing["fileInfo"] else []
        records = []
        for file in files:
            match = re.fullmatch(r"(/[^:]*):([^:]+?)(?::([0-9]{1,16})(?::.*)?)?", file)
            if match:
                records.append((match[1] + "/" + match[2], int(match[3]) if match[3] else None))
    if len(files) != len(records):
        return None
    result = []
    for path, size in records:
        try:
            path = _cc_gcode_path(path, {})
        except RequestRejected:
            # The file browser may list other formats. Accept only genuine absolute paths.
            if not isinstance(path, str) or not path.startswith("/") or "/printer_data/gcodes/" not in path:
                return None
            if path.lower().endswith(".gcode"):
                return None
            continue
        if isinstance(size, str) and re.fullmatch(r"[0-9]{1,16}", size):
            size = int(size)
        result.append((path, _cc_int(size, 0, 10**12)))
    return tuple(result)


def native_print_state(status):
    return {0: "IDLE", 1: "RUNNING", 2: "FINISH", 3: "FAILED", 4: "FAILED",
            5: "PAUSE", 9: "PREPARE"}.get(_cc_int(_print_phase(status), 0, 9))


def _cc_color_match(match, status):
    """Which slot each filament of a file is fed from, as OrcaSlicer sends it."""
    if not isinstance(match, dict) or set(match) != {"path", "list"}:
        raise RequestRejected("bad_value")
    entries = match["list"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= _CC_MAX_FILAMENTS:
        raise RequestRejected("bad_mapping")
    checked = []
    previous = ""
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"id", "type", "color", "boxId", "materialId"}:
            raise RequestRejected("bad_mapping")
        # Box 0 is the spool holder: a print from it is a plain start, not a mapping.
        box = _cc_int(entry["boxId"], 1, _CC_MAX_BOXES)
        slot = _cc_int(entry["materialId"], 0, _CC_SLOTS_PER_BOX - 1)
        if (
            not isinstance(entry["id"], str)
            or not re.fullmatch(r"T[1-4][A-D]", entry["id"])
            or entry["id"] <= previous
            or box is None
            or slot is None
            or not isinstance(entry["type"], str)
            or not _CC_MATERIAL.fullmatch(entry["type"])
            or not isinstance(entry["color"], str)
            or not _CC_COLOR.fullmatch(entry["color"])
        ):
            raise RequestRejected("bad_mapping")
        previous = entry["id"]
        checked.append({"id": entry["id"], "type": entry["type"], "color": entry["color"],
                        "boxId": box, "materialId": slot})
    return {"path": _cc_gcode_path(match["path"], status), "list": checked}


def _cc_idle(status):
    """Raise unless the head may move: nothing prints, is paused or is being prepared."""
    if _print_phase(status) in _CC_ACTIVE_STATES:
        raise RequestRejected("busy")


def _cc_feed_ready(status):
    # Creality Print 9c930d8 allows both actions in these four LAN states.
    return "feedState" not in status or _cc_int(status["feedState"], 0, 100) in (0, 3, 14, 100)


def _cc_rfid_preloading(status):
    return status.get("refreshBox") in (-1, "-1")


def _cc_check_external_feed(status, box_id, slot_id, load):
    info = status.get("boxsInfo")
    boxes = info.get("materialBoxs") if isinstance(info, dict) else None
    if not isinstance(boxes, list):
        return
    for box in boxes:
        if not isinstance(box, dict) or not (
            _cc_int(box.get("id"), 0, _CC_MAX_BOXES) == box_id or box.get("id") == str(box_id)
        ):
            continue
        if box.get("type") in (1, "1"):
            detector = status.get("materialDetector1")
            if detector == "1" or _cc_int(detector, 1, 1) == 1:
                raise RequestRejected("feed_rack_insert" if load else "feed_rack_no_filament")
            materials = box.get("materials")
            if isinstance(materials, list) and any(
                isinstance(slot, dict) and slot.get("id") in (slot_id, str(slot_id)) and slot.get("type") == ""
                for slot in materials
            ):
                raise RequestRejected("feed_rack_set_type")
        return


def checked_console(line, status=None):
    """The console line to send for ``line``, or raise ``RequestRejected``.

    The codes are the page's: ``empty``, ``one_command``, ``not_allowed``,
    ``bad_value``, ``too_hot`` and ``busy``.
    """
    if not isinstance(line, str):
        raise RequestRejected("bad_value")
    text = line.strip()
    if not text:
        raise RequestRejected("empty")
    if any(mark in text for mark in ";\r\n"):
        raise RequestRejected("one_command")
    if len(text) > _CC_CONSOLE_LINE_LIMIT:
        raise RequestRejected("bad_value")
    words = text.upper().split()
    rule = _CC_CONSOLE_RULES.get(words[0])
    if rule is None:
        raise RequestRejected("not_allowed")
    limits = {
        "nozzle": _cc_reported_limit(status, "maxNozzleTemp", CC_NOZZLE_LIMIT),
        "bed": _cc_reported_limit(status, "maxBedTemp", CC_BED_LIMIT),
    }
    seen = ""
    for word in words[1:]:
        letter, value = word[0], word[1:]
        if letter in seen:
            raise RequestRejected("bad_value")
        seen += letter
        if value == "" and letter in rule.get("flags", ""):
            continue
        bounds = rule.get("params", {}).get(letter)
        if bounds is None or not _CC_CONSOLE_NUMBER.fullmatch(value):
            raise RequestRejected("bad_value")
        amount = float(value)
        if isinstance(bounds, str):
            if amount < 0:
                raise RequestRejected("bad_value")
            if amount > limits[bounds]:
                raise RequestRejected("too_hot")
            continue
        whole = len(bounds) > 2 and bounds[2]
        if (whole and amount != int(amount)) or not bounds[0] <= amount <= bounds[1]:
            raise RequestRejected("bad_value")
    if "required" in rule and rule["required"] not in seen:
        raise RequestRejected("bad_value")
    if "one_of" in rule and not any(letter in rule["one_of"] for letter in seen):
        raise RequestRejected("bad_value")
    if rule.get("idle"):
        _cc_idle(status)
    return " ".join(words)


def _cc_checked_motion(params, status):
    """Moving an axis, homing, feeding filament and the fans; None for anything else."""
    keys = set(params)
    if keys == {"setPosition"}:
        move = params["setPosition"]
        match = _CC_MOVE.fullmatch(move) if isinstance(move, str) else None
        if not match:
            raise RequestRejected("bad_value")
        axis, _sign, amount, feed = match.groups()
        # Creality Print moves X and Y at 3000 mm/min and Z at 600; a step is at most 100 mm.
        if feed != ("600" if axis == "Z" else "3000") or not 0 < float(amount) <= _CC_MOVE_LIMIT:
            raise RequestRejected("bad_value")
        _cc_idle(status)
        return {"setPosition": move}
    if keys == {"autohome"}:
        if params["autohome"] not in ("X Y", "Z"):
            raise RequestRejected("bad_value")
        _cc_idle(status)
        return {"autohome": params["autohome"]}
    if keys == {"feedInOrOut"}:
        feed = params["feedInOrOut"]
        if not isinstance(feed, dict) or set(feed) != {"boxId", "materialId", "isFeed"}:
            raise RequestRejected("bad_value")
        box = _cc_int(feed["boxId"], 0, _CC_MAX_BOXES)
        slot = _cc_int(feed["materialId"], 0, _CC_SLOTS_PER_BOX - 1)
        load = _cc_int(feed["isFeed"], 0, 1)
        if box is None or slot is None or load is None:
            raise RequestRejected("bad_value")
        _cc_idle(status)
        if isinstance(status, dict):
            if _cc_rfid_preloading(status):
                raise RequestRejected("rfid_preloading")
            if not _cc_feed_ready(status):
                raise RequestRejected("feed_busy")
            _cc_check_external_feed(status, box, slot, load)
        return {"feedInOrOut": {"boxId": box, "materialId": slot, "isFeed": load}}
    if len(keys) == 1 and next(iter(keys)) in _CC_FAN_SWITCHES:
        key = next(iter(keys))
        value = _cc_int(params[key], 0, 1)
        if value is None:
            raise RequestRejected("bad_value")
        return {key: value}
    if keys == {"gcodeCmd"}:
        # A fan's speed, as Creality Print sets it, and the console's lines.
        return {"gcodeCmd": checked_console(params["gcodeCmd"], status)}
    if keys == {"setFeedratePct"}:
        value = _cc_int(params["setFeedratePct"], *_CC_SPEED_RANGE)
        if value is None:
            raise RequestRejected("bad_value")
        return {"setFeedratePct": value}
    return None


def _print_phase(status):
    if not isinstance(status, dict):
        return None
    state = status.get("state")
    if isinstance(state, str):
        state = {"0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "9": 9}.get(state.strip())
    return state if not isinstance(state, bool) else None


def _active_print_job(status, phases):
    if _print_phase(status) not in phases:
        return None
    filename = status.get("printFileName")
    print_id = status.get("printId") if isinstance(status.get("printId"), str) else ""
    start = _print_started(status.get("printStartTime"))
    if not isinstance(filename, str) or not filename.strip():
        return None
    if not (print_id.strip().strip("0") or start):
        return None
    name = _normalized_job_path(filename)
    path = _normalized_job_path(status.get("filePath"))
    listed_path = path if "/" not in name and "/" in path and path.rsplit("/", 1)[-1] == name else ""
    return filename, print_id, start, listed_path


def _print_started(start):
    if isinstance(start, str):
        digits = start.strip().lstrip("0")
        start = int(digits) if re.fullmatch(r"[0-9]{1,16}", digits) else None
    if (isinstance(start, bool) or not isinstance(start, (int, float))
            or not 0 < start <= 9007199254740991 or int(start) != start):
        return None
    return int(start)


def object_job(status):
    """Identify the print whose object names can currently be selected."""
    return _active_print_job(status, _CC_BUSY_STATES)


def print_control_job(params, status):
    """Require the matching print phase for a validated pause, resume or stop command."""
    phase = _print_phase(status)
    if "stop" in params:
        job = _active_print_job(status, _CC_ACTIVE_STATES)
    else:
        job = object_job(status)
        if job is not None:
            paused = phase == 5 or any(str(status.get(key)).strip() in ("1", "1.0") for key in ("pause", "isPaused"))
            if params.get("pause") != (0 if paused else 1):
                job = None
    if job is None:
        raise RequestRejected("bad_value")
    return job


def _normalized_job_path(value):
    return value.strip()[:600].replace("\\", "/") if isinstance(value, str) else ""


def reset_print_identity(status, message):
    """Avoid carrying an old job ID into status deltas for a new print."""
    previous, current = _print_phase(status), _print_phase(message)
    new_cycle = (current == 0 or (current == 9 and previous != 9)
                 or (current in _CC_BUSY_STATES and previous in (0, 2, 3, 4)))
    old_name = _normalized_job_path(status.get("printFileName"))
    new_name = _normalized_job_path(message.get("printFileName"))
    old_path = _normalized_job_path(status.get("filePath"))
    new_path = _normalized_job_path(message.get("filePath"))
    filename_changed = bool(old_name and new_name and (old_name.rsplit("/", 1)[-1] != new_name.rsplit("/", 1)[-1]
                                                    or ("/" in old_name and "/" in new_name and old_name != new_name)))
    separate_path_changed = ("/" not in old_name and "/" in old_path and "/" in new_path and old_path != new_path
                             and old_path.rsplit("/", 1)[-1] == new_path.rsplit("/", 1)[-1] == old_name)
    old_start, new_start = (_print_started(row.get("printStartTime")) for row in (status, message))
    old_id, new_id = (row.get("printId") for row in (status, message))
    id_changed = old_id != new_id and all(isinstance(value, str) and value.strip().strip("0") for value in (old_id, new_id))
    new_print = new_cycle or filename_changed or separate_path_changed or id_changed or (old_start and new_start and old_start != new_start)
    if new_print:
        for key in ("printId", "printStartTime"):
            if key not in message:
                status.pop(key, None)
    if new_print or (current == 1 and previous == 5):
        for key in ("pause", "isPaused"):
            if key not in message:
                status.pop(key, None)
    if new_cycle and current != 0 and "printFileName" not in message:
        status.pop("printFileName", None)


def normalize_excluded_objects(value):
    """Read either LAN representation of the excluded object names."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return None
    if not isinstance(value, list) or any(
        not isinstance(name, str) or not name.strip() or re.search(r"[\x00-\x1f\x7f]", name) for name in value
    ):
        return None
    return value


def _cc_exclude_object(selection, status):
    if object_job(status) is None or not isinstance(selection, list) or len(selection) != 1:
        raise RequestRejected("bad_value")
    current = status.get("current_object")
    excluded = normalize_excluded_objects(status.get("excluded_objects"))
    if not isinstance(current, str) or excluded is None:
        raise RequestRejected("bad_value")
    objects = status.get("objects")
    if isinstance(objects, str):
        try:
            objects = json.loads(objects)
        except (ValueError, RecursionError):
            raise RequestRejected("bad_value") from None
    if not isinstance(objects, list):
        raise RequestRejected("bad_value")
    names = set()
    for item in objects:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip() or re.search(r"[\x00-\x1f\x7f]", name) or name in names:
            raise RequestRejected("bad_value")
        names.add(name)
    if (current and current not in names) or any(name not in names for name in excluded):
        raise RequestRejected("bad_value")
    remaining = names.difference(excluded)
    name = selection[0]
    if not isinstance(name, str) or name not in remaining or name == current or len(remaining) < 2:
        raise RequestRejected("bad_value")
    return {"excludeObjects": [name]}


def _cc_edit_material(edit, status, *, wire=False):
    """Update only supplied metadata of a live, writable slot."""
    required = {"boxId", "id"}
    fields = {"type", "vendor", "name", "color", "minTemp", "maxTemp", "pressure"}
    if (not isinstance(edit, dict) or not required < set(edit) or set(edit) - required - fields
            or _cc_int(edit.get("boxId"), 0, _CC_MAX_BOXES) is None
            or _cc_int(edit.get("id"), 0, _CC_SLOTS_PER_BOX - 1) is None):
        raise RequestRejected("bad_value")
    if not isinstance(status, dict) or _cc_int(status.get("state"), 0, 4) not in (0, 2, 3, 4):
        raise RequestRejected("slot_edit_busy")
    if _cc_rfid_preloading(status):
        raise RequestRejected("rfid_preloading")
    if "feedState" in status and _cc_int(status["feedState"], 0, 14) not in (0, 3, 14):
        raise RequestRejected("slot_edit_busy")
    info = status.get("boxsInfo")
    boxes = info.get("materialBoxs") if isinstance(info, dict) else None
    if not isinstance(boxes, list):
        raise RequestRejected("slot_edit_unavailable")
    for box in boxes:
        if not isinstance(box, dict) or _cc_int(box.get("id"), 0, _CC_MAX_BOXES) != edit["boxId"]:
            continue
        kind = _cc_int(box.get("type"), 0, 1)
        if not (kind == 0 and _cc_int(box.get("state"), 1, 1) == 1 or kind == 1 and edit["id"] == 0):
            raise RequestRejected("slot_edit_unavailable")
        materials = box.get("materials")
        if isinstance(materials, list):
            for slot in materials:
                if isinstance(slot, dict) and _cc_int(slot.get("id"), 0, _CC_SLOTS_PER_BOX - 1) == edit["id"]:
                    _cc_checked_material_fields(edit, slot, status)
                    return {"modifyMaterial": _cc_material_record(edit, slot) if wire else dict(edit)}
        break
    raise RequestRejected("slot_edit_unavailable")


def _cc_checked_material_fields(edit, slot, status):
    if _cc_int(slot.get("state"), 1, 255) is None:
        raise RequestRejected("slot_edit_unavailable")
    editable = _cc_int(slot.get("editStatus"), 0, 2)
    if editable == 0:
        raise RequestRejected("slot_edit_locked")
    if editable is None:
        raise RequestRejected("slot_edit_unavailable")
    if "type" in edit and (not isinstance(edit["type"], str)
                           or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. +\-]{0,39}", edit["type"])):
        raise RequestRejected("bad_value")
    for key, length in (("vendor", 40), ("name", 60)):
        if key in edit and (not isinstance(edit[key], str) or len(edit[key]) > length
                            or re.search(r"[\x00-\x1f\x7f]", edit[key])):
            raise RequestRejected("bad_value")
    if "color" in edit and (not isinstance(edit["color"], str) or not re.fullmatch(r"#0?[a-fA-F0-9]{6}", edit["color"])):
        raise RequestRejected("bad_value")
    if "pressure" in edit and (type(edit["pressure"]) not in (int, float) or not 0 <= edit["pressure"] <= 2):
        raise RequestRejected("bad_value")
    limit = _cc_reported_limit(status, "maxNozzleTemp", CC_NOZZLE_LIMIT)
    for key in ("minTemp", "maxTemp"):
        if key in edit and _cc_int(edit[key], 0, limit) is None:
            raise RequestRejected("bad_temperature")
    low = _cc_material_temperature(edit.get("minTemp", slot.get("minTemp")))
    high = _cc_material_temperature(edit.get("maxTemp", slot.get("maxTemp")))
    if {"minTemp", "maxTemp"}.intersection(edit) and low is not None and high is not None and low > high:
        raise RequestRejected("bad_temperature")


def _cc_material_temperature(value):
    if type(value) not in (int, float) or not 0 <= value <= CC_NOZZLE_LIMIT + 1e-8:
        return None
    # Firmware can echo the wire offset Creality use for integer temperatures.
    nearest = round(value)
    if abs(value - (nearest + 1e-8)) < 1e-12:
        value = nearest
    return value if value <= CC_NOZZLE_LIMIT else None


def _cc_material_record(edit, slot):
    """Creality Print writes a full record, retaining the printer's profile ID."""
    record = {key: slot.get(key) for key in ("rfid", "type", "vendor", "name", "color", "minTemp", "maxTemp", "pressure")}
    record.update(edit)
    for key in ("rfid", "type", "vendor", "name", "color"):
        value = record[key]
        if not isinstance(value, str) or len(value) > 120 or re.search(r"[\x00-\x1f\x7f]", value):
            raise RequestRejected("slot_edit_unavailable")
    if record["color"]:
        if not re.fullmatch(r"#?[a-fA-F0-9]?[a-fA-F0-9]{6}", record["color"]):
            raise RequestRejected("slot_edit_unavailable")
        record["color"] = "#0" + record["color"][-6:].lower()
    low = _cc_material_temperature(record["minTemp"])
    high = _cc_material_temperature(record["maxTemp"])
    pressure = record["pressure"]
    if low is None or high is None or type(pressure) not in (int, float) or not 0 <= pressure <= 2:
        raise RequestRejected("slot_edit_unavailable")
    if low > high:
        raise RequestRejected("bad_temperature")
    # The LAN service expects JSON floating-point temperatures. CP uses a
    # fractional offset because JS serializes whole-valued numbers as integers.
    for key, value in (("minTemp", low), ("maxTemp", high)):
        record[key] = value + 1e-8 if value == round(value) else value
    return record


def material_write_request(edit, status):
    return {"method": "set", "params": _cc_edit_material(edit, status, wire=True)}


def _cc_checked_rfid_refresh(refresh, status):
    """Rescanning can preload filament. Check the current spool and the feed path."""
    if not isinstance(refresh, dict) or set(refresh) != {"boxId", "materialId"}:
        raise RequestRejected("bad_value")
    box_id = _cc_int(refresh["boxId"], 0, _CC_MAX_BOXES)
    slot_id = _cc_int(refresh["materialId"], 0, _CC_SLOTS_PER_BOX - 1)
    if box_id is None or slot_id is None:
        raise RequestRejected("bad_value")
    if _print_phase(status) not in (0, 2, 3, 4):
        raise RequestRejected("rfid_busy")
    if _cc_rfid_preloading(status):
        raise RequestRejected("rfid_preloading")
    if not _cc_feed_ready(status) or status.get("materialStatus") in (1, "1"):
        raise RequestRejected("rfid_busy")
    detector = status.get("materialDetector1")
    if detector == "0" or _cc_int(detector, 0, 0) == 0:
        raise RequestRejected("rfid_occupied")

    info = status.get("boxsInfo")
    boxes = info.get("materialBoxs") if isinstance(info, dict) else None
    if not isinstance(boxes, list):
        raise RequestRejected("rfid_unavailable")
    target_found = False
    for box in boxes:
        if not isinstance(box, dict):
            continue
        kind = box.get("type")
        if _cc_int(kind, 0, 1) is None and kind not in ("0", "1"):
            continue
        materials = box.get("materials")
        if not isinstance(materials, list):
            continue
        target_box = (_cc_int(kind, 0, 0) == 0 and _cc_int(box.get("id"), 0, _CC_MAX_BOXES) == box_id
                      and _cc_int(box.get("state"), 1, 1) == 1)
        for slot in materials:
            if not isinstance(slot, dict):
                continue
            if slot.get("selected") in (1, "1"):
                raise RequestRejected("rfid_occupied")
            if (target_box and _cc_int(slot.get("id"), 0, _CC_SLOTS_PER_BOX - 1) == slot_id
                    and _cc_int(slot.get("state"), 1, 255) is not None):
                target_found = True
    if not target_found:
        raise RequestRejected("rfid_unavailable")
    return {"refreshBox": {"boxId": box_id, "materialId": slot_id}}


def _history_id(value):
    if type(value) is int and 0 <= value <= 2**53 - 1:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value) and int(value) <= 2**53 - 1:
        return value
    return None


def history_ids(rows):
    """Exact IDs from a complete Creality Print LAN history list."""
    if not isinstance(rows, list):
        return frozenset()
    ids = set()
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            return frozenset()
        value = _history_id(row.get("id"))
        filename = row.get("filename")
        if value is None or int(value) in seen or not isinstance(filename, str):
            return frozenset()
        if not filename.strip()[:600].replace("\\", "/").rsplit("/", 1)[-1]:
            return frozenset()
        ids.add(value)
        seen.add(int(value))
    return frozenset(ids)


def _cc_checked_set(params, status, current_history):
    keys = set(params)
    if keys == {"refreshBox"}:
        return _cc_checked_rfid_refresh(params["refreshBox"], status)
    if keys == {"excludeObjects"}:
        return _cc_exclude_object(params["excludeObjects"], status)
    if keys == {"modifyMaterial"}:
        return _cc_edit_material(params["modifyMaterial"], status)
    if keys == {"deleteHistory"}:
        ids = params["deleteHistory"]
        if not isinstance(ids, list) or len(ids) != 1:
            raise RequestRejected("bad_value")
        value = _history_id(ids[0])
        if value is None or value not in current_history:
            raise RequestRejected("bad_value")
        return {"deleteHistory": [value]}
    motion = _cc_checked_motion(params, status)
    if motion is not None:
        return motion
    if keys == {"pause"}:
        value = _cc_int(params["pause"], 0, 1)
        if value is None:
            raise RequestRejected("bad_value")
        return {"pause": value}
    if keys == {"stop"}:
        if _cc_int(params["stop"], 1, 1) is None:
            raise RequestRejected("bad_value")
        return {"stop": 1}
    if keys == {"lightSw"}:
        value = _cc_int(params["lightSw"], 0, 1)
        if value is None:
            raise RequestRejected("bad_value")
        return {"lightSw": value}
    if keys == {"nozzleTempControl"}:
        limit = _cc_reported_limit(status, "maxNozzleTemp", CC_NOZZLE_LIMIT)
        value = _cc_int(params["nozzleTempControl"], 0, limit)
        if value is None:
            raise RequestRejected("bad_temperature")
        return {"nozzleTempControl": value}
    if keys == {"bedTempControl"}:
        target = params["bedTempControl"]
        if not isinstance(target, dict) or set(target) != {"num", "val"}:
            raise RequestRejected("bad_value")
        limit = _cc_reported_limit(status, "maxBedTemp", CC_BED_LIMIT)
        value = _cc_int(target["val"], 0, limit)
        if _cc_int(target["num"], 0, 0) is None or value is None:
            raise RequestRejected("bad_temperature")
        return {"bedTempControl": {"num": 0, "val": value}}
    if keys == {"opGcodeFile"} and isinstance(params["opGcodeFile"], str) and params["opGcodeFile"].startswith("deleteprt:"):
        path = params["opGcodeFile"][len("deleteprt:"):]
        if (
            not _CC_GCODE_PATH.fullmatch(path)
            or "/printer_data/gcodes/" not in path
            or ".." in path.split("/")
        ):
            raise RequestRejected("bad_file")
        # The file of a running print stays where it is.
        if _print_phase(status) in _CC_ACTIVE_STATES:
            filename, active_path = (status.get(key) for key in ("printFileName", "filePath"))
            if path == active_path or path == filename or path.rsplit("/", 1)[-1] == filename:
                raise RequestRejected("busy")
        return {"opGcodeFile": "deleteprt:" + path}
    if keys in ({"opGcodeFile"}, {"opGcodeFile", "enableSelfTest"}):
        target = params["opGcodeFile"]
        prefix = "printprt:"
        if not isinstance(target, str) or not target.startswith(prefix):
            raise RequestRejected("bad_file")
        path = _cc_gcode_path(target[len(prefix):], status)
        checked: dict = {"opGcodeFile": prefix + path}
        if "enableSelfTest" in params:
            value = _cc_int(params["enableSelfTest"], 0, 1)
            if value is None:
                raise RequestRejected("bad_value")
            checked["enableSelfTest"] = value
        return checked
    if keys == {"colorMatch"}:
        return {"colorMatch": _cc_color_match(params["colorMatch"], status)}
    if keys == {"multiColorPrint"}:
        start = params["multiColorPrint"]
        if not isinstance(start, dict) or set(start) != {"gcode", "enableSelfTest"}:
            raise RequestRejected("bad_value")
        self_test = _cc_int(start["enableSelfTest"], 0, 1)
        if self_test is None:
            raise RequestRejected("bad_value")
        return {"multiColorPrint": {"gcode": _cc_gcode_path(start["gcode"], status),
                                    "enableSelfTest": self_test}}
    raise RequestRejected("unknown_request")


def checked_request(payload, status=None, *, current_history=()):
    """Return the request to write for ``payload``, or raise ``RequestRejected``.

    Only what the plugin's screen offers passes: the slot, file, history and
    timelapse queries, and one command at a time - pause or resume, stop, the
    light, a heater target, a fan, the print speed, a move or homing of the
    head, editing a spool, rescanning a CFS RFID tag, feeding filament in or out of a slot, the start or removal of a file
    the printer lists, removal of one entry in its current history, a line of the G-code console (see ``checked_console``),
    or the two requests of a print through the CFS (which slot feeds each
    filament, then the start). Moving, homing and feeding are refused while the
    printer prints, is paused or prepares a print. A reported feed state must
    also allow feeding.
    ``status`` is the printer's last status; its ``maxNozzleTemp`` and
    ``maxBedTemp`` lower the heating ceilings, and a start is refused while it
    says the printer prints or is paused.
    """
    if not isinstance(payload, dict) or set(payload) != {"method", "params"}:
        raise RequestRejected("bad_shape")
    method, params = payload["method"], payload["params"]
    if not isinstance(params, dict) or not params:
        raise RequestRejected("bad_shape")
    if method == "get":
        if not set(params) <= _CC_GET_KEYS or any(
            _cc_int(value, 1, 1) is None for value in params.values()
        ):
            raise RequestRejected("unknown_request")
        return {"method": "get", "params": {key: 1 for key in sorted(params)}}
    if method == "set":
        return {"method": "set", "params": _cc_checked_set(params, status, current_history)}
    raise RequestRejected("bad_shape")


class PrinterChannel:
    """One connection to the printer's channel.

    ``open`` and ``receive`` belong to the thread that owns the connection;
    ``send_text`` may be called from that thread only as well. ``close`` is safe
    from any thread and makes a waiting ``receive`` fail.
    """

    def __init__(self, host, port=CC_WS_PORT, connect_timeout=5.0):
        self.host = host
        self.port = int(port)
        self.connect_timeout = float(connect_timeout)
        self._sock = None
        self._buffer = b""
        self._frames = collections.deque()
        self._parts = []
        self._parts_size = 0

    def peer_ip(self):
        sock = self._sock
        try:
            return sock.getpeername()[0] if sock is not None else None
        except OSError:
            return None

    def open(self):
        try:
            sock = open_tcp(self.host, self.port, self.connect_timeout)
        except PermissionError as error:
            # OrcaSlicer has not been allowed to reach this host yet.
            raise ChannelError("permission", str(error)) from None
        except socket.timeout:
            raise ChannelError("timeout") from None
        except OSError as error:
            raise ChannelError("connect_failed", str(error)) from None
        self._sock = sock
        try:
            key = os.urandom(16)
            sock.sendall(ws_handshake_request(self.host, self.port, key).encode("ascii"))
            head = b""
            deadline = time.monotonic() + self.connect_timeout
            while b"\r\n\r\n" not in head:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise ChannelError("timeout")
                sock.settimeout(left)
                chunk = sock.recv(4096)
                if not chunk:
                    raise ChannelError("handshake_failed", "closed")
                head += chunk
                if len(head) > _CC_MAX_HANDSHAKE_BYTES:
                    raise ChannelError("handshake_failed", "too long")
            head, _, rest = head.partition(b"\r\n\r\n")
            if not ws_handshake_accepted(head, key):
                raise ChannelError("handshake_failed", "not a Creality channel")
            # The printer may send its status in the same packet as its answer.
            frames, self._buffer = ws_decode_frames(rest)
            self._frames.extend(frames)
        except ChannelError:
            self.close()
            raise
        except socket.timeout:
            self.close()
            raise ChannelError("timeout") from None
        except OSError as error:
            self.close()
            raise ChannelError("connect_failed", str(error)) from None

    def send_text(self, text, opcode=_CC_OPCODE_TEXT):
        sock = self._sock
        if sock is None:
            raise ChannelError("closed")
        try:
            sock.settimeout(self.connect_timeout)
            sock.sendall(ws_encode_frame(text, os.urandom(4), opcode))
        except socket.timeout:
            raise ChannelError("timeout") from None
        except OSError as error:
            raise ChannelError("closed", str(error)) from None

    def send_json(self, request):
        self.send_text(json.dumps(request, separators=(",", ":")))

    def receive(self, timeout):
        """Return the next text message, or ``None`` when ``timeout`` passes first.

        Pings are answered and a close frame, an oversized message or a lost
        connection raise ``ChannelError``.
        """
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            while self._frames:
                text = self._accept_frame(*self._frames.popleft())
                if text is not None:
                    return text
            sock = self._sock
            if sock is None:
                raise ChannelError("closed")
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                sock.settimeout(left)
                chunk = sock.recv(65536)
            except socket.timeout:
                return None
            except OSError as error:
                raise ChannelError("closed", str(error)) from None
            if not chunk:
                raise ChannelError("closed")
            frames, self._buffer = ws_decode_frames(self._buffer + chunk)
            self._frames.extend(frames)

    def _accept_frame(self, final, opcode, payload):
        if opcode == _CC_OPCODE_CLOSE:
            raise ChannelError("closed")
        if opcode == _CC_OPCODE_PING:
            self.send_text(payload, _CC_OPCODE_PONG)
            return None
        if opcode == _CC_OPCODE_PONG:
            return None
        if opcode not in (0x0, 0x1, 0x2):
            raise ChannelError("protocol", "opcode %d" % opcode)
        self._parts.append(payload)
        self._parts_size += len(payload)
        if self._parts_size > _CC_MAX_MESSAGE_BYTES:
            raise ChannelError("too_large")
        if not final:
            return None
        data = b"".join(self._parts)
        self._parts = []
        self._parts_size = 0
        return data.decode("utf-8", errors="replace")

    def close(self):
        sock, self._sock = self._sock, None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

