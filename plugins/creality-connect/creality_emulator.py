"""A stand-in Creality printer for tests and for looking at the screen.

It speaks what the plugin uses of the stock firmware: the status channel (a
WebSocket, port 9999 on a real printer), the heartbeat, the slot and file
queries, the commands the plugin sends, ``GET /info`` and the multipart upload.
Nothing here is shipped in the plugin package.

The status of the ``k1c_cfs`` profile starts from a message a K1C 2025 with a
CFS sent on 2026-11-22 (``fixtures/k1c_2025_cfs_real_dump.json``). Every other
figure is written by hand to the schemas named in ``creality_connect_driver``.

Run it by itself to get a printer on this computer::

    python creality_emulator.py --profile k1c_cfs --printing
"""

import argparse
import base64
import copy
import hashlib
import http.server
import json
import re
import socket
import socketserver
import struct
import threading
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_GCODE_ROOT_K1 = "/usr/data/printer_data/gcodes"
_GCODE_ROOT_K2 = "/mnt/UDISK/printer_data/gcodes"


def _material(slot, vendor, kind, name, color, percent, state=1, selected=None):
    material = {
        "id": slot,
        "vendor": vendor,
        "type": kind,
        "name": name,
        "rfid": "00001" if vendor else "00000",
        "color": color,
        "minTemp": 190,
        "maxTemp": 240,
        "pressure": 0.04,
        "percent": percent,
        "state": state,
        "editStatus": 1,
    }
    if selected is not None:
        material["selected"] = selected
    return material


def _k1c_boxes():
    # Shaped like the answer of a real K1C 2025 with a CFS (fixtures/k1c_2025_cfs_printing.json):
    # plain "#rrggbb" colours, the spool holder listed first as a box of type 1.
    return {"materialBoxs": [
        {"id": 0, "state": 0, "type": 1, "materials": [
            _material(0, "Creality", "TPU", "CR-TPU", "#9cff4f", 100, selected=0),
        ]},
        {"id": 1, "state": 1, "type": 0, "temp": 27, "humidity": 39, "materials": [
            _material(0, "Generic", "PETG", "Generic PETG", "#7a92ac", 64, selected=0),
            _material(1, "Creality", "PLA", "Hyper PLA", "#ba552a", 81, selected=1),
            _material(2, "Creality", "PLA", "CR-Silk", "#f2c94c", 12, selected=0),
            # A slot with nothing in it.
            {"id": 3, "vendor": "", "type": "", "name": "", "rfid": "", "color": "",
             "percent": 0, "state": 0, "selected": 0},
        ]},
    ]}


def _k2_boxes():
    # Older K2 Plus firmware has no "selected": state 1 is the feeding spool, 2 a loaded one.
    return {"materialBoxs": [
        {"id": 0, "state": 0, "type": 1, "materials": [
            {"id": 0, "vendor": "", "type": "", "name": "", "color": "", "percent": 0, "state": 0},
        ]},
        {"id": 1, "state": 1, "type": 0, "temp": 31, "humidity": 24, "materials": [
            _material(0, "Creality", "PLA", "Hyper PLA", "#0ffffff", 93, state=2),
            _material(1, "Creality", "PLA", "Hyper PLA", "#0101820", 47, state=1),
            _material(2, "Creality", "PETG", "CR-PETG", "#0e94f37", 70, state=2),
            _material(3, "", "", "", "#0888888", 0, state=2),
        ]},
        {"id": 2, "state": 1, "type": 0, "temp": 29, "humidity": 31, "materials": [
            _material(0, "Creality", "ABS", "Hyper ABS", "#02f6fde", 58, state=2),
            {"id": 1, "vendor": "", "type": "", "name": "", "color": "", "percent": 0, "state": 0},
            _material(2, "eSUN", "TPU", "eTPU-95A", "#0f6d7e0", 88, state=2),
            _material(3, "Creality", "PLA", "Ender-PLA", "#07a1f5c", 5, state=2),
        ]},
    ]}


