# /// script
# requires-python = ">=3.12"
# dependencies = []
#
# [tool.orcaslicer.plugin]
# id = "creality-connect"
# name = "Creality Connect"
# description = "Device screen for Creality printers on stock firmware: print state, temperatures, CFS slots, files and camera, with a Creality Print, Mainsail or Fluidd look."
# author = "FilamentHub"
# version = "0.0.2"
# ///
"""Creality Connect - a device screen for Creality printers in OrcaSlicer.

The printer screen can be opened as a tab or a separate window. The optional
CFS printer agent supplies OrcaSlicer's native filament sync from the printer
selected in Prepare, independently of either screen.

How it is put together:

* ``creality_connect_ui/`` is the screen: a page that reads the printer's
  messages (``protocol.js``) and draws them in one of three looks
  (``app.js``, ``panels.js``, ``look_*.js``, ``start.js`` and the CSS files).
* On the plugin's own tab the page has no network of its own for the channel:
  this module keeps the printer's WebSocket open on one worker thread
  (``PrinterSession``) and passes messages both ways. Every request from the
  page is checked by ``checked_request`` before it is written.
* The same page is also saved as a file in the plugin's folder. OrcaSlicer's
  own Device tab opens it when its address is put into the printer's
  "Device UI" setting; there the page talks to the printer by itself.

Printer discovery reads the print host and host type from printer presets.
Native filament sync also reads the selected printer's model, port and the
project's selected material names, types, vendors and preset IDs.
The explicit CFS setup action can assign its agent to the current printer
preset through Orca's editor after confirmation. Saving remains in Orca.

Host API used (pages and scripts on OrcaSlicer 2.5, printer agent on v2.5.2):
``orca.plugin``, ``orca.base``, ``orca.register_capability``,
``orca.request_permissions``, ``orca.ExecutionResult``,
``orca.pages.PagesPluginCapabilityBase``, ``orca.script.ScriptPluginCapabilityBase``,
``orca.PythonPluginBase.get_config``,
``orca.host.app_info``, ``orca.host.preset_bundle``, ``orca.host.plugin.storage``,
``orca.host.ui.create_window``, ``orca.host.ui.message``,
``orca.host.preset.printer.begin_update`` with ``PresetTransaction.set`` and
``PresetTransaction.commit``, ``orca.printer_agent.PrinterAgentBase``.
"""

import errno
import json
import os
import pathlib
import queue
import re
import threading
import time
import urllib.parse
from xml.etree import ElementTree

import orca

# BEGIN CC_DRIVER
from creality_connect_driver import (
    CC_HEARTBEAT_REPLY,
    CC_WS_PORT,
    ChannelError,
    PrinterChannel,
    RequestRejected,
    TimelapseDownloadError,
    address_text,
    camera_answer,
    CameraOfferRejected,
    checked_request,
    current_gcode_job,
    download_timelapse,
    history_ids,
    is_heartbeat,
    material_write_request,
    may_reach,
    native_file_list,
    native_print_state,
    normalize_excluded_objects,
    object_job,
    parse_message,
    print_control_job,
    printer_address,
    probe_connection,
    read_filament_plan,
    reset_print_identity,
    rfid_refresh_reply,
)
# END CC_DRIVER

# BEGIN CC_JOBS
from creality_connect_jobs import NativeJobError, prepare_gcode, safe_gcode_basename, upload_gcode
# END CC_JOBS

# BEGIN CC_LOCAL_HTTP
from creality_connect_local_http import DeviceCameraServer
# END CC_LOCAL_HTTP

PLUGIN_VERSION = "0.0.2"
_BUILD_ID = ""
PAGE_NAME = "Creality Connect"
CREALITY_HOST_TYPE = "crealityprint"
NATIVE_CFS_AGENT_ID = "creality-connect-cfs"
# Orca stores the bound printer's type and blocks Send unless it equals the model_id of the
# profile's vendor model. Plugins cannot read that id (it is not the printer_model name, and it
# changed between releases), so the agent reports an empty type: Orca then treats the model as
# unknown and only adds a "verify the printer preset" note to the send dialog.
UNKNOWN_PRINTER_TYPE = ""
THEMES = ("creality", "mainsail", "fluidd")
DEFAULT_THEME = "creality"
DEVICE_PAGE_FILE = "creality-connect-device.html"
_DEVICE_SETTINGS_FILE = "creality-connect-device-http.json"
_DEVICE_OWNER_LOCK = threading.Lock()
_DEVICE_OWNER = None
ICON_FILE = "creality-connect.svg"
SETTINGS_FILE = "creality-connect-settings.json"
# A screen nobody looks at sends no sign of life; its connection is closed after this long.
IDLE_SECONDS = 75.0
RETRY_SECONDS = (1.0, 2.0, 4.0, 8.0, 15.0)
# A connection that lasted this long was a working one; a shorter one counts as a failure,
# so a printer that accepts and at once closes is not asked again every second.
STABLE_SECONDS = 10.0
PERMISSION_WAIT_SECONDS = 4.0
PERMISSION_TRIES = 8
# Request replies do not belong to the printer status snapshot.
_TRANSIENT_KEYS = frozenset({"retGcodeFileInfo", "retGcodeFileInfo2", "retMaterials", "modifyMaterial",
                             "historyList", "elapseVideoList"})
_OBJECT_KEYS = ("objects", "current_object", "excluded_objects")
_FILE_REQUESTS = frozenset({"opGcodeFile", "colorMatch", "multiColorPrint"})
_RESOURCE_REVISIONS = iter(range(1, 2**53))
_RESOURCE_REVISION_LOCK = threading.Lock()
_NATIVE_REPLY_TIMEOUT = 6
_NATIVE_START_TIMEOUT = 20
_NATIVE_QUERY_FILES = {"method": "get", "params": {"reqGcodeFile": 1}}
_NATIVE_QUERY_SLOTS = {"method": "get", "params": {"boxsInfo": 1}}

ORCA_UI_LOCALES = (
    "ca", "cs", "de", "en", "es", "eu", "fr", "hu", "it", "ja", "ko",
    "lt", "nl", "pl", "pt_BR", "ru", "sv", "th", "tr", "uk", "vi",
    "zh_CN", "zh_TW",
)
_LOCALE_ALIASES = {"zh": "zh_CN", "zh_hans": "zh_CN", "zh_hans_cn": "zh_CN",
                   "zh_hant": "zh_TW", "zh_hant_tw": "zh_TW"}
# The texts and the page files sit next to this module, in the source tree and in the wheel.
_SOURCE_DIR = pathlib.Path(__file__).resolve().parent

_ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="#1ec760" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/>'
    '<path d="M7.5 8h9M12 8v4.5l-2 2.5h4l-2-2.5"/><path d="M7.5 18h9"/></svg>'
)


# --------------------------------------------------------------------------- #
# Language and texts
# --------------------------------------------------------------------------- #
def normalize_language(language):
    token = str(language or "").strip().replace("-", "_").lower()
    if not token:
        return ""
    if token in _LOCALE_ALIASES:
        return _LOCALE_ALIASES[token]
    canonical = {locale.lower(): locale for locale in ORCA_UI_LOCALES}
    return canonical.get(token) or canonical.get(token.split("_", 1)[0], "en")


def host_language(fallback="en"):
    """OrcaSlicer's interface language; reads host state, so call it on the UI thread."""
    try:
        info = orca.host.app_info()
        return normalize_language(info.get("language")) or fallback
    except Exception:
        return fallback


def load_catalogs():
    catalogs = {}
    for path in sorted((_SOURCE_DIR / "creality_connect_locales").glob("*.json")):
        try:
            catalogs[path.stem] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    catalogs.setdefault("en", {})
    return catalogs


UI_TEXTS = load_catalogs()


def ui_strings(language):
    """Every text of the screen in ``language``, English where a translation is missing."""
    locale = normalize_language(language) or "en"
    strings = dict(UI_TEXTS["en"])
    strings.update(UI_TEXTS.get(locale.split("_", 1)[0], {}))
    strings.update(UI_TEXTS.get(locale, {}))
    return strings


# --------------------------------------------------------------------------- #
# The page
# --------------------------------------------------------------------------- #
def _asset(name):
    return (_SOURCE_DIR / "creality_connect_ui" / name).read_text(encoding="utf-8")


# The page script and its styles, in the order they are put together.
SCRIPT_PARTS = ("app.js", "panels.js", "look_creality.js", "look_mainsail.js", "look_fluidd.js", "start.js")
STYLE_PARTS = ("app.css", "look_creality.css", "look_mainsail.css", "look_fluidd.css")


def render_page(mode, language, theme, page_code="", connections=None, device_camera=None):
    """The whole screen as one HTML document; ``mode`` is ``bridge`` or ``direct``.

    ``page_code`` is the code the plugin expects on every message from this
    copy of the page; the saved page has none, there is no plugin behind it.
    """
    boot = {
        "code": page_code,
        "mode": mode,
        "version": PLUGIN_VERSION,
        "build": _BUILD_ID,
        "locale": (normalize_language(language) or "en").replace("_", "-"),
        "connections": connections or {},
        "theme": theme if theme in THEMES else DEFAULT_THEME,
        "strings": ui_strings(language),
    }
    if device_camera is not None:
        boot["deviceCamera"] = device_camera
    # No "<" is left in the JSON, so no text can end the script element that carries it.
    boot_json = json.dumps(boot, ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")
    page = _asset("page.html")
    for marker, content in (
        ("/*CC_CSS*/", "\n".join(_asset(name) for name in STYLE_PARTS)),
        ("/*CC_PROTOCOL*/", _asset("protocol.js")),
        ("/*CC_APP*/", "\n".join(_asset(name) for name in SCRIPT_PARTS)),
        ("/*CC_BOOT*/", boot_json),
    ):
        if page.count(marker) != 1:
            raise ValueError("page template marker %s is missing or repeated" % marker)
        page = page.replace(marker, content)
    return page


# --------------------------------------------------------------------------- #
# The plugin's own folder: settings, the icon and the saved page
# --------------------------------------------------------------------------- #
def storage_dir():
    """The plugin's folder inside OrcaSlicer's data, or ``None`` on a host without one.

    The host answers only from inside a plugin callback.
    """
    try:
        root = orca.host.plugin.storage()
    except Exception:
        return None
    return pathlib.Path(root) if isinstance(root, str) and root else None


def write_if_changed(path, text):
    """Write ``text`` unless the file already holds it. Returns whether the file is there."""
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
        return True
    except (OSError, UnicodeError):
        return False


_PORT_OPTIONS = {"wsPort": 9999, "webrtcPort": 8000, "mjpegPort": 8080, "moonrakerPort": 7125}
_CAMERA_MODES = ("auto", "webrtc", "mjpeg", "custom")
_CAMERA_URL_MAX = 2048
_SETTINGS_LOCK = threading.Lock()


def custom_camera_url(value):
    """An http(s) stream address the owner runs for the printer, or None.

    The page only shows it as an image; nothing in the plugin connects to it.
    Credentials in the address are refused: they would be written to the
    settings and the Device tab page.
    """
    if (not isinstance(value, str) or not 0 < len(value) <= _CAMERA_URL_MAX
            or any(ord(char) <= 32 or ord(char) == 127 for char in value)):
        return None
    try:
        parts = urllib.parse.urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if (parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc
            or port == 0 or parts.fragment):
        return None
    return value


def normalize_connection_options(data):
    """Keep only valid overrides. Default ports never differ between saved pages."""
    if not isinstance(data, dict):
        return {}
    options = {}
    for field, default in _PORT_OPTIONS.items():
        value = data.get(field)
        if type(value) is int and 0 < value <= 65535 and value != default:
            options[field] = value
    mode = data.get("cameraMode")
    url = custom_camera_url(data.get("cameraUrl"))
    if mode == "custom":
        if url:
            options["cameraMode"] = mode
            options["cameraUrl"] = url
    elif mode in _CAMERA_MODES[1:]:
        options["cameraMode"] = mode
    return options


def connection_options(settings, address):
    stored = settings.get("connections", {}).get(address, {})
    return {**_PORT_OPTIONS, "cameraMode": "auto", **normalize_connection_options(stored)}


def load_settings(root):
    settings = {"theme": DEFAULT_THEME, "address": "", "name": ""}
    if root is None:
        return settings
    try:
        saved = json.loads((root / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(saved, dict):
        return settings
    if isinstance(saved.get("connections"), dict):
        connections = {}
        for key, value in saved["connections"].items():
            target = printer_address(key)
            options = normalize_connection_options(value)
            if target is not None and options:
                connections[address_text(target)] = options
        if connections:
            settings["connections"] = connections
    if saved.get("theme") in THEMES:
        settings["theme"] = saved["theme"]
    address = printer_address(saved.get("address"))
    if address is not None:
        settings["address"] = address_text(address)
        settings["name"] = str(saved.get("name") or "")[:120]
    return settings


def _device_camera_exchange(host, sdp, port, route_candidate, cancel_event=None):
    try:
        if cancel_event is None:
            return camera_answer(host, sdp, port if port != 8000 else None, route_candidate=route_candidate)
        return camera_answer(host, sdp, port if port != 8000 else None, route_candidate=route_candidate,
                             cancel_event=cancel_event)
    except CameraOfferRejected:
        result = {"offerRejected": True}
        if route_candidate:
            result.update(canRouteCandidate=True, routeCandidateApplied=True)
        return result
    except ValueError:
        return {}


class _DevicePageService:
    """The primary screen owns one listener and a registry without credentials."""

    def __init__(self, root, language):
        self.root = root
        self.language = language
        self.lock = threading.Lock()
        self.listener = None
        self.error = ""
        self.stopped = False
        self.port = 0
        self.profiles = {}
        try:
            saved = json.loads((root / _DEVICE_SETTINGS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict):
            return
        port, profiles = saved.get("port"), saved.get("profiles")
        if type(port) is not int or not 1024 <= port <= 65535 or not isinstance(profiles, dict):
            return
        self.port = port
        self.language = normalize_language(saved.get("language")) or self.language
        for profile_id, record in profiles.items():
            if len(self.profiles) >= 64:
                break
            if not re.fullmatch(r"[0-9a-f]{32}", profile_id) or not isinstance(record, dict):
                continue
            target = printer_address(record.get("address"))
            if target is not None:
                self.profiles[profile_id] = {"address": address_text(target), "name": str(record.get("name") or "")[:120]}

    def _start(self, port=None):
        if self.stopped:
            return False
        if self.listener is None:
            listener = None
            try:
                listener = DeviceCameraServer(self.port if port is None else port, self.page, self.exchange)
                listener.start()
            except (OSError, RuntimeError) as error:
                if listener is not None:
                    listener.stop()
                if (getattr(error, "errno", None) in (errno.EADDRINUSE, 10048)
                        or getattr(error, "winerror", None) == 10048):
                    self.error = "port_busy"
                else:
                    self.error = "permission" if isinstance(error, PermissionError) else "unavailable"
                return False
            self.listener = listener
            self.error = ""
        return True

    def start_saved(self):
        with self.lock:
            if self.profiles:
                self._start()

    def stop(self):
        with self.lock:
            listener, self.listener = self.listener, None
            self.stopped = True
        if listener is not None:
            listener.stop()

    def url(self, settings, *, create=False, language=None, replace_port=False):
        address = settings["address"]
        if not address:
            return ""
        unused_listener = None
        url = ""
        with self.lock:
            if language:
                self.language = language
            if replace_port and (self.error != "port_busy" or self.listener is not None or not self.port):
                return ""
            profile_id = next((key for key, record in self.profiles.items() if record["address"] == address), "")
            is_new = not profile_id
            if is_new and (not create or len(self.profiles) >= 64):
                return ""
            if create and not self._start(0 if replace_port else None):
                return ""
            if self.listener is None:
                return ""
            if is_new or replace_port:
                profile_id = profile_id or os.urandom(16).hex()
                record = {"address": address, "name": settings["name"]}
                profiles = dict(self.profiles, **{profile_id: record})
                port = self.listener.server_address[1]
                data = json.dumps({"port": port, "profiles": profiles, "language": self.language},
                                  ensure_ascii=False, indent=2) + "\n"
                if write_if_changed(self.root / _DEVICE_SETTINGS_FILE, data):
                    self.port = port
                    self.profiles = profiles
                else:
                    self.error = "port_busy" if replace_port else "unavailable"
                    if replace_port or not self.profiles:
                        unused_listener, self.listener = self.listener, None
            if self.listener is not None and profile_id in self.profiles:
                url = self.listener.origin + "/device/" + profile_id
        if unused_listener is not None:
            unused_listener.stop()
        return url

    def page(self, profile_id, key):
        with self.lock:
            record = None if self.stopped else self.profiles.get(profile_id)
            language = self.language
        if record is None or key is None:
            return record is not None or None
        settings = load_settings(self.root)
        address = record["address"]
        connections = {address: connection_options(settings, address)}
        return render_page("direct", language, settings["theme"], connections=connections,
                           device_camera={**record, "key": key})

    def exchange(self, profile_id, sdp, route_candidate, cancel_event):
        with self.lock:
            record = None if self.stopped else self.profiles.get(profile_id)
        if record is None:
            return {}
        address = record["address"]
        target = printer_address(address)
        port = connection_options(load_settings(self.root), address)["webrtcPort"]
        return _device_camera_exchange(target[0], sdp, port, route_candidate, cancel_event)


def _device_service(root):
    with _DEVICE_OWNER_LOCK:
        if _DEVICE_OWNER is not None and _DEVICE_OWNER[1].root == root:
            return _DEVICE_OWNER[1]
    return None


def orca_printers():
    """Creality printers of OrcaSlicer's printer profiles; call it on the UI thread.

    Reads each profile's name and two of its settings, ``host_type`` and
    ``print_host``, and nothing else: no keys, no passwords.
    """
    found = []
    seen = set()
    try:
        printers = orca.host.preset_bundle().printers
        count = printers.size()
    except Exception:
        return found
    for index in range(count):
        try:
            preset = printers.preset(index)
            host_type = str(preset.config_value("host_type") or "").strip().lower()
            if host_type != CREALITY_HOST_TYPE:
                continue
            address = printer_address(preset.config_value("print_host"))
            name = str(preset.name)
        except Exception:
            continue
        if address is None or address in seen:
            continue
        seen.add(address)
        found.append({"name": name, "address": address_text(address)})
    return found


CFS_CATALOG_LIMIT = 512


def _catalog_text(value, limit):
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]", value):
        return ""
    value = value.strip()
    return value if len(value.encode("utf-16-le", errors="surrogatepass")) <= limit * 2 else ""


def _catalog_temperature(value):
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 24 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
            return None
        value = float(value)
    if type(value) not in (int, float) or not 0 <= value <= 350 + 1e-8:
        return None
    integer = round(value)
    # The firmware adds this epsilon when it encodes whole temperatures.
    return integer if value in (integer, integer + 1e-8) else None


def _catalog_profile(source, kind, brand, name, minimum, maximum):
    kind = _catalog_text(kind, 40)
    vendor = _catalog_text(brand, 40)
    name = _catalog_text(name, 60)
    if not name or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. +\-]{0,39}", kind):
        return None
    minimum = _catalog_temperature(minimum)
    maximum = _catalog_temperature(maximum)
    if minimum is not None and maximum is not None and minimum > maximum:
        minimum = maximum = None
    return {"source": source, "type": kind, "vendor": vendor, "name": name,
            "minTemp": minimum, "maxTemp": maximum}


def _catalog_unique(profiles):
    seen = set()
    chosen = []
    for profile in profiles:
        if profile is None:
            continue
        key = tuple(profile.values())
        if key not in seen:
            seen.add(key)
            chosen.append(profile)
            if len(chosen) == CFS_CATALOG_LIMIT:
                break
    return chosen


def printer_filament_catalog(raw):
    """Read the flat retMaterials list from the Creality Print LAN protocol."""
    if not isinstance(raw, list):
        return None
    profiles = []
    for item in raw[:CFS_CATALOG_LIMIT]:
        base = item.get("base") if isinstance(item, dict) else None
        if isinstance(base, dict):
            profiles.append(_catalog_profile("printer", base.get("meterialType"), base.get("brand"),
                                             base.get("name"), base.get("minTemp"), base.get("maxTemp")))
    return _catalog_unique(profiles)


def _preset_text(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    return value[1:-1] if value.startswith('"') and value.endswith('"') else value


def orca_filament_choices():
    """Read only the draft fields supplied by visible and compatible Orca presets."""
    try:
        filaments = orca.host.preset_bundle().filaments
        count = filaments.size()
    except Exception:
        return []

    def visible_profiles():
        for index in range(count):
            try:
                preset = filaments.preset(index)
                if not preset.is_visible or not preset.is_compatible:
                    continue
                yield _catalog_profile(
                    "orca", _preset_text(preset.config_value("filament_type")),
                    _preset_text(preset.config_value("filament_vendor")), preset.name,
                    preset.config_value("nozzle_temperature_range_low"),
                    preset.config_value("nozzle_temperature_range_high"),
                )
            except Exception:
                continue

    return _catalog_unique(visible_profiles())


# --------------------------------------------------------------------------- #
# One printer's channel on a worker thread
# --------------------------------------------------------------------------- #
def _request_resource(params):
    if "feedInOrOut" in params or "refreshBox" in params:
        return "slots"
    if _FILE_REQUESTS.intersection(params):
        return "files"
    return None


def _slot_fingerprint(info):
    """Keep spool identity and presence independent of level and climate telemetry."""
    boxes = info.get("materialBoxs") if isinstance(info, dict) else None
    if not isinstance(boxes, list):
        return None
    fingerprint = []
    for box in boxes:
        if not isinstance(box, dict):
            continue
        materials = box.get("materials")
        slots = []
        if isinstance(materials, list):
            slots = [(slot.get("state") not in (None, 0, "0"),
                      *(slot.get(key) for key in ("id", "rfid", "type", "vendor", "name", "color")))
                     for slot in materials if isinstance(slot, dict)]
        fingerprint.append((box.get("id"), box.get("type"), box.get("state"), slots))
    return fingerprint


def _has_rfid_spool_list(info):
    boxes = info.get("materialBoxs") if isinstance(info, dict) else None
    return isinstance(boxes, list) and all(
        isinstance(box, dict) and "id" in box and "type" in box and (
            "materials" not in box or isinstance(box["materials"], list)
            and all(isinstance(slot, dict) for slot in box["materials"])
        ) for box in boxes
    )


class _NativeSnapshot:
    __slots__ = ("epoch", "peer", "files_sequence", "files", "slots_sequence", "state_sequence",
                 "filename_sequence", "filenames", "status")

    def __init__(self, epoch, peer, files_sequence, files, slots_sequence, state_sequence,
                 filename_sequence, filenames, status):
        self.epoch = epoch
        self.peer = peer
        self.files_sequence = files_sequence
        self.files = files
        self.slots_sequence = slots_sequence
        self.state_sequence = state_sequence
        self.filename_sequence = filename_sequence
        self.filenames = filenames
        self.status = status


class _NativeWireRequest:
    """Job-thread request written only by the worker that owns this wire."""

    def __init__(self, epoch, payloads, guard=None, replay=None):
        self.epoch = epoch
        self.payloads = payloads
        self.guard = guard
        self.replay = replay
        self.done = threading.Event()
        self.error = None
        self.sequence = None
        self._lock = threading.Lock()
        self._cancelled = False
        self._start_attempted = False

    def claim(self, starting):
        with self._lock:
            if self._cancelled:
                raise NativeJobError("cancelled")
            self._start_attempted = starting

    def abort(self):
        with self._lock:
            self._cancelled = True
            return self._start_attempted


class PrinterSession:
    """Keeps a printer's channel open and passes its messages to ``deliver``.

    ``deliver(session, message)`` gets ``{"type": "link", ...}`` when the
    connection changes and ``{"type": "frame", "data": ...}`` for each message;
    it is called from the worker thread. The session ends by itself when
    ``keep_alive`` has not been called for ``IDLE_SECONDS``.
    """

    def __init__(self, host, deliver, port=CC_WS_PORT, idle_seconds=IDLE_SECONDS,
                 retry_seconds=RETRY_SECONDS, permission_wait=PERMISSION_WAIT_SECONDS,
                 stable_seconds=STABLE_SECONDS, slot_refresh_seconds=0, native_jobs=False):
        self.host = host
        self.port = port
        self._stable_seconds = stable_seconds
        self._slot_refresh_seconds = slot_refresh_seconds
        self._native_jobs = native_jobs
        self._epoch = 0
        self._peer = None
        self._frame_sequence = 0
        self._file_query_sequence = None
        self._files_sequence = 0
        self._files = None
        self._slots_sequence = 0
        self._state_sequence = self._filename_sequence = 0
        self._filenames = ()
        self.state = "connecting"
        self.reason = ""
        self._deliver = deliver
        self._idle_seconds = idle_seconds
        self._retry_seconds = retry_seconds
        self._permission_wait = permission_wait
        self._outbox = queue.SimpleQueue()
        self._rfid_phase = ""
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._status = {}
        self._history_ids = frozenset()
        self._resource_revisions = {}
        self._resource_fingerprints = {}
        self._channel = None
        self._thread = None
        self._alive_until = time.monotonic() + idle_seconds

    def start(self):
        thread = threading.Thread(target=self._run, name="creality-connect", daemon=True)
        self._thread = thread
        thread.start()

    def stop(self):
        """Ask the worker to end and drop the connection. Does not wait.

        It is called on OrcaSlicer's UI thread, and a worker that is still
        trying to reach a printer that does not answer would hold it up. The
        worker sends nothing more once this has been called.
        """
        self._stop.set()
        channel = self._channel
        if channel is not None:
            channel.close()

    def running(self):
        thread = self._thread
        return thread is not None and thread.is_alive() and not self._stop.is_set()

    def keep_alive(self):
        self._alive_until = time.monotonic() + self._idle_seconds

    def snapshot(self):
        with self._lock:
            return dict(self._status)

    def native_snapshot(self):
        with self._lock:
            return _NativeSnapshot(self._epoch, self._peer, self._files_sequence, self._files,
                                   self._slots_sequence, self._state_sequence,
                                   self._filename_sequence, self._filenames, dict(self._status))

    def native_request(self, epoch, *payloads, guard=None):
        request = _NativeWireRequest(epoch, payloads, guard)
        self._outbox.put(request)
        return request

    def native_replay(self, epoch, command, sequence_id):
        self._outbox.put(_NativeWireRequest(epoch, (), replay=(command, sequence_id)))

    def _write_native(self, channel, request):
        try:
            if request.replay is not None:
                if self._stop.is_set() or request.epoch != self._epoch or channel is not self._channel:
                    return
                command, sequence_id = request.replay
                self._deliver(self, {"type": "native_replay", "command": command, "sequence_id": sequence_id})
                return
            for index, payload in enumerate(request.payloads):
                with self._lock:
                    status = dict(self._status)
                    files = self._files
                    if self._stop.is_set() or request.epoch != self._epoch or channel is not self._channel:
                        raise NativeJobError("not_connected")
                if request.guard is not None:
                    request.guard(status, files)
                checked = checked_request(payload, status)
                if self._stop.is_set():
                    raise NativeJobError("cancelled")
                request.claim(request.guard is not None and index == len(request.payloads) - 1)
                request.sequence = self._frame_sequence
                if "reqGcodeFile" in checked["params"]:
                    self._file_query_sequence = request.sequence
                channel.send_json(checked)
        except NativeJobError as error:
            request.error = error
        except RequestRejected as error:
            request.error = NativeJobError("printer_busy" if error.code == "busy" else "cfs_mapping")
        except ChannelError:
            request.error = NativeJobError("start_uncertain" if request.abort() else "not_connected")
            raise
        finally:
            request.done.set()

    def request(self, payload, expected_object_job=None, expected_job=None, expected_resource_revision=None,
                cfs_request_id=None):
        """Queue a request for the printer; raises ``RequestRejected``."""
        with self._lock:
            status = dict(self._status)
            current_history = self._history_ids
            revisions = dict(self._resource_revisions)
        checked = checked_request(payload, status, current_history=current_history)
        if self.state != "online" or not self.running():
            raise RequestRejected("not_connected")
        params = checked["params"]
        resource = _request_resource(params)
        if resource and (type(expected_resource_revision) is not int or expected_resource_revision != revisions.get(resource)):
            raise RequestRejected("bad_value")
        job = None
        if "excludeObjects" in params:
            job = object_job(status)
            expected_job = expected_object_job
        elif "pause" in params or "stop" in params:
            job = print_control_job(params, status)
        if job is not None and (
            not isinstance(expected_job, list) or expected_job != list(job) or isinstance(expected_job[2], bool)
        ):
            raise RequestRejected("bad_value")
        self._outbox.put((checked, job, expected_resource_revision if resource else None, cfs_request_id))

    # -- worker thread ----------------------------------------------------

    def _set(self, state, reason=""):
        self.state = state
        self.reason = reason
        self._deliver(self, {"type": "link", "state": state, "reason": reason})

    def _idle(self):
        return time.monotonic() > self._alive_until

    def _wait(self, seconds):
        """Sleep, waking early to stop. Returns whether the session should go on."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._stop.wait(0.1) or self._idle():
                return False
        return not self._stop.is_set()

    def _retry_wait(self, failures):
        return self._wait(self._retry_seconds[min(failures, len(self._retry_seconds) - 1)])

    def _drop_queued(self):
        """Forget requests that were not written; tell the page when there were any."""
        dropped = False
        while True:
            try:
                item = self._outbox.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, _NativeWireRequest):
                item.error = NativeJobError("not_connected")
                item.done.set()
            else:
                dropped = True
        if dropped and not self._stop.is_set():
            self._deliver(self, {"type": "rejected", "code": "not_connected"})

    def _run(self):
        failures = 0
        denials = 0
        try:
            while not self._stop.is_set() and not self._idle():
                self._set("connecting")
                channel = PrinterChannel(self.host, self.port)
                try:
                    channel.open()
                except ChannelError as error:
                    if self._stop.is_set():
                        break
                    if error.code == "permission":
                        # OrcaSlicer is asking the person; an answer makes the next try work.
                        denials += 1
                        if denials > PERMISSION_TRIES:
                            self._set("denied")
                            return
                        self._set("permission")
                        if not self._wait(self._permission_wait):
                            break
                        continue
                    self._set("offline", error.code)
                    if not self._retry_wait(failures):
                        break
                    failures += 1
                    continue
                self._channel = channel
                if self._stop.is_set():
                    channel.close()
                    break
                denials = 0
                self._rfid_phase = ""
                with self._lock:
                    self._status = {}
                    self._epoch += 1
                    self._peer = channel.peer_ip() if self._native_jobs else None
                    self._file_query_sequence = None
                    self._files_sequence = self._slots_sequence = 0
                    self._state_sequence = self._filename_sequence = 0
                    self._filenames = ()
                    self._files = None
                    self._history_ids = frozenset()
                    self._resource_revisions.clear()
                    self._resource_fingerprints.clear()
                self._set("online")
                opened = time.monotonic()
                reason = "closed"
                try:
                    self._pump(channel)
                except ChannelError as error:
                    reason = error.code
                except Exception:
                    # Something this code did not foresee in a message: start over, do not die.
                    reason = "protocol"
                finally:
                    self._channel = None
                    channel.close()
                    # A command meant for this connection is never written to the next one.
                    self._drop_queued()
                if self._stop.is_set() or self._idle():
                    break
                if time.monotonic() - opened >= self._stable_seconds:
                    failures = 0
                self._set("offline", reason)
                if not self._retry_wait(failures):
                    break
                failures += 1
        finally:
            if self.state != "denied":
                self.state = "idle"
                if not self._stop.is_set():
                    # The screen was left alone; it reconnects with its next sign of life.
                    self._deliver(self, {"type": "link", "state": "idle", "reason": ""})
            self._stop.set()

    def _pump(self, channel):
        if self._native_jobs:
            self._write_native(channel, _NativeWireRequest(self._epoch, (_NATIVE_QUERY_FILES,)))
        next_slots = 0
        catalog_until = 0.0
        while not self._stop.is_set() and not self._idle():
            if self._slot_refresh_seconds and time.monotonic() >= next_slots:
                channel.send_json({"method": "get", "params": {"boxsInfo": 1}})
                next_slots = time.monotonic() + self._slot_refresh_seconds
            while not self._stop.is_set():
                try:
                    item = self._outbox.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, _NativeWireRequest):
                    self._write_native(channel, item)
                    continue
                request, job, resource_revision, cfs_request_id = item
                if job is not None:
                    status = self.snapshot()
                    excluding = "excludeObjects" in request["params"]
                    try:
                        current_job = object_job(status) if excluding else print_control_job(request["params"], status)
                        if current_job != job:
                            raise RequestRejected("bad_value")
                        checked_request(request, status)
                    except RequestRejected as error:
                        rejection = {"type": "rejected", "code": error.code}
                        if not excluding:
                            rejection["request"] = "jobControl"
                        self._deliver(self, rejection)
                        continue
                    # Require a firmware update before accepting a second exclusion.
                    if excluding:
                        with self._lock:
                            self._status.pop("excluded_objects", None)
                if "modifyMaterial" in request["params"]:
                    try:
                        if self._rfid_phase:
                            raise RequestRejected("rfid_preloading")
                        request = material_write_request(request["params"]["modifyMaterial"], self.snapshot())
                    except RequestRejected as error:
                        self._deliver(self, {"type": "rejected", "code": error.code, "request": "modifyMaterial"})
                        continue
                if resource_revision is not None:
                    resource = _request_resource(request["params"])
                    try:
                        if resource == "slots" and self._rfid_phase:
                            raise RequestRejected("rfid_preloading")
                        if self._resource_revisions.get(resource) != resource_revision:
                            raise RequestRejected("bad_value")
                        checked_request(request, self.snapshot())
                    except RequestRejected as error:
                        rejection = {"type": "rejected", "code": error.code, "request": "resourceControl"}
                        if cfs_request_id is not None:
                            rejection["cfsRequestId"] = cfs_request_id
                        self._deliver(self, rejection)
                        continue
                deleting = request["params"].get("deleteHistory")
                if deleting:
                    with self._lock:
                        current_history = self._history_ids
                    try:
                        checked_request(request, current_history=current_history)
                    except RequestRejected as error:
                        self._deliver(self, {"type": "rejected", "code": error.code, "request": "deleteHistory"})
                        continue
                    with self._lock:
                        self._history_ids = frozenset()
                if self._stop.is_set():
                    break
                channel.send_json(request)
                if "reqMaterials" in request["params"]:
                    catalog_until = time.monotonic() + 6.5
                if "refreshBox" in request["params"]:
                    self._rfid_phase = "reply"
                    if cfs_request_id is not None:
                        self._deliver(self, {"type": "rfid_refresh_sent", "cfsRequestId": cfs_request_id})
                if deleting:
                    self._deliver(self, {"type": "history_delete_sent", "id": deleting[0]})
            # Yield to queued controls promptly even when the printer is quiet.
            text = channel.receive(0.10)
            if text is None:
                continue
            message = parse_message(text)
            if message is None:
                continue
            if is_heartbeat(message):
                channel.send_text(CC_HEARTBEAT_REPLY)
                continue
            fingerprints = {}
            if "retGcodeFileInfo" in message or "retGcodeFileInfo2" in message:
                fingerprints["files"] = (message.get("retGcodeFileInfo"), message.get("retGcodeFileInfo2"))
            if "boxsInfo" in message:
                fingerprints["slots"] = _slot_fingerprint(message["boxsInfo"])
            revisions = {}
            rfid_reply = rfid_refresh_reply(message)
            with self._lock:
                if self._native_jobs:
                    self._frame_sequence += 1
                    if "state" in message:
                        self._state_sequence = self._frame_sequence
                    if "printFileName" in message or "filePath" in message:
                        self._filename_sequence = self._frame_sequence
                        self._filenames = tuple(value for value in (
                            message.get("printFileName"), message.get("filePath")) if isinstance(value, str) and value)
                    if "slots" in fingerprints and _has_rfid_spool_list(message.get("boxsInfo")):
                        self._slots_sequence = self._frame_sequence
                    if "files" in fingerprints and self._file_query_sequence is not None:
                        self._files = native_file_list(message)
                        self._files_sequence = self._frame_sequence
                        self._file_query_sequence = None
                if "historyList" in message:
                    self._history_ids = history_ids(message["historyList"])
                for resource, fingerprint in fingerprints.items():
                    if resource not in self._resource_revisions or self._resource_fingerprints[resource] != fingerprint:
                        with _RESOURCE_REVISION_LOCK:
                            self._resource_revisions[resource] = next(_RESOURCE_REVISIONS)
                        self._resource_fingerprints[resource] = fingerprint
                    revisions[resource] = self._resource_revisions[resource]
                old_job = object_job(self._status)
                reset_print_identity(self._status, message)
                for key, value in message.items():
                    if message.get("cmd") == "refreshBox" and key in ("cmd", "result"):
                        continue
                    if key not in _TRANSIENT_KEYS:
                        self._status[key] = normalize_excluded_objects(value) if key == "excluded_objects" else value
                if rfid_reply is not None:
                    self._status["refreshBox"] = rfid_reply
                if self._rfid_phase:
                    if rfid_reply is not None:
                        self._rfid_phase = "reply" if rfid_reply == -1 else "slots"
                    elif (self._rfid_phase == "slots" and self._status.get("refreshBox") not in (-1, "-1")
                          and _has_rfid_spool_list(message.get("boxsInfo"))):
                        self._rfid_phase = ""
                if object_job(self._status) != old_job:
                    for key in _OBJECT_KEYS:
                        if key not in message:
                            self._status.pop(key, None)
            frame = {"type": "frame", "data": message}
            if "retMaterials" in message:
                raw_catalog = message.pop("retMaterials")
                if time.monotonic() < catalog_until:
                    catalog_until = 0.0
                    frame["filamentCatalog"] = printer_filament_catalog(raw_catalog)
            if revisions:
                frame["resourceRevisions"] = revisions
            self._deliver(self, frame)


# --------------------------------------------------------------------------- #
# The capability: the plugin's tab, or a window on a host without tabs
# --------------------------------------------------------------------------- #
_PAGES = getattr(orca, "pages", None)
_PAGE_BASE = getattr(_PAGES, "PagesPluginCapabilityBase", None)
_SCREEN_BASE = _PAGE_BASE or orca.script.ScriptPluginCapabilityBase


class _CrealityScreen:
    """Controller shared by the Pages tab and the independent Script window."""

    def __init__(self):
        super().__init__()
        self._session = None
        # Held while the session is swapped and while a session's message is passed on,
        # so a printer that was just left cannot write into the screen of the next one.
        self._session_lock = threading.Lock()
        self._settings = {"theme": DEFAULT_THEME, "address": "", "name": ""}
        self._window = None
        self._language = "en"
        # Only the current copy of the screen can send requests through the page bridge.
        self._page_code = ""
        # Counts the page's connections, so a message of a connection it has left is dropped.
        self._tag = 0
        # The printer the person refused in OrcaSlicer's prompt. Only Retry asks again.
        self._refused = None
        self._timelapse_downloads = {}
        self._timelapse_downloads_lock = threading.Lock()
        self._camera_offer_lock = threading.Lock()
        self._filament_job_request = None

    def get_name(self):
        return PAGE_NAME

    def on_load(self):
        self._refresh_screen()

    def _refresh_screen(self):
        self._language = host_language(self._language)
        self._settings = load_settings(storage_dir())
        self._legacy_device_page()

    def has_config_ui(self):
        return True

    def get_default_config(self):
        return {"theme": ""}

    def get_config_ui(self):
        root = storage_dir()
        settings = load_settings(root)
        address = settings["address"]
        language = host_language()
        device_url = self._device_page_url(settings, create=True, language=language)
        boot = {
            "language": (normalize_language(language) or "en").replace("_", "-"),
            "strings": {key: value for key, value in ui_strings(language).items()
                        if key.startswith(("config_", "theme_"))},
            "savedTheme": settings["theme"],
            "deviceUrl": device_url,
            "deviceSelected": bool(address),
            "deviceStatus": self._device_page_status(),
            "hasPages": _PAGE_BASE is not None,
            "hasAgent": _AGENT_BASE is not object,
        }
        boot_json = json.dumps(boot, ensure_ascii=False).replace("<", "\\u003c")
        return _asset("config.html").replace("/*CC_CONFIG_BOOT*/", boot_json)

    def _opening_theme(self):
        # Orca's Config editor saves independently for Pages and Script. With
        # no override both screens follow the theme selected on the dashboard.
        try:
            config = json.loads(self.get_config())
        except (AttributeError, RuntimeError, TypeError, ValueError):
            config = {}
        theme = config.get("theme") if isinstance(config, dict) else None
        return theme if theme in THEMES else self._settings["theme"]

    # -- tab (plugin pages) --------------------------------------------------

    def get_icon(self):
        root = storage_dir()
        if root is None or not write_if_changed(root / ICON_FILE, _ICON_SVG):
            return ""
        return str(root / ICON_FILE)

    def get_ui(self):
        self._cancel_timelapse_downloads()
        self._refresh_screen()
        with self._session_lock:
            self._page_code = os.urandom(16).hex()
            self._camera_offer_lock = threading.Lock()
            self._filament_job_request = None
        return render_page("bridge", self._language, self._opening_theme(), self._page_code,
                           connections=self._settings.get("connections"))

    # -- window (hosts without plugin pages) ----------------------------------

    def execute(self):
        if self._window is None or not self._window.is_open():
            self._window = orca.host.ui.create_window(
                html=self.get_ui(), title=PAGE_NAME, width=1120, height=760,
                on_message=self.on_message, on_close=self._close_session,
            )
        return orca.ExecutionResult.success(ui_strings(self._language).get("window_opened", PAGE_NAME))

    # -- both ---------------------------------------------------------------

    def on_unload(self):
        self._close_session()

    def _cancel_timelapse_downloads(self):
        with self._timelapse_downloads_lock:
            events = list(self._timelapse_downloads.values())
        for event in events:
            event.set()

    def _timelapse_download_is_current(self, session, address, tag, page_code):
        with self._session_lock:
            return (
                self._session is session
                and self._tag == tag
                and self._page_code == page_code
                and self._settings.get("address") == address
                and session.running()
            )

    def _camera_offer(self, message):
        tag, request_id = message.get("tag"), message.get("requestId")
        sdp = message.get("sdp")
        route_candidate = message.get("routeCandidate", False)
        if (type(tag) is not int or type(request_id) is not int or type(route_candidate) is not bool
                or not 0 < request_id <= 2**53 - 1):
            return
        with self._session_lock:
            if self._tag != tag:
                return
            session, page_code = self._session, self._page_code
            offer_lock = self._camera_offer_lock
            port = connection_options(self._settings, self._settings.get("address", ""))["webrtcPort"]
        result = {"type": "camera_answer", "tag": tag, "requestId": request_id}
        if (session is None or session.state != "online" or not session.running()
                or not isinstance(sdp, str) or not 0 < len(sdp) <= 65536
                or not offer_lock.acquire(blocking=False)):
            self._post(result)
            return

        def exchange():
            try:
                with self._session_lock:
                    if self._session is not session or self._page_code != page_code or self._tag != tag:
                        return
                result.update(_device_camera_exchange(session.host, sdp, port, route_candidate))
            finally:
                offer_lock.release()
            with self._session_lock:
                if self._session is session and self._tag == tag and self._page_code == page_code:
                    self._post(result)

        try:
            threading.Thread(target=exchange, name="creality-camera-offer", daemon=True).start()
        except (PermissionError, RuntimeError):
            offer_lock.release()
            self._post(result)

    def _read_filament_metadata(self, message):
        tag, request_id = message.get("tag"), message.get("requestId")
        if type(tag) is not int or type(request_id) is not int or not 0 < request_id <= 2**53 - 1:
            return
        with self._session_lock:
            session, page_code = self._session, self._page_code
            address = self._settings.get("address", "")
            target = printer_address(address)
            if (tag != self._tag or session is None or session.state != "online"
                    or not session.running() or target is None or target[0] != session.host):
                return
            status = session.snapshot()
            reported = tuple(status.get(key) for key in ("printFileName", "filePath", "printId", "printStartTime"))
            if message.get("job") != list(reported):
                return
            job = current_gcode_job(status)
            identity = (session, page_code, tag, reported)
            if job is None or self._filament_job_request == identity:
                return
            self._filament_job_request = identity

        def read():
            plan = read_filament_plan(address, job)
            with self._session_lock:
                if (self._session is session and session.running() and session.state == "online"
                        and self._page_code == page_code and self._tag == tag
                        and job == current_gcode_job(session.snapshot())):
                    self._post({"type": "filament_metadata", "tag": tag, "requestId": request_id, "plan": plan})

        try:
            threading.Thread(target=read, name="creality-filament-metadata", daemon=True).start()
        except (PermissionError, RuntimeError):
            pass

    def _download_timelapse(self, message):
        request_id = message.get("requestId")
        tag = message.get("tag")
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", request_id):
            return
        if not isinstance(tag, int) or isinstance(tag, bool) or tag != self._tag:
            return
        session = self._session
        address = self._settings.get("address", "")
        page_code = self._page_code
        root = storage_dir()
        if session is None or not session.running() or printer_address(address) is None or root is None:
            self._post({"type": "timelapse_download", "result": "failed", "requestId": request_id, "tag": tag})
            return

        cancel = threading.Event()
        with self._timelapse_downloads_lock:
            if self._timelapse_downloads:
                self._post({"type": "timelapse_download", "result": "busy", "requestId": request_id, "tag": tag})
                return
            self._timelapse_downloads[request_id] = cancel

        video_path = message.get("videoPath")
        display_name = message.get("name")
        if not isinstance(display_name, str):
            display_name = "timelapse"
        display_name = display_name[:300]

        def worker():
            result = {"type": "timelapse_download", "requestId": request_id, "tag": tag}
            try:
                result["result"] = "saved"
                result["path"] = download_timelapse(
                    address,
                    video_path,
                    display_name,
                    root,
                    cancel,
                    lambda: self._timelapse_download_is_current(session, address, tag, page_code),
                )
            except TimelapseDownloadError as error:
                if error.code == "cancelled":
                    result["result"] = "cancelled"
                else:
                    result["result"] = "failed"
            finally:
                with self._timelapse_downloads_lock:
                    if self._timelapse_downloads.get(request_id) is cancel:
                        self._timelapse_downloads.pop(request_id, None)
            if self._timelapse_download_is_current(session, address, tag, page_code):
                self._post(result)

        worker_thread = threading.Thread(target=worker, name="creality-timelapse-download", daemon=True)
        try:
            worker_thread.start()
        except (PermissionError, RuntimeError):
            with self._timelapse_downloads_lock:
                if self._timelapse_downloads.get(request_id) is cancel:
                    self._timelapse_downloads.pop(request_id, None)
            self._post({"type": "timelapse_download", "result": "failed", "requestId": request_id, "tag": tag})

    def _post(self, message):
        try:
            if self._window is not None and self._window.is_open():
                self._window.post(message)
            elif _PAGE_BASE is not None and isinstance(self, _PAGE_BASE):
                self.post_message(message)
        except Exception:
            # The tab or the window is gone; there is nobody to tell.
            pass

    def _post_from(self, session, message):
        with self._session_lock:
            if self._session is session:
                if message.get("type") == "link" or (
                    message.get("type") == "frame" and message["data"].get("state") in (0, 9, "0", "9")
                ):
                    self._filament_job_request = None
                self._post(dict(message, tag=self._tag))

    def _close_session(self):
        self._cancel_timelapse_downloads()
        with self._session_lock:
            session, self._session = self._session, None
            self._camera_offer_lock = threading.Lock()
            self._filament_job_request = None
        if session is not None:
            session.stop()

    def _open_session(self, ask=False):
        self._close_session()
        address = printer_address(self._settings["address"])
        if address is None:
            return
        if ask:
            self._refused = None
        # Page messages arrive on OrcaSlicer's UI thread, where its permission prompt opens
        # at once and waits for the answer. Asking here, before the connection thread starts,
        # gets a real Yes or No instead of a refusal and a queued prompt that every retry would
        # repeat after a No. After a No the screen waits for Retry.
        if self._refused == address[0] or not may_reach(address[0]):
            self._refused = address[0]
            self._post({"type": "link", "state": "denied", "reason": "", "tag": self._tag})
            return
        port = connection_options(self._settings, self._settings["address"])["wsPort"]
        session = PrinterSession(address[0], self._post_from, port=CC_WS_PORT if port == 9999 else port)
        with self._session_lock:
            self._session = session
        try:
            session.start()
        except PermissionError:
            # The person did not allow the plugin to work in the background.
            with self._session_lock:
                self._session = None
            self._post({"type": "link", "state": "denied", "reason": "", "tag": self._tag})

    def _probe_connection(self, message):
        address = self._settings.get("address", "")
        target = printer_address(address)
        tag, request_id = message.get("tag"), message.get("requestId")
        if (target is None or type(tag) is not int or tag != self._tag
                or type(request_id) is not int or not 0 < request_id <= 2**53 - 1
                or getattr(self, "_probe_running", False)):
            return
        page_code = self._page_code
        session = self._session
        options = {**_PORT_OPTIONS, **normalize_connection_options(message.get("options"))}
        active = (options["wsPort"] if session is not None and session.state == "online"
                  and options["wsPort"] == connection_options(self._settings, address)["wsPort"] else None)
        self._probe_running = True

        def run():
            try:
                result = probe_connection(*target, options, connected_port=active)
                with self._session_lock:
                    if self._page_code == page_code and self._tag == tag and self._settings.get("address") == address:
                        self._post({"type": "probe_connection", "tag": tag, "requestId": request_id, "result": result})
            finally:
                self._probe_running = False

        try:
            threading.Thread(target=run, name="creality-connection-check", daemon=True).start()
        except (PermissionError, RuntimeError):
            self._probe_running = False
            self._post({"type": "probe_connection", "tag": tag, "requestId": request_id})

    def _legacy_device_page(self, settings=None):
        """Keep existing file-based Device profiles working until their URL is updated."""
        root = storage_dir()
        if root is None:
            return
        settings = self._settings if settings is None else settings
        page = render_page("direct", self._language, settings["theme"], connections=settings.get("connections"))
        write_if_changed(root / DEVICE_PAGE_FILE, page)

    def _device_page_url(self, settings=None, *, create=False, language=None, replace_port=False):
        service = _device_service(storage_dir())
        if service is None:
            return ""
        return service.url(settings or self._settings, create=create, language=language, replace_port=replace_port)

    def _device_page_status(self):
        service = _device_service(storage_dir())
        return service.error if service is not None else "unavailable"

    def _store_settings(self, changes, printer_options=None):
        """Merge changes from the tab and the window without changing their live printer selection."""
        root = storage_dir()
        with _SETTINGS_LOCK:
            saved = load_settings(root) if root is not None else self._settings
            saved.update(changes)
            self._settings.update(changes)
            if printer_options is not None:
                address, options = printer_options
                for settings in (saved, self._settings):
                    connections = settings.setdefault("connections", {})
                    if options:
                        connections[address] = options
                    else:
                        connections.pop(address, None)
            if root is not None:
                write_if_changed(root / SETTINGS_FILE, json.dumps(saved, ensure_ascii=False, indent=2) + "\n")
            self._legacy_device_page(saved)
            return self._device_page_url()

    def on_message(self, message):
        try:
            self._handle(message)
        except Exception:
            # A page message must never take OrcaSlicer's UI thread down with it.
            pass

    def _handle(self, message):
        if not isinstance(message, dict) or not self._page_code or message.get("code") != self._page_code:
            return
        kind = message.get("type")
        session = self._session
        if kind in ("ready", "connect", "disconnect") and type(message.get("tag")) is int:
            with self._session_lock:
                if kind != "ready" and message["tag"] < self._tag:
                    return
                self._tag = message["tag"]
        if kind == "ready":
            root = storage_dir()
            self._settings = load_settings(root)
            self._post({
                "type": "boot",
                "printers": orca_printers(),
                "theme": self._opening_theme(),
                "address": self._settings["address"],
                "name": self._settings["name"],
                "connections": self._settings.get("connections", {}),
                "devicePage": self._device_page_url(),
                "deviceStatus": self._device_page_status(),
            })
            if session is not None and session.running():
                session.keep_alive()
                self._post({"type": "link", "state": session.state, "reason": session.reason, "tag": self._tag})
                self._post({"type": "snapshot", "status": session.snapshot(), "tag": self._tag})
            elif self._settings["address"]:
                self._open_session()
        elif kind == "connect":
            address = printer_address(message.get("address"))
            if address is None:
                self._post({"type": "bad_address"})
                return
            self._store_settings({"address": address_text(address), "name": str(message.get("name") or "")[:120]})
            self._open_session(ask=True)
        elif kind == "disconnect":
            self._close_session()
            self._refused = None
            self._store_settings({"address": "", "name": ""})
        elif kind == "alive":
            if session is not None and session.running():
                session.keep_alive()
            elif (self._settings["address"] and self._refused is None
                  and (session is None or session.state != "denied")):
                self._open_session()
        elif kind == "request":
            payload = message.get("payload")
            params = payload.get("params") if isinstance(payload, dict) else None
            write = isinstance(payload, dict) and payload.get("method") == "set"
            catalog_read = isinstance(params, dict) and "reqMaterials" in params
            history_delete = isinstance(params, dict) and "deleteHistory" in params
            material_edit = isinstance(params, dict) and "modifyMaterial" in params
            job_control = isinstance(params, dict) and ("pause" in params or "stop" in params)
            resource = _request_resource(params) if isinstance(params, dict) else None
            cfs_request_id = message.get("cfsRequestId") if resource == "slots" else None
            if type(cfs_request_id) is not int or not 0 < cfs_request_id < 2**53:
                cfs_request_id = None
            tag = message.get("tag")
            try:
                if session is None:
                    raise RequestRejected("not_connected")
                if write or catalog_read or "expectedObjectJob" in message:
                    if type(tag) is not int or tag != self._tag:
                        raise RequestRejected("bad_value")
                if "expectedObjectJob" in message:
                    session.request(payload, expected_object_job=message["expectedObjectJob"])
                elif job_control:
                    session.request(payload, expected_job=message.get("expectedJob"))
                elif resource:
                    session.request(payload, expected_resource_revision=message.get("resourceRevision"),
                                    cfs_request_id=cfs_request_id)
                else:
                    session.request(payload)
            except RequestRejected as error:
                rejection = {"type": "rejected", "code": error.code, "tag": tag if write else self._tag}
                if material_edit:
                    rejection["request"] = "modifyMaterial"
                    rejection["tag"] = tag
                if history_delete:
                    rejection["request"] = "deleteHistory"
                if job_control:
                    rejection["request"] = "jobControl"
                    rejection["tag"] = tag
                if resource:
                    rejection["request"] = "resourceControl"
                    rejection["tag"] = tag
                    if cfs_request_id is not None:
                        rejection["cfsRequestId"] = cfs_request_id
                self._post(rejection)
        elif kind == "filament_choices":
            request_id = message.get("requestId")
            tag = message.get("tag")
            if type(request_id) is int and 0 < request_id < 2**53 and type(tag) is int and tag == self._tag:
                self._post({"type": "filament_choices", "requestId": request_id, "tag": tag,
                            "choices": orca_filament_choices()})
        elif kind == "download_timelapse":
            self._download_timelapse(message)
        elif kind == "camera_offer":
            self._camera_offer(message)
        elif kind == "device_link" and type(message.get("tag")) is int and message["tag"] == self._tag:
            url = self._device_page_url(create=True, language=self._language,
                                        replace_port=message.get("newPort") is True)
            self._post({"type": "device_link", "tag": self._tag,
                        "devicePage": url, "deviceStatus": self._device_page_status()})
        elif kind == "connection_options":
            address = self._settings.get("address", "")
            if not address or type(message.get("tag")) is not int or message["tag"] != self._tag:
                return
            previous = connection_options(self._settings, address)
            options = normalize_connection_options(message.get("options"))
            device_url = self._store_settings({}, printer_options=(address, options))
            self._post({"type": "connection_options", "tag": self._tag, "devicePage": device_url,
                        "connections": self._settings.get("connections", {})})
            if previous["wsPort"] != connection_options(self._settings, address)["wsPort"]:
                self._open_session()
        elif kind == "probe_connection":
            self._probe_connection(message)
        elif kind == "read_filament_metadata":
            self._read_filament_metadata(message)
        elif kind == "theme":
            if message.get("value") in THEMES:
                self._store_settings({"theme": message["value"]})


# --------------------------------------------------------------------------- #
# Orca capabilities
# --------------------------------------------------------------------------- #
class CrealityConnectScreen(_CrealityScreen, _SCREEN_BASE):
    def on_load(self):
        global _DEVICE_OWNER
        super().on_load()
        root = storage_dir()
        with _DEVICE_OWNER_LOCK:
            if root is None or _DEVICE_OWNER is not None:
                return
            service = _DevicePageService(root, self._language)
            _DEVICE_OWNER = (self, service)
        service.start_saved()

    def on_unload(self):
        global _DEVICE_OWNER
        service = None
        with _DEVICE_OWNER_LOCK:
            if _DEVICE_OWNER is not None and _DEVICE_OWNER[0] is self:
                _, service = _DEVICE_OWNER
                _DEVICE_OWNER = None
        if service is not None:
            service.stop()
        super().on_unload()


class CrealityConnectLauncher(_CrealityScreen, orca.script.ScriptPluginCapabilityBase):
    def get_name(self):
        # Stable host capability identity for saved shortcuts and enable flags.
        return "Open Creality Connect"


_PRINTER_AGENT = getattr(orca, "printer_agent", None)
_AGENT_BASE = getattr(_PRINTER_AGENT, "PrinterAgentBase", object)


def _project_filaments():
    """The project exposes real filament IDs alongside its selected presets."""
    bundle = orca.host.preset_bundle()
    ids = str(bundle.full_config_value("filament_ids") or "").split(";")
    result = []
    for preset, filament_id in zip(bundle.current_filament_presets(), ids):
        filament_id = filament_id.strip().strip('"')
        if preset is None or not filament_id:
            continue
        material = str(preset.config_value("filament_type") or "").strip('"').upper()
        vendor = str(preset.config_value("filament_vendor") or "").strip('"').casefold()
        result.append((material, vendor, preset.name.partition("@")[0].strip().casefold(), filament_id))
    return result


def _native_tray(slot, material, presets):
    kind = str(material.get("type") or "").strip().upper()[:40]
    tray = {"id": str(slot), "tag_uid": "0000000000000000", "tray_info_idx": "",
            "tray_type": "", "tray_color": "00000000"}
    if not kind or str(material.get("state")) not in ("1", "2"):
        tray["tray_slot_placeholder"] = "1"
        return tray
    vendor = str(material.get("vendor") or "").strip().casefold()
    name = str(material.get("name") or "").strip()
    candidates = [(bool(name and name.casefold() in label), bool(vendor and brand == vendor), fid)
                  for base, brand, label, fid in presets if base == kind]
    # An unknown, non-empty id lets Orca offer its Generic <type> preset.
    # Creality's RFID material number is not an Orca filament preset ID.
    tray.update(tray_type=kind, tray_sub_brands=name[:120],
                tray_info_idx=max(candidates)[2] if candidates else "CC_" + kind)
    shade = re.fullmatch(r"#?[0-9A-Fa-f]?([0-9A-Fa-f]{6})", str(material.get("color") or ""))
    if shade:
        tray["tray_color"] = shade[1].upper() + "FF"
        tray["cols"] = [tray["tray_color"]]
        tray["ctype"] = 1
    for source, target in (("minTemp", "nozzle_temp_min"), ("maxTemp", "nozzle_temp_max")):
        value = material.get(source)
        if type(value) in (int, float) and 0 < value < 600:
            nearest = round(value)
            # Creality may echo its wire offset after a spool edit. A true
            # fractional temperature has no representation in Orca's tray field.
            if 0 < nearest < 600 and (value == nearest or abs(value - (nearest + 1e-8)) < 1e-12):
                tray[target] = str(nearest)
    return tray


def _native_cfs_boxes(info):
    if not isinstance(info, dict) or not isinstance(info.get("materialBoxs"), list):
        return {}
    boxes, ambiguous = {}, set()
    for box in info["materialBoxs"]:
        if (isinstance(box, dict) and re.fullmatch(r"[1-4]", str(box.get("id")))
                and str(box.get("type")) == "0" and str(box.get("state")) == "1"
                and isinstance(box.get("materials"), list)):
            unit = int(box["id"]) - 1
            if unit in boxes:
                ambiguous.add(unit)
            boxes[unit] = box
    return {unit: box for unit, box in sorted(boxes.items()) if unit not in ambiguous}


def _native_filament_report(info, presets):
    """Convert a complete boxsInfo response into Orca's native AMS/virtual trays."""
    if not isinstance(info, dict) or not isinstance(info.get("materialBoxs"), list):
        return None
    boxes, present, installed = [], 0, 0
    external = _native_tray(254, {}, presets)
    for unit, box in _native_cfs_boxes(info).items():
        by_id = {str(m.get("id")): m for m in box["materials"] if isinstance(m, dict)}
        installed |= 1 << unit
        trays = [_native_tray(i, by_id.get(str(i), {}), presets) for i in range(4)]
        for i, tray in enumerate(trays):
            if tray["tray_type"]:
                present |= 1 << (unit * 4 + i)
        boxes.append({"id": str(unit), "info": "0002", "display_name": "CFS %d" % (unit + 1),
                      "tray": trays})
    for box in info["materialBoxs"]:
        if isinstance(box, dict) and str(box.get("type")) == "1" and isinstance(box.get("materials"), list):
            material = next((m for m in box["materials"] if isinstance(m, dict) and str(m.get("id")) == "0"), {})
            external = _native_tray(254, material, presets)
    # An explicit empty virtual slot clears a previously loaded external spool.
    external.pop("tray_slot_placeholder", None)
    return {"ams": {"ams": boxes, "ams_exist_bits": format(installed, "X"),
                    "tray_exist_bits": format(present, "X")}, "vt_tray": external}


def _native_rgb(value):
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?", value) if isinstance(value, str) else None
    return "#" + match[1].lower() if match else None


def _native_used_tools(data, plate_index, *, require_materials=False):
    """Read the selected plate's usage table written by Orca's 3MF exporter."""
    try:
        xml = data.decode("utf-8") if isinstance(data, bytes) else ""
        if not xml or "<!" in xml:
            raise ValueError()
        root = ElementTree.fromstring(xml)
        if root.tag != "config":
            raise ValueError()
        plates = {}
        for plate in root.findall("plate"):
            indices = plate.findall("metadata[@key='index']")
            if len(indices) != 1:
                raise ValueError()
            index = int(indices[0].get("value", ""))
            if index in plates or index <= 0:
                raise ValueError()
            plates[index] = plate
        tools = {}
        for entry in plates[plate_index].findall("filament"):
            tool = int(entry.get("id", "")) - 1
            usage = [float(entry.get(key, "0")) for key in ("used_m", "used_g")]
            if tool in tools or not 0 <= tool < 16 or not all(0 <= value <= 1e8 for value in usage):
                raise ValueError()
            if not any(usage):
                raise ValueError()
            material = entry.get("type", "").strip()
            shade = _native_rgb(entry.get("color"))
            if require_materials and (not re.fullmatch(r'[^\x00-\x1f\x7f"\\]{1,40}', material) or shade is None):
                raise ValueError()
            tools[tool] = (material, shade)
        if not tools:
            raise ValueError()
        return dict(sorted(tools.items()))
    except (ElementTree.ParseError, UnicodeError, KeyError, ValueError):
        raise NativeJobError("cfs_mapping") from None


def _native_cfs_selection(tools, v1, details, info):
    boxes = _native_cfs_boxes(info)
    selected = []
    for tool, (source_type, source_color) in tools.items():
        tray, detail = v1[tool], details[tool]
        if not isinstance(tray, dict) or not isinstance(detail, dict):
            raise NativeJobError("cfs_mapping")
        unit, slot = tray.get("ams_id"), tray.get("slot_id")
        if (type(unit) is not int or unit not in boxes
                or type(slot) is not int or not 0 <= slot < 4
                or type(detail.get("ams")) is not int or detail["ams"] != unit * 4 + slot):
            raise NativeJobError("cfs_mapping")
        box = boxes[unit]
        slots = [m for m in box["materials"] if isinstance(m, dict) and str(m.get("id")) == str(slot)]
        if len(slots) != 1:
            raise NativeJobError("cfs_mapping")
        spool = slots[0]
        reported = _native_tray(slot, spool, ())
        target = _native_rgb(detail.get("targetColor"))
        detail_type = detail.get("filamentType")
        if (not reported["tray_type"] or not reported.get("cols") or target is None
                or _native_rgb(reported["tray_color"]) != target
                or not isinstance(detail_type, str) or detail_type.casefold() != source_type.casefold()
                or _native_rgb(detail.get("sourceColor")) != source_color):
            raise NativeJobError("cfs_mapping")
        bank, letter = divmod(tool, 4)
        selected.append(({"id": "T%d%s" % (bank + 1, chr(65 + letter)), "type": source_type,
                          "color": source_color,
                          "boxId": int(box["id"]), "materialId": slot},
                         tuple(spool.get(key) for key in ("rfid", "state", "type", "vendor", "name", "color"))))
    return selected


def _native_mapping(params, tools):
    arrays = []
    try:
        for name in ("ams_mapping2", "ams_mapping_info"):
            value = getattr(params, name)
            array = json.loads(value) if isinstance(value, str) and len(value) < 128 * 1024 else None
            if not isinstance(array, list) or not max(tools) < len(array) <= 64:
                raise ValueError()
            arrays.append(array)
    except (ValueError, RecursionError):
        raise NativeJobError("cfs_mapping") from None
    return arrays


def _native_storage(files, status):
    total, used = status.get("diskTotalSize"), status.get("diskUsedSize")
    if (type(total) in (int, float) and type(used) in (int, float)
            and 0 < total < 10**15 and 0 <= used <= total and used == total):
        return "storage_full"
    return "storage_unavailable" if files is None else None


def _native_idle(status):
    # The LAN channel reports status deltas. An unchanged state stays valid on this wire;
    # the worker clears it on reconnect and the job always refreshes the file list.
    state = native_print_state(status)
    if state is None:
        raise NativeJobError("printer_state_unknown")
    if state not in ("IDLE", "FINISH", "FAILED"):
        raise NativeJobError("printer_busy")


def _native_start_report(snapshot, path, sequence):
    if (min(snapshot.state_sequence, snapshot.filename_sequence) <= sequence
            or native_print_state(snapshot.status) not in ("RUNNING", "PREPARE", "PAUSE")):
        return False
    name = path.rsplit("/", 1)[-1]
    return bool(snapshot.filenames) and all(value in (path, name) for value in snapshot.filenames)


def _native_remote_name(params, source):
    name = params.project_name or source.suggested_name
    if name.lower().endswith(".gcode.3mf"):
        name = name[:-4]
    if not name.lower().endswith(".gcode"):
        name += ".gcode"
    return safe_gcode_basename(name)


def _native_file_matches(files, name):
    return tuple(entry for entry in files if entry[0].rsplit("/", 1)[-1].casefold() == name.casefold())


def _native_available_name(files, name):
    occupied = {path.rsplit("/", 1)[-1].casefold() for path, _ in files}
    if name.casefold() not in occupied:
        return name
    for number in range(2, 102):
        suffix = "-%d.gcode" % number
        base = name[:-6].encode("utf-8")[:220 - len(suffix)].decode("utf-8", "ignore")
        alternative = safe_gcode_basename(base + suffix)
        if alternative.casefold() not in occupied:
            return alternative
    raise NativeJobError("name_collision")


def _native_version_modules(status):
    reported = status.get("modelVersion")
    if not isinstance(reported, str) or len(reported) > 1024:
        return []
    fields = {}
    for item in reported.split(";"):
        key, separator, value = item.partition(":")
        if separator:
            fields[key.strip().casefold()] = value.strip()
    modules = []
    for name, label in (("ota", "printer"), ("dwin", "dwin")):
        version = fields.get(label + " sw ver", "")
        if not re.fullmatch(r"[vV]?[0-9]+(?:\.[0-9]+){1,8}[A-Za-z0-9._-]{0,16}", version):
            continue
        module = {"name": name, "sw_ver": version}
        hardware = fields.get(label + " hw ver", "")
        if re.fullmatch(r"[A-Za-z0-9._-]{1,80}", hardware):
            module["hw_ver"] = hardware
        product = status.get("model")
        if isinstance(product, str) and 0 < len(product) <= 120:
            module["product_name"] = product
        modules.append(module)
    return modules


class CrealityFilamentAgent(_AGENT_BASE):
    """The Prepare toolbar consumes this subscription even when no plugin tab is open."""

    def __init__(self):
        super().__init__()
        self._session = None
        self._selected = ""
        self._dev_id = ""
        self._address = None
        self._selection_epoch = 0
        self._lock = threading.RLock()
        self._job_lock = threading.Lock()
        self._on_connect = None
        self._on_local = None
        self._on_connected = None
        self._presets = []
        self._profile_device = None
        self._reported_boxes = None
        self._state_report = None
        self._version_report = None
        self._language = "en"

    def get_name(self):
        return "Creality Connect CFS"

    def get_agent_info(self):
        return _PRINTER_AGENT.AgentInfo(NATIVE_CFS_AGENT_ID, self.get_name(), PLUGIN_VERSION,
                                        "Creality OS CFS filament synchronization and LAN print jobs")

    def get_filament_sync_mode(self):
        return _PRINTER_AGENT.FilamentSyncMode.Subscription

    def start_discovery(self, start, sending):
        # GUI_App activates the agent here on the UI thread. Capability loading
        # and print jobs run on workers, where app_info() is unavailable.
        if start and not sending:
            self._language = host_language(self._language)
        # GUI_App::select_machine already creates a MachineObject for print_host
        # with the model and device ID of the selected printer preset. Keep
        # those two identifiers for an explicit rebind of an existing entry.
        self._profile_device = None
        if start:
            try:
                preset = orca.host.preset_bundle().current_printer_preset()
                raw = str(preset.config_value("print_host") or "").strip()
                address = printer_address(raw)
                if address:
                    dev_id = re.sub(r"^https?://", "", raw, flags=re.I).split("/")[0]
                    port = str(preset.config_value("printhost_port") or "")
                    if port.isdecimal() and 0 < int(port) <= 65535:
                        address = address[0], int(port)
                        host = "[%s]" % address[0] if ":" in address[0] else address[0]
                        dev_id = "%s:%s" % (host, port)
                    self._profile_device = address, dev_id
            except (AttributeError, RuntimeError, ValueError):
                pass
        return True

    def bind_detect(self, dev_ip, sec_link, detect):
        """Orca calls this on its worker when the person explicitly adds a LAN printer."""
        address = printer_address(dev_ip)
        if address is None:
            return -1
        profile = self._profile_device
        dev_id = profile[1] if profile and profile[0] == address else dev_ip
        options = connection_options(load_settings(storage_dir()), address_text(address))
        channel = PrinterChannel(address[0], options["wsPort"], connect_timeout=2)
        try:
            deadline = time.monotonic() + 5
            channel.open()
            while time.monotonic() < deadline:
                text = channel.receive(max(0, deadline - time.monotonic()))
                if text is None:
                    break
                frame = parse_message(text)
                if not frame or not isinstance(frame.get("model"), str):
                    continue
                if not frame["model"].strip() or not any(key in frame for key in ("nozzleTemp", "bedTemp0", "curFeedratePct")):
                    continue
                detect.dev_id = dev_id
                detect.dev_name = str(frame.get("hostname") or frame["model"])[:120]
                detect.model_id = UNKNOWN_PRINTER_TYPE
                detect.version = ""
                detect.connect_type = "lan"
                detect.bind_state = "free"
                return 0
        except (ChannelError, OSError):
            pass
        finally:
            channel.close()
        return -1

    def get_user_selected_machine(self):
        return self._selected

    def set_user_selected_machine(self, dev_id):
        with self._lock:
            if (dev_id or "") != self._selected:
                self._selection_epoch += 1
            self._selected = dev_id or ""
        return 0

    def set_on_local_connect_fn(self, fn):
        self._on_connect = fn
        return 0

    def set_on_local_message_fn(self, fn):
        self._on_local = fn
        return 0

    def set_on_printer_connected_fn(self, fn):
        self._on_connected = fn
        return 0

    # This LAN-only agent has no network discovery, binding or cloud callbacks.
    def _unused_callback(self, fn):
        return 0

    set_server_callback = set_on_message_fn = set_on_user_message_fn = _unused_callback
    set_on_ssdp_msg_fn = set_on_subscribe_failure_fn = set_queue_on_main_fn = _unused_callback

    def connect_printer(self, params):
        self.disconnect_printer()
        address = printer_address(params.host)
        if address is None:
            return -1
        if params.port:
            try:
                port = int(params.port)
            except (TypeError, ValueError):
                return -1
            if not 0 < port <= 65535:
                return -1
            address = address[0], port
        if on_ui_thread() and not may_reach(address[0]):
            # The person refused this printer in OrcaSlicer's prompt.
            return -1
        settings = load_settings(storage_dir())
        ws_port = connection_options(settings, address_text(address))["wsPort"]
        try:
            presets = _project_filaments()
        except (AttributeError, RuntimeError, TypeError, ValueError):
            presets = []
        # The native connection lives until Orca deselects this device. It has
        # no webview and consequently receives no page keep-alive messages.
        session = PrinterSession(address[0], self._deliver, port=ws_port, native_jobs=True,
                                 idle_seconds=float("inf"), slot_refresh_seconds=15)
        with self._lock:
            self._dev_id = params.dev_id or address_text(address)
            self._address = address
            self._reported_boxes = self._state_report = self._version_report = None
            self._presets, self._session = presets, session
            try:
                session.start()
            except (PermissionError, RuntimeError):
                self._session = None
                return -1
        return 0

    def disconnect_printer(self):
        with self._lock:
            session, self._session = self._session, None
        if session is not None:
            session.stop()
        return 0

    def on_unload(self):
        self.disconnect_printer()

    def _refresh(self, session):
        try:
            session.request({"method": "get", "params": {"boxsInfo": 1}})
        except RequestRejected:
            return False
        return True

    def fetch_filament_info(self, dev_id, sync_mode):
        with self._lock:
            return bool(self._session and dev_id == self._dev_id and self._refresh(self._session))

    def _deliver(self, session, message):
        with self._lock:
            if session is not self._session:
                return
            dev_id = self._dev_id
            local, connect, connected = self._on_local, self._on_connect, self._on_connected
            body = None
            info = None
            if message["type"] == "link":
                state = message["state"]
                if state in ("offline", "denied"):
                    self._reported_boxes = self._state_report = self._version_report = None
                    body = dict(_native_filament_report({"materialBoxs": []}, ()), sdcard=False, home_flag=0,
                                support_send_to_sd=False)
            elif message["type"] in ("frame", "native_replay"):
                state = None
                snapshot = session.native_snapshot()
                replay = message.get("command") if message["type"] == "native_replay" else None
                modules = _native_version_modules(snapshot.status)
                if modules and (replay == "get_version" or modules != self._version_report):
                    self._version_report = modules
                    info = {"command": "get_version", "module": modules}
                    if message.get("sequence_id") is not None:
                        info["sequence_id"] = message["sequence_id"]
                storage = _native_storage(snapshot.files, snapshot.status)
                disk_state = {None: 1, "storage_full": 2, "storage_readonly": 3}.get(storage, 0)
                state_report = {"sdcard": bool(disk_state), "home_flag": disk_state << 8,
                                "support_send_to_sd": disk_state == 1}
                state_report["gcode_state"] = native_print_state(snapshot.status) or "UNKNOWN"
                boxes = (snapshot.status if replay == "pushall" else message.get("data", {})).get("boxsInfo")
                report = _native_filament_report(boxes, self._presets)
                if report is not None and local:
                    self._reported_boxes = boxes
                if replay == "pushall" or report is not None or state_report != self._state_report:
                    self._state_report = state_report
                    body = dict(state_report, **(report or {}))
            else:
                return
        if body is not None and local:
            # Printers added by 0.0.1 stored the model name as their type; this clears it.
            local(dev_id, json.dumps({"print": dict(body, command="push_status", msg=0,
                                                    printer_type=UNKNOWN_PRINTER_TYPE)}))
        if info is not None and local:
            local(dev_id, json.dumps({"info": info}))
        if state == "online":
            if connect:
                connect(0, dev_id, "")
            if connected:
                connected(dev_id)
        elif state in ("offline", "denied") and connect:
            connect(2, dev_id, state)

    def start_send_gcode_to_sdcard(self, params, update_fn, cancel_fn, wait_fn):
        if params.project_name == "verify_job" and all(fn is None for fn in (update_fn, cancel_fn, wait_fn)):
            with self._lock:
                return 0 if (self._session and self._session.state == "online"
                             and params.dev_id == self._dev_id) else -1
        return self._run_native_job(params, update_fn, cancel_fn, start=False)

    def start_local_print(self, params, update_fn, cancel_fn):
        return self._run_native_job(params, update_fn, cancel_fn, start=True)

    def start_local_print_with_record(self, params, update_fn, cancel_fn, wait_fn):
        return self._run_native_job(params, update_fn, cancel_fn, start=True)

    def _run_native_job(self, params, update_fn, cancel_fn, *, start):
        # SendingPrintJobStage and error values from Orca v2.5.2 bambu_networking.hpp.
        def update(stage, code=0, info=""):
            if update_fn is not None:
                update_fn(stage, code, info)

        def failure(reason):
            if reason == "cancelled":
                return -18
            code = -4020 if start else -5010
            if reason == "start_uncertain":
                code = -4030
            strings = ui_strings(self._language)
            update(7, code, strings.get("native_job_" + reason, strings["native_job_upload_failed"]))
            return code

        if not self._job_lock.acquire(blocking=False):
            return failure("job_in_progress")
        try:
            update(0)
            self._native_transfer(params, update, cancel_fn, start)
            update(6, 0, "0")
            return 0
        except PermissionError:
            return failure("permission")
        except NativeJobError as error:
            return failure(error.reason)
        finally:
            self._job_lock.release()

    def _native_transfer(self, params, update, cancel_fn, start):
        with self._lock:
            session, address = self._session, self._address
            dev_id, selection = self._dev_id, self._selection_epoch
            reported_boxes = self._reported_boxes
        if params.connection_type != "lan" or not dev_id or params.dev_id != dev_id:
            raise NativeJobError("wrong_device")
        if session is None or address is None:
            raise NativeJobError("not_connected")
        current = session.native_snapshot()
        epoch, peer = current.epoch, current.peer
        if not peer:
            raise NativeJobError("not_connected")
        if params.dev_ip:
            target = printer_address(params.dev_ip)
            if target is None or target[0] not in (address[0], peer):
                raise NativeJobError("wrong_device")

        def check_selection():
            with self._lock:
                if self._selection_epoch != selection or self._selected not in ("", dev_id):
                    raise NativeJobError("wrong_device")
                if self._session is not session:
                    raise NativeJobError("not_connected")

        def check_active():
            if cancel_fn is not None and cancel_fn():
                raise NativeJobError("cancelled")
            check_selection()
            snapshot = session.native_snapshot()
            if (snapshot.epoch != epoch or session.state != "online" or not session.running()
                    or session._channel is None):
                raise NativeJobError("not_connected")
            return snapshot

        def wait_until(check, end, reason):
            while time.monotonic() < end:
                value = check(check_active())
                if value is not None:
                    return value
                time.sleep(0.05)
            raise NativeJobError(reason)

        def send(*payloads, guard=None):
            check_active()
            request = session.native_request(epoch, *payloads, guard=guard)
            try:
                wait_until(lambda _snapshot: request if request.done.is_set() else None,
                           time.monotonic() + _NATIVE_REPLY_TIMEOUT, "not_connected")
                if request.error is not None:
                    raise request.error
                return request.sequence
            except NativeJobError:
                if request.abort():
                    raise NativeJobError("start_uncertain") from None
                raise

        def files_after(end):
            sequence = send(_NATIVE_QUERY_FILES)
            return wait_until(lambda snap: (snap.files, snap.status) if snap.files_sequence > sequence else None,
                              end, "storage_unavailable")

        check_active()
        with prepare_gcode(params.filename, params.plate_index) as source:
            remote_name = _native_remote_name(params, source)
            mapping = tools = v1 = details = None
            if start:
                _native_idle(check_active().status)
                slice_info = source.read_slice_info()
                if params.task_use_ams:
                    tools = _native_used_tools(slice_info, params.plate_index, require_materials=True)
                    v1, details = _native_mapping(params, tools)
                    mapping = _native_cfs_selection(tools, v1, details, reported_boxes)
                elif slice_info is not None and len(_native_used_tools(slice_info, params.plate_index)) != 1:
                    raise NativeJobError("cfs_mapping")
            before, status = files_after(time.monotonic() + _NATIVE_REPLY_TIMEOUT)
            storage = _native_storage(before, status)
            if storage is not None:
                raise NativeJobError(storage)
            remote_name = _native_available_name(before, remote_name)

            progress = -1

            def on_progress(sent, total):
                nonlocal progress
                percent = min(99, 100 * sent // total)
                if percent != progress:
                    progress = percent
                    update(1, percent, "%d%%" % percent)

            update(1, 0, "0%")
            try:
                upload_gcode(source, *address, remote_name, check_active=check_active,
                             progress=on_progress, expected_peer=peer)
            except PermissionError:
                raise NativeJobError("not_connected") from None
            update(2)
            end = time.monotonic() + 2 * _NATIVE_REPLY_TIMEOUT
            listed = None
            while time.monotonic() < end:
                try:
                    files, _ = files_after(end)
                except NativeJobError as error:
                    if error.reason != "storage_unavailable":
                        raise
                    break
                matches = _native_file_matches(files or (), remote_name)
                if (len(matches) == 1 and matches[0][0].rsplit("/", 1)[-1] == remote_name
                        and matches[0][1] == source.size):
                    listed = matches[0]
                    break
                time.sleep(0.4)
            if listed is None:
                raise NativeJobError("upload_unconfirmed")
            check_active()
            if not start:
                return
            self._native_start_job(listed, mapping, tools, v1, details,
                                   check_active, check_selection, send, wait_until, update)

    def _native_start_job(self, listed, mapping, tools, v1, details, check_active,
                          check_selection, send, wait_until, update):
        path, _ = listed

        def guard(status, files):
            check_selection()
            _native_idle(status)
            if files is None or _native_file_matches(files, path.rsplit("/", 1)[-1]) != (listed,):
                raise NativeJobError("upload_unconfirmed")
            if mapping is not None:
                try:
                    current = _native_cfs_selection(tools, v1, details, status.get("boxsInfo"))
                except NativeJobError:
                    raise NativeJobError("cfs_changed") from None
                if current != mapping:
                    raise NativeJobError("cfs_changed")

        status = check_active().status
        self_test = status.get("enableSelfTest")
        if mapping is None:
            payload = {"opGcodeFile": "printprt:" + path}
            if type(self_test) is int and self_test in (0, 1):
                payload["enableSelfTest"] = self_test
            commands = ({"method": "set", "params": payload},)
        else:
            sequence = send(_NATIVE_QUERY_SLOTS)
            wait_until(lambda snap: snap.slots_sequence if snap.slots_sequence > sequence else None,
                       time.monotonic() + _NATIVE_REPLY_TIMEOUT, "cfs_changed")
            commands = (
                {"method": "set", "params": {"colorMatch": {"path": path, "list": [entry for entry, _ in mapping]}}},
                {"method": "set", "params": {"multiColorPrint": {
                    "gcode": path, "enableSelfTest": int(self_test == 1)}}},
            )
        update(3)
        sequence = send(*commands, guard=guard)
        try:
            wait_until(lambda snap: True if _native_start_report(snap, path, sequence) else None,
                       time.monotonic() + _NATIVE_START_TIMEOUT, "start_uncertain")
        except NativeJobError:
            raise NativeJobError("start_uncertain") from None

    def _unsupported(self, *args):
        return -7010

    start_print = start_sdcard_print = _unsupported

    def send_message_to_printer(self, dev_id, json_str, qos, flag):
        if not isinstance(json_str, str) or len(json_str) > 4096:
            return -7010
        try:
            message = json.loads(json_str)
        except (ValueError, RecursionError):
            return -7010
        if not isinstance(message, dict) or len(message) != 1:
            return -7010
        section, payload = next(iter(message.items()))
        if not isinstance(payload, dict):
            return -7010
        command = payload.get("command")
        if (section, command) not in (("info", "get_version"), ("pushing", "pushall")):
            return -7010
        sequence_id = payload.get("sequence_id")
        if not isinstance(sequence_id, str) or len(sequence_id) > 32:
            sequence_id = None
        with self._lock:
            session = self._session
            if (session is None or session.state != "online" or dev_id != self._dev_id
                    or self._selected not in ("", dev_id)):
                return -1
            session.native_replay(session.native_snapshot().epoch, command, sequence_id)
        return 0

    send_message = send_message_to_printer

    def check_cert(self):
        return 0

    def ping_bind(self, ping_code):
        return -7010

    bind = unbind = _unsupported

    def request_bind_ticket(self):
        return -7010, ""


def _native_sync_preset():
    """Copy the active machine preset's routing fields without retaining a host handle."""
    preset = orca.host.preset_bundle().current_printer_preset()
    if preset is None:
        return None
    host_type = str(preset.config_value("host_type") or "").strip().lower()
    if host_type != CREALITY_HOST_TYPE:
        return None
    host = str(preset.config_value("print_host") or "").strip()
    address = printer_address(host)
    port = str(preset.config_value("printhost_port") or "").strip()
    if address is None or (port and (not re.fullmatch(r"[0-9]{1,5}", port) or not 0 < int(port) <= 65535)):
        return None
    return {
        "name": str(preset.name), "host": host, "port": port,
        "address": address_text((address[0], int(port)) if port else address),
        "model": str(preset.config_value("printer_model") or ""),
        "agent": str(preset.config_value("printer_agent") or ""),
    }


class CrealityCfsSetup(orca.script.ScriptPluginCapabilityBase):
    """Assign the CFS agent through Orca's ordinary, unsaved preset edit path."""

    def __init__(self):
        super().__init__()
        self._language = "en"

    def get_name(self):
        return "Set up CFS synchronization"

    def on_load(self):
        self._language = host_language()

    def execute(self):
        strings = ui_strings(self._language)
        try:
            begin_update = orca.host.preset.printer.begin_update
            show_message = orca.host.ui.message
            profile = _native_sync_preset()
        except (AttributeError, RuntimeError, ValueError):
            return orca.ExecutionResult.skipped(strings["native_sync_unavailable"])
        if profile is None:
            return orca.ExecutionResult.skipped(strings["native_sync_no_profile"])
        if profile["agent"] == NATIVE_CFS_AGENT_ID:
            return orca.ExecutionResult.skipped(strings["native_sync_already"])
        try:
            answer = show_message(strings["native_sync_confirm"].format(**profile), title=strings["native_sync_title"],
                                  buttons="yes_no", icon="question")
            if answer != "yes":
                return orca.ExecutionResult.skipped(strings["native_sync_cancelled"])
            if _native_sync_preset() != profile:
                return orca.ExecutionResult.skipped(strings["native_sync_changed"])
            transaction = begin_update()
            if transaction.target_name != profile["name"] or _native_sync_preset() != profile:
                return orca.ExecutionResult.skipped(strings["native_sync_changed"])
            transaction.set("printer_agent", NATIVE_CFS_AGENT_ID)
            transaction.commit()
            if _native_sync_preset() == {**profile, "agent": NATIVE_CFS_AGENT_ID}:
                return orca.ExecutionResult.success(strings["native_sync_assigned"])
        except (AttributeError, RuntimeError, TypeError, ValueError):
            pass
        return orca.ExecutionResult.skipped(strings["native_sync_unconfirmed"])


def on_ui_thread():
    """True on OrcaSlicer's UI thread, the only one where its permission prompt waits for an answer."""
    return threading.current_thread() is threading.main_thread()


def orca_model_folder():
    """The folder where OrcaSlicer keeps the files it hands to the plugin for Send and Print.

    OrcaSlicer writes them below ``<temporary folder>/orcaslicer_model/``, in a new
    subfolder each time it starts. Its temporary folder is the system one on Windows and
    macOS, and ``orcaslicer_<user id>`` inside it elsewhere. Read from the environment, as
    OrcaSlicer reads it, without touching the disk. None when it cannot be told.
    """
    if os.name == "nt":
        base = os.environ.get("TMP") or os.environ.get("TEMP")
    else:
        base = os.environ.get("TMPDIR") or os.environ.get("TMP") or os.environ.get("TEMP") or "/tmp"
    if not base or not os.path.isabs(base):
        return None
    if os.name != "nt" and hasattr(os, "getuid") and os.uname().sysname != "Darwin":
        base = os.path.join(base, "orcaslicer_%d" % os.getuid())
    return os.path.join(base, "orcaslicer_model")


def declare_permissions():
    """Tell OrcaSlicer, while it loads the plugin, what the plugin needs, so it asks once.

    Threads keep the printer's connection. Reading OrcaSlicer's own model folder lets
    Send and Print read the sliced plate OrcaSlicer hands over: its path changes every
    time OrcaSlicer starts, so a grant for one file would be asked for again each time.
    The printer's address cannot be declared here: it is kept in the plugin's folder,
    and the host names that folder only once the plugin runs. The plugin asks about an
    address on OrcaSlicer's UI thread before it connects, and OrcaSlicer remembers the answer.
    """
    request = getattr(orca, "request_permissions", None)
    if not callable(request):
        return
    folder = orca_model_folder()
    if folder is not None:
        try:
            request(threading=True, fs_read=[folder + "/*"])
            return
        except (TypeError, ValueError):
            pass
    try:
        request(threading=True)
    except (TypeError, ValueError):
        # An older host without that permission; it asks when the thread starts.
        pass


@orca.plugin
class CrealityConnectPlugin(orca.base):
    def register_capabilities(self):
        declare_permissions()
        orca.register_capability(CrealityConnectScreen)
        if _PAGE_BASE is not None:
            orca.register_capability(CrealityConnectLauncher)
        if _AGENT_BASE is not object:
            orca.register_capability(CrealityFilamentAgent)
            orca.register_capability(CrealityCfsSetup)