def _hi_boxes():
    # Creality Hi Combo, firmware 1.1.0.60, as a public report of a real Hi shows it
    # (github.com/3dg1luk43/ha_creality_ws/issues/141): box 0 is the spool holder with
    # only id, editStatus and rfid, box 1 the one CFS, colours as "#0rrggbb", and
    # one same_material entry per loaded slot.
    cfs = [
        _material(0, "Creality", "PLA", "Hyper PLA", "#0f2f2f2", 88, selected=0),
        _material(1, "Creality", "PETG", "CR-PETG", "#01f6fd0", 41, selected=1),
        _material(2, "", "", "", "#0888888", 0, state=0, selected=0),
        _material(3, "Generic", "PLA", "Generic PLA", "#0c0392b", 9, selected=0),
    ]
    cfs[2].update({"rfid": "", "minTemp": 0, "maxTemp": 0, "pressure": 0.0, "editStatus": 0})
    same = [[material["rfid"], material["color"], [{"boxId": 1, "materialId": material["id"]}], material["type"]]
            for material in cfs if material["type"]]
    return {"same_material": same, "materialBoxs": [
        {"id": 0, "type": 1, "materials": [{"id": 0, "editStatus": 2, "rfid": "00000"}]},
        {"id": 1, "state": 1, "type": 0, "temp": 26, "humidity": 41, "materials": cfs},
    ]}


def _profiles():
    dump = json.loads((ROOT / "fixtures" / "k1c_2025_cfs_real_dump.json").read_text(encoding="utf-8"))
    k1c = dump["ws_9999"]["initial_messages"][0]
    k2 = copy.deepcopy(k1c)
    k2.update({
        "hostname": "K2Plus-0000", "model": "F008", "boxTemp": 34, "maxNozzleTemp": 350,
        "maxBedTemp": 120, "targetBoxTemp": 0, "maxBoxTemp": 60,
        "modelVersion": "printer hw ver:;printer sw ver:;DWIN hw ver:;DWIN sw ver:V1.1.3.13;",
    })
    # A K2 Pro on firmware that encrypts its camera (reported on 1.1.8.3, 2026-11).
    k2_pro = copy.deepcopy(k2)
    k2_pro.update({
        "hostname": "K2Pro-0000", "model": "F012", "video": 1, "webrtcSupport": 1,
        "features": ["videoInfo.videoEncryption", "printSettings.filamentRemaining"],
        "modelVersion": "printer hw ver:;printer sw ver:;DWIN hw ver:CR0CN200400C10;DWIN sw ver:1.1.8.3;",
    })
    hi = copy.deepcopy(k2)
    for key in ("boxTemp", "targetBoxTemp", "maxBoxTemp"):
        hi.pop(key, None)
    hi.update({
        "hostname": "Hi-0000", "model": "F018", "maxNozzleTemp": 300, "maxBedTemp": 100, "webrtcSupport": 1,
        "modelVersion": "printer hw ver:;printer sw ver:;DWIN hw ver:CR4NU200360C20;DWIN sw ver:1.1.0.60;",
    })
    ender = copy.deepcopy(k1c)
    for key in ("boxTemp", "cfsConnect", "boxConfig", "webrtcSupport", "caseFanPct",
                "auxiliaryFanPct", "fanCase", "fanAuxiliary", "materialCutterState"):
        ender.pop(key, None)
    ender.update({"hostname": "Ender3V3-0000", "model": "F001", "video": 0, "lightSw": 0,
                  "maxNozzleTemp": 300, "maxBedTemp": 110})
    return {
        "k1c_cfs": {
            "status": k1c, "boxes": _k1c_boxes(), "gcode_root": _GCODE_ROOT_K1,
            "file_list": "k1", "info_model": "K1C_CFS-C",
        },
        "k2_plus": {
            "status": k2, "boxes": _k2_boxes(), "gcode_root": _GCODE_ROOT_K2,
            "file_list": "k2", "info_model": "F008",
        },
        "k2_pro": {
            "status": k2_pro, "boxes": _k2_boxes(), "gcode_root": _GCODE_ROOT_K2,
            "file_list": "k2", "info_model": "F012",
        },
        "hi_combo": {
            "status": hi, "boxes": _hi_boxes(), "gcode_root": _GCODE_ROOT_K2,
            "file_list": "k2", "info_model": "F018",
        },
        "ender3_v3": {
            "status": ender, "boxes": None, "gcode_root": _GCODE_ROOT_K1,
            "file_list": "k1", "info_model": "F001",
        },
    }


PROFILES = tuple(sorted(_profiles()))


def _accept_key(key):
    return base64.b64encode(hashlib.sha1(key.encode("ascii") + _WS_GUID).digest()).decode("ascii")


# A real K1C sends a long message as frames of this many bytes: the first a text
# frame, the rest continuations (seen in a capture of 2026-11-25).
FRAGMENT_BYTES = 1024


def _one_frame(data, opcode, final):
    first = (0x80 if final else 0) | opcode
    size = len(data)
    if size < 126:
        return struct.pack("!BB", first, size) + data
    if size < 65536:
        return struct.pack("!BBH", first, 126, size) + data
    return struct.pack("!BBQ", first, 127, size) + data


def _server_frame(text, opcode=0x1, fragment=FRAGMENT_BYTES):
    """The frames of one message; a control frame is never split."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    if opcode >= 0x8 or not fragment or len(data) <= fragment:
        return _one_frame(data, opcode, True)
    pieces = [data[start:start + fragment] for start in range(0, len(data), fragment)]
    return b"".join(
        _one_frame(piece, opcode if index == 0 else 0x0, index == len(pieces) - 1)
        for index, piece in enumerate(pieces)
    )


class _Client:
    def __init__(self, sock):
        self.sock = sock
        self.lock = threading.Lock()
        self.heartbeat_sent = 0.0
        self.heartbeat_open = False

    def send(self, text, opcode=0x1):
        with self.lock:
            self.sock.sendall(_server_frame(text, opcode))


class EmulatedPrinter:
    """A printer on ``127.0.0.1``; ``ws_port`` and ``http_port`` say where."""

    def __init__(self, profile="k1c_cfs", ws_port=0, http_port=0, camera_port=None,
                 host="127.0.0.1", tick=0.5, heartbeat=10.0, drop_silent=False,
                 close_after_start=False, filament_catalog=None):
        spec = _profiles()[profile]
        self.profile = profile
        self.status = copy.deepcopy(spec["status"])
        self.boxes = copy.deepcopy(spec["boxes"])
        self.relative_moves = False
        self.gcode_root = spec["gcode_root"]
        self.file_list_style = spec["file_list"]
        self.info_model = spec["info_model"]
        self.host = host
        self.tick = float(tick)
        self.heartbeat = float(heartbeat)
        # A real printer drops a client that leaves the heartbeat unanswered.
        self.drop_silent = bool(drop_silent)
        # K1-family firmware closes the channel right after it accepts a start.
        self.close_after_start = bool(close_after_start)
        self.filament_catalog = filament_catalog
        self.files = {
            "benchy.gcode": 1_482_113,
            "bracket v2.gcode": 6_204_880,
            "calibration_cube.gcode": 311_702,
        }
        self.received = []
        # The last slot mapping the printer was given, by the file it is for.
        self.color_matches = {}
        # Past prints, the way a K1 answers reqHistory (fields as Creality Print reads them).
        self.history = [
            {"id": 3, "filename": "%s/calibration_cube.gcode" % self.gcode_root, "starttime": 1795000000,
             "usagetime": 1260, "printfinish": 1, "size": 311702},
            {"id": 2, "filename": "%s/bracket v2.gcode" % self.gcode_root, "starttime": 1794900000,
             "usagetime": 5400, "printfinish": 0, "size": 6204880},
        ]
        self.heartbeat_replies = 0
        self.uploads = {}
        self.origins = []
        self._lock = threading.RLock()
        self._clients = []
        self._running = False
        self._threads = []
        self._ws = self._bind(host, ws_port)
        self.ws_port = self._ws.getsockname()[1]
        self._http = _HttpServer((host, http_port), _HttpHandler)
        self._http.printer = self
        self.http_port = self._http.server_address[1]
        self._camera = None
        self.camera_port = None
        if camera_port is not None:
            self._camera = _HttpServer((host, camera_port), _CameraHandler)
            self.camera_port = self._camera.server_address[1]

    @staticmethod
    def _bind(host, port):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((host, port))
        sock.listen(8)
        sock.settimeout(0.2)
        return sock

    # -- life cycle -------------------------------------------------------

    def start(self):
        self._running = True
        for target in (self._accept_loop, self._simulate_loop, self._http.serve_forever) + (
            (self._camera.serve_forever,) if self._camera else ()
        ):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self._threads.append(thread)
        return self

    def stop(self):
        self._running = False
        self._http.shutdown()
        self._http.server_close()
        if self._camera:
            self._camera.shutdown()
            self._camera.server_close()
        with self._lock:
            clients, self._clients = self._clients, []
        for client in clients:
            _close(client.sock)
        _close(self._ws)
        for thread in self._threads:
            thread.join(timeout=2.0)

    def __enter__(self):
        return self.start()

    def __exit__(self, *_exc):
        self.stop()

    # -- what a test can do to the printer --------------------------------

    def _new_object_status(self):
        objects = [
            {"name": "base", "center": [62, 63], "polygon": [[29, 42], [90, 42], [95, 55], [95, 84], [29, 84]]},
            {"name": "bracket", "center": [157, 123], "polygon": [[133, 102], [178, 102], [182, 136], [143, 145], [131, 135]]},
            {"name": "cap", "center": [77, 166], "polygon": [[60, 157], [76, 147], [93, 156], [95, 173], [78, 185], [63, 176]]},
        ]
        return {
            "objects": json.dumps(objects),
            "current_object": "base",
            "excluded_objects": "[]",
            "bedSize_x": 220,
            "bedSize_y": 220,
            "printStartTime": max(int(time.time()), self.status.get("printStartTime", 0) + 1),
        }

    def begin_print(self, name="benchy.gcode", progress=41, layer=58, total_layers=140):
        with self._lock:
            self._apply({
                **self._new_object_status(),
                "printFileName": "%s/%s" % (self.gcode_root, name), "state": 1, "deviceState": 1,
                "printProgress": progress, "layer": layer, "TotalLayer": total_layers,
                "printJobTime": 1260, "printLeftTime": 1740, "usedMaterialLength": 2410,
                "nozzleTemp": "219.800000", "targetNozzleTemp": 220,
                "bedTemp0": "59.900000", "targetBedTemp0": 60, "printId": "7f3c",
            })

    def push(self, delta):
        """Change the status and tell every client, as the firmware does."""
        with self._lock:
            self._apply(delta)

    def drop_clients(self):
        with self._lock:
            clients, self._clients = self._clients, []
        for client in clients:
            _close(client.sock)

    def sent_requests(self, method=None):
        with self._lock:
            return [r for r in self.received if method is None or r.get("method") == method]

    # -- channel ------------------------------------------------------------

    def _accept_loop(self):
        while self._running:
            try:
                sock, _address = self._ws.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve_client, args=(sock,), daemon=True).start()

    def _serve_client(self, sock):
        client = _Client(sock)
        try:
            sock.settimeout(5.0)
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(4096)
                if not chunk:
                    return
                head += chunk
            head, _, rest = head.partition(b"\r\n\r\n")
            headers = {}
            for line in head.decode("iso-8859-1").split("\r\n")[1:]:
                name, _, value = line.partition(":")
                headers[name.strip().lower()] = value.strip()
            key = headers.get("sec-websocket-key")
            if not key:
                sock.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                return
            sock.sendall((
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Accept: %s\r\n\r\n" % _accept_key(key)
            ).encode("ascii"))
            with self._lock:
                self.origins.append(headers.get("origin"))
                first = json.dumps(self.status)
                client.heartbeat_sent = time.monotonic()
                self._clients.append(client)
            client.send(first)
            self._read_client(client, rest)
        except OSError:
            pass
        finally:
            with self._lock:
                if client in self._clients:
                    self._clients.remove(client)
            _close(sock)

    def _read_client(self, client, buffer):
        sock = client.sock
        sock.settimeout(0.2)
        parts = []
        while self._running:
            while True:
                frame, buffer = _client_frame(buffer)
                if frame is None:
                    break
                final, opcode, payload = frame
                if opcode == 0x8:
                    try:
                        client.send(payload[:2], 0x8)
                    except OSError:
                        pass
                    return
                if opcode == 0x9:
                    client.send(payload, 0xA)
                    continue
                if opcode == 0xA:
                    continue
                parts.append(payload)
                if final:
                    text = b"".join(parts).decode("utf-8", errors="replace")
                    parts = []
                    if self._on_text(client, text) == "close":
                        return
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                return
            buffer += chunk

    def _on_text(self, client, text):
        if text == "ok":
            with self._lock:
                self.heartbeat_replies += 1
                client.heartbeat_open = False
            return None
        try:
            request = json.loads(text)
        except ValueError:
            return None
        if not isinstance(request, dict) or not isinstance(request.get("params"), dict):
            return None
        with self._lock:
            self.received.append(request)
        params = request["params"]
        if request.get("method") == "get":
            if params.get("boxsInfo") == 1 and self.boxes is not None:
                client.send(json.dumps({"boxsInfo": self.boxes}))
            if params.get("reqGcodeFile") == 1:
                client.send(json.dumps(self._file_listing()))
            if params.get("reqPrintObjects") == 1:
                with self._lock:
                    if self.status.get("state") in (1, 5):
                        keys = ("objects", "current_object", "excluded_objects")
                        client.send(json.dumps({key: self.status[key] for key in keys if key in self.status}))
            if params.get("reqHistory") == 1:
                with self._lock:
                    history = list(self.history)
                client.send(json.dumps({"historyList": history}))
            if params.get("reqElapseVideoList") == 1:
                client.send(json.dumps({"elapseVideoList": []}))
            if params.get("reqMaterials") == 1 and self.filament_catalog is not None:
                client.send(json.dumps({"retMaterials": self.filament_catalog}))
            return None
        if request.get("method") == "set":
            return self._on_set(params)
        return None

    def _file_listing(self):
        with self._lock:
            files = dict(self.files)
        if self.file_list_style == "k2":
            return {"retGcodeFileInfo2": [
                {"path": "%s/%s" % (self.gcode_root, name), "name": name, "file_size": size,
                 "create_time": 1795000000 + index * 3600}
                for index, (name, size) in enumerate(sorted(files.items()))
            ]}
        return {"retGcodeFileInfo": {"fileInfo": "".join(
            "%s:%s:%d:%d:0:0;" % (self.gcode_root, name, size, 1795000000 + index * 3600)
            for index, (name, size) in enumerate(sorted(files.items()))
        )}}

    def _on_set(self, params):
        with self._lock:
            status = self.status
            if set(params) == {"deleteHistory"} and isinstance(params["deleteHistory"], list):
                self.history = [row for row in self.history if row["id"] not in params["deleteHistory"]]
                return None
            if "excludeObjects" in params and status.get("state") in (1, 5):
                objects = status.get("objects")
                excluded_wire = status.get("excluded_objects")
                try:
                    if isinstance(objects, str):
                        objects = json.loads(objects)
                    excluded = json.loads(excluded_wire) if isinstance(excluded_wire, str) else excluded_wire
                except (ValueError, RecursionError):
                    return None
                if not isinstance(objects, list) or not isinstance(excluded, list) or not all(isinstance(name, str) for name in excluded):
                    return None
                names = {item["name"] for item in objects if isinstance(item, dict) and isinstance(item.get("name"), str)}
                remaining = names.difference(excluded)
                chosen = params["excludeObjects"]
                if (isinstance(chosen, list) and len(chosen) == 1 and isinstance(chosen[0], str)
                        and chosen[0] in remaining and chosen[0] != status.get("current_object")
                        and len(remaining) > 1):
                    updated = [*excluded, chosen[0]]
                    self._apply({"excluded_objects": json.dumps(updated) if isinstance(excluded_wire, str) else updated})
            if "pause" in params and status.get("state") in (1, 5):
                self._apply({"state": 5 if params["pause"] == 1 else 1})
            if params.get("stop") == 1 and status.get("state") in (1, 5):
                self._apply({"state": 4, "printLeftTime": 0})
            if "lightSw" in params:
                self._apply({"lightSw": 1 if params["lightSw"] == 1 else 0})
            if "nozzleTempControl" in params:
                self._apply({"targetNozzleTemp": int(params["nozzleTempControl"])})
            if isinstance(params.get("bedTempControl"), dict):
                self._apply({"targetBedTemp0": int(params["bedTempControl"].get("val", 0))})
            idle = status.get("state") not in (1, 5, 9)
            for switch, percent in (("fan", "modelFanPct"), ("fanCase", "caseFanPct"),
                                    ("fanAuxiliary", "auxiliaryFanPct")):
                if switch in params:
                    on = 1 if params[switch] == 1 else 0
                    self._apply({switch: on, percent: (status.get(percent) or 100) if on else 0})
            command = params.get("gcodeCmd")
            if isinstance(command, str):
                self._on_gcode(command, idle)
            if "setFeedratePct" in params:
                self._apply({"curFeedratePct": int(params["setFeedratePct"])})
            if params.get("autohome") in ("X Y", "Z") and idle:
                homed, position = self._axes("autohome"), self._axes("curPosition")
                for axis in ("X Y" if params["autohome"] == "X Y" else "Z").split():
                    homed[axis] = 1
                    position[axis] = 0
                self._apply({"autohome": self._axes_text(homed), "curPosition": self._axes_text(position)})
            move = params.get("setPosition")
            if isinstance(move, str) and idle:
                axis, rest = move[0], move[1:].split(" ")[0]
                homed, position = self._axes("autohome"), self._axes("curPosition")
                # Klipper refuses to move an axis that was not homed, and to leave the bed.
                if homed.get(axis) == 1:
                    position[axis] = min(max(position.get(axis, 0) + float(rest), 0), 220 if axis != "Z" else 250)
                    self._apply({"curPosition": self._axes_text(position)})
            feed = params.get("feedInOrOut")
            if isinstance(feed, dict) and idle and self.boxes is not None:
                for box in self.boxes.get("materialBoxs", []):
                    for material in box.get("materials", []):
                        if "selected" in material:
                            chosen = box.get("id") == feed.get("boxId") and material.get("id") == feed.get("materialId")
                            material["selected"] = 1 if chosen and feed.get("isFeed") == 1 else 0
            edit = params.get("modifyMaterial")
            if (isinstance(edit, dict) and idle and self.boxes is not None
                    and set(edit) == {"boxId", "id", "rfid", "vendor", "type", "name", "color", "minTemp", "maxTemp", "pressure"}
                    and type(edit["minTemp"]) is float and type(edit["maxTemp"]) is float
                    and isinstance(edit["color"], str) and re.fullmatch(r"#0[0-9a-f]{6}", edit["color"], re.I)):
                for box in self.boxes.get("materialBoxs", []):
                    if box.get("id") != edit.get("boxId"):
                        continue
                    for material in box.get("materials", []):
                        if material.get("id") == edit.get("id") and material.get("editStatus") in (1, 2):
                            material.update({key: value for key, value in edit.items() if key not in ("id", "boxId")})
                            if self.profile == "k1c_cfs":
                                material["color"] = "#" + edit["color"][2:]
                            for key in ("minTemp", "maxTemp"):
                                material[key] = round(edit[key], 6)
                            material["editStatus"] = 1
            target = params.get("opGcodeFile")
            if isinstance(target, str) and target.startswith("deleteprt:"):
                self.files.pop(target[len("deleteprt:"):].rsplit("/", 1)[-1], None)
            path = None
            target = params.get("opGcodeFile")
            if isinstance(target, str) and target.startswith("printprt:"):
                path = target[len("printprt:"):]
            match = params.get("colorMatch")
            if isinstance(match, dict) and isinstance(match.get("list"), list):
                self.color_matches[match.get("path")] = match["list"]
            start = params.get("multiColorPrint")
            # A print through the CFS starts only for a file whose slots were named first.
            if isinstance(start, dict) and start.get("gcode") in self.color_matches:
                path = start["gcode"]
            if path and path.rsplit("/", 1)[-1] in self.files and status.get("state") not in (1, 5):
                self._apply({
                    **self._new_object_status(),
                    "printFileName": path, "state": 1, "deviceState": 1, "printProgress": 0,
                    "layer": 0, "TotalLayer": 120, "printJobTime": 0, "printLeftTime": 3600,
                    "usedMaterialLength": 0, "targetNozzleTemp": 220, "targetBedTemp0": 60,
                })
                if self.close_after_start:
                    return "close"
        return None

    _FAN_INDEX = {0: ("fan", "modelFanPct"), 1: ("fanCase", "caseFanPct"), 2: ("fanAuxiliary", "auxiliaryFanPct")}

    def _on_gcode(self, command, idle):
        """What a stock printer does with a line the plugin lets through. Holds the lock."""
        words = command.split()
        name = words[0]
        values = {word[0]: word[1:] for word in words[1:]}
        number = lambda letter, default=0.0: float(values[letter]) if values.get(letter) else default
        if name in ("M106", "M107"):
            switch, percent = self._FAN_INDEX[int(number("P"))]
            value = round(number("S") * 100 / 255) if name == "M106" else 0
            self._apply({switch: 1 if value else 0, percent: value})
        elif name in ("M104", "M109"):
            self._apply({"targetNozzleTemp": int(number("S"))})
        elif name in ("M140", "M190"):
            self._apply({"targetBedTemp0": int(number("S"))})
        elif name == "M220":
            self._apply({"curFeedratePct": int(number("S"))})
        elif name == "M221":
            self._apply({"curFlowratePct": int(number("S"))})
        elif not idle:
            return
        elif name in ("G90", "G91"):
            self.relative_moves = name == "G91"
        elif name in ("M84", "M18"):
            self._apply({"autohome": "X:0 Y:0 Z:0"})
        elif name == "G28":
            homed, position = self._axes("autohome"), self._axes("curPosition")
            for axis in [letter for letter in "XYZ" if letter in values] or ["X", "Y", "Z"]:
                homed[axis] = 1
                position[axis] = 0
            self._apply({"autohome": self._axes_text(homed), "curPosition": self._axes_text(position)})
        elif name in ("G0", "G1"):
            homed, position = self._axes("autohome"), self._axes("curPosition")
            for axis in "XYZ":
                if axis not in values:
                    continue
                # Klipper refuses the whole move when an axis was not homed.
                if homed.get(axis) != 1:
                    return
                target = number(axis) + (position.get(axis, 0) if self.relative_moves else 0)
                position[axis] = min(max(target, 0), 220 if axis != "Z" else 250)
            self._apply({"curPosition": self._axes_text(position)})

    def _axes(self, key):
        found = {}
        for part in str(self.status.get(key, "")).split():
            name, _, value = part.partition(":")
            try:
                found[name] = float(value)
            except ValueError:
                pass
        return found

    @staticmethod
    def _axes_text(values):
        return " ".join("%s:%s" % (axis, ("%g" % values.get(axis, 0))) for axis in ("X", "Y", "Z"))

    def _apply(self, delta):
        """Merge ``delta`` into the status and send it. The caller holds the lock."""
        changed = {key: value for key, value in delta.items() if self.status.get(key) != value}
        if not changed:
            return
        self.status.update(changed)
        text = json.dumps(changed)
        for client in list(self._clients):
            try:
                client.send(text)
            except OSError:
                pass

    def _simulate_loop(self):
        while self._running:
            time.sleep(self.tick)
            now = time.monotonic()
            with self._lock:
                self._step()
                clients = list(self._clients)
            for client in clients:
                try:
                    if client.heartbeat_open and self.drop_silent and (
                        now - client.heartbeat_sent > self.heartbeat
                    ):
                        _close(client.sock)
                    elif now - client.heartbeat_sent >= self.heartbeat:
                        client.heartbeat_sent = now
                        client.heartbeat_open = True
                        client.send(json.dumps({"ModeCode": "heart_beat"}))
                except OSError:
                    pass

    def _step(self):
        status = self.status
        delta = {}
        for current_key, target_key, room in (
            ("nozzleTemp", "targetNozzleTemp", 25.0), ("bedTemp0", "targetBedTemp0", 24.0),
        ):
            current = float(status.get(current_key) or 0)
            goal = float(status.get(target_key) or 0) or room
            if abs(current - goal) > 0.4:
                step = max(-6.0, min(9.0, (goal - current) * 0.35))
                delta[current_key] = "%.6f" % (current + step)
        if status.get("state") == 1 and status.get("printFileName"):
            progress = int(status.get("printProgress") or 0)
            total = int(status.get("TotalLayer") or 0)
            if progress < 100:
                progress += 1
                delta.update({
                    "printProgress": progress,
                    "layer": min(total, max(int(status.get("layer") or 0), progress * total // 100)),
                    "printJobTime": int(status.get("printJobTime") or 0) + 30,
                    "printLeftTime": max(0, int(status.get("printLeftTime") or 0) - 30),
                    "usedMaterialLength": int(status.get("usedMaterialLength") or 0) + 55,
                })
            else:
                delta.update({"state": 2, "printLeftTime": 0})
        if delta:
            self._apply(delta)


def _client_frame(buffer):
    """One masked client frame from ``buffer``: ``((final, opcode, payload), rest)``."""
    if len(buffer) < 2:
        return None, buffer
    first, second = buffer[0], buffer[1]
    size = second & 0x7F
    head = 2
    if size == 126:
        if len(buffer) < 4:
            return None, buffer
        size = struct.unpack_from("!H", buffer, 2)[0]
        head = 4
    elif size == 127:
        if len(buffer) < 10:
            return None, buffer
        size = struct.unpack_from("!Q", buffer, 2)[0]
        head = 10
    masked = bool(second & 0x80)
    if masked:
        head += 4
    if len(buffer) < head + size:
        return None, buffer
    payload = buffer[head:head + size]
    if masked:
        mask = buffer[head - 4:head]
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return (bool(first & 0x80), first & 0x0F, bytes(payload)), buffer[head + size:]


def _close(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


class _HttpServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    printer: "EmulatedPrinter"


class _HttpHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _reply(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        printer = self.server.printer
        if self.path == "/info":
            self._reply(200, {"model": printer.info_model, "mac": "02:00:00:00:00:01"})
        else:
            # A stock K1C answers its root with a bare 404 page.
            self._reply(404, b"<html><body><h1>404</h1></body></html>", "text/html")

    def do_POST(self):
        printer = self.server.printer
        path = urllib.parse.urlsplit(self.path).path
        if not path.startswith("/upload/"):
            self._reply(404, {"error": "not found"})
            return
        name = urllib.parse.unquote(path[len("/upload/"):])
        length = int(self.headers.get("Content-Length") or 0)
        boundary = ""
        for part in (self.headers.get("Content-Type") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == "boundary":
                boundary = value.strip('"')
        body = self.rfile.read(length) if 0 < length <= 256 * 1024 * 1024 else b""
        content = _multipart_file(body, boundary)
        if not name or "/" in name or content is None:
            self._reply(400, {"error": "bad upload"})
            return
        with printer._lock:
            printer.files[name] = len(content)
            printer.uploads[name] = content
        self._reply(200, {"code": 200})


def _multipart_file(body, boundary):
    """The bytes of the part named ``file`` in a multipart body, or ``None``."""
    if not boundary:
        return None
    for part in body.split(b"--" + boundary.encode("ascii")):
        head, separator, content = part.partition(b"\r\n\r\n")
        if separator and b'name="file"' in head:
            return content[:-2] if content.endswith(b"\r\n") else content
    return None


_CAMERA_PAGE = b"""<!doctype html><meta charset="utf-8"><title>Emulated camera</title>
<style>html,body{margin:0;height:100%;background:#0b0d10;overflow:hidden}
.bed{position:absolute;inset:0;background:repeating-linear-gradient(90deg,#14181d 0 38px,#171c22 38px 40px)}
.head{position:absolute;top:38%;left:0;width:64px;height:40px;border-radius:5px;background:#3a4450;
animation:run 3.2s ease-in-out infinite alternate}
.tag{position:absolute;left:10px;bottom:8px;font:12px system-ui;color:#7f8b98}
@keyframes run{to{left:calc(100% - 64px)}}</style>
<div class="bed"></div><div class="head"></div><div class="tag">emulated camera</div>
"""


class _CameraHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(_CAMERA_PAGE)))
        self.end_headers()
        self.wfile.write(_CAMERA_PAGE)


def main():
    parser = argparse.ArgumentParser(description="Run a stand-in Creality printer on this computer")
    parser.add_argument("--profile", choices=PROFILES, default="k1c_cfs")
    parser.add_argument("--ws-port", type=int, default=9999)
    parser.add_argument("--http-port", type=int, default=8980)
    parser.add_argument("--camera-port", type=int, default=None,
                        help="serve a moving test picture here (a printer uses 8000)")
    parser.add_argument("--printing", action="store_true", help="start in the middle of a print")
    args = parser.parse_args()
    printer = EmulatedPrinter(args.profile, args.ws_port, args.http_port, args.camera_port,
                              tick=1.0)
    if args.printing:
        printer.begin_print()
    printer.start()
    print("channel   ws://127.0.0.1:%d" % printer.ws_port)
    print("http      http://127.0.0.1:%d" % printer.http_port)
    if printer.camera_port:
        print("camera    http://127.0.0.1:%d" % printer.camera_port)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        printer.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
