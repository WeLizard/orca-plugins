"""A stand-in for OrcaSlicer's ``orca`` module, for tests.

It has only what the plugin uses of the real Plugin API, with the signatures of
OrcaSlicer/OrcaSlicer v2.5.2 (``src/slic3r/plugin``). Anything else the
plugin reaches for is written down in ``FakeHost.unknown`` and raises
``AttributeError``, so a test fails on a path OrcaSlicer does not have even when
the plugin's own error handling would have hidden it.
"""

import json
import sys
import threading


class NativeMachineState:
    """The readiness fields Orca v2.5.2 reads before it calls a job."""

    def __init__(self):
        self.connected = False
        self.reset_info()

    def reset_info(self):
        self.module_vers = {}
        self.full_push = False
        self.support_send_to_sd = False

    def connect(self, status, _dev_id, _reason):
        self.connected = status == 0
        if not self.connected:
            self.reset_info()

    def ingest(self, message):
        info = message.get("info", {})
        if info.get("command") == "get_version":
            for module in info["module"]:
                if module.get("name") and module.get("sw_ver"):
                    self.module_vers[module["name"]] = module
        print_info = message.get("print", {})
        if print_info.get("command") == "push_status":
            self.full_push |= print_info.get("msg") == 0
            if "support_send_to_sd" in print_info:
                self.support_send_to_sd = print_info["support_send_to_sd"] is True

    def is_info_ready(self, check_version=True):
        return self.connected and self.full_push and (not check_version or bool(self.module_vers))

    def can_send(self):
        return self.is_info_ready() and self.support_send_to_sd


class _Namespace:
    """A module of the host API with a fixed set of members."""

    def __init__(self, fake, path, /, **members):
        self.__dict__["_host"] = fake
        self.__dict__["_path"] = path
        self.__dict__.update(members)

    def __getattr__(self, name):
        path = "%s.%s" % (self._path, name)
        # Python itself looks for dunder names on a module; that is not the plugin asking.
        if path not in self._host.absent and not name.startswith("__"):
            self._host.unknown.append(path)
        raise AttributeError("OrcaSlicer has no %s" % path)


class _Preset:
    def __init__(self, host, name, config, visible=True, compatible=True):
        self.name = name
        self.is_visible = visible
        self.is_compatible = compatible
        self._host = host
        self._config = config

    def config_value(self, key):
        self._host.preset_keys_read.add(key)
        return self._config.get(key)


class _PresetCollection:
    def __init__(self, presets):
        self._presets = presets

    def size(self):
        return len(self._presets)

    def preset(self, index):
        if not 0 <= index < len(self._presets):
            raise IndexError("preset index out of range")
        return self._presets[index]


class _PresetBundle:
    def __init__(self, host, printers, selected=(), filaments=None):
        self._host = host
        self.printers = printers
        if filaments is not None:
            self.filaments = filaments
        self._selected = selected

    def current_filament_presets(self):
        return [preset for preset, _ in self._selected]

    def current_printer_preset(self):
        return self.printers.preset(self._host.current_printer_index) if self.printers.size() else None

    def full_config_value(self, key):
        if key != "filament_ids":
            raise AssertionError("unexpected config read: " + key)
        return ";".join(fid for _, fid in self._selected)


class _PresetTransaction:
    def __init__(self, host, bundle, target):
        self._host, self._bundle, self._target = host, bundle, target
        self.target_name = target.name
        self._staged = {}

    def set(self, key, value):
        if key != "printer_agent" or key in self._staged or not isinstance(value, str):
            raise ValueError("invalid printer setting")
        self._staged[key] = value

    def commit(self):
        if self._target is not self._bundle.current_printer_preset():
            raise RuntimeError("the edited preset changed")
        self._host.preset_changes.append((self.target_name, dict(self._staged)))
        self._target._config.update(self._staged)


class _Window:
    """What ``orca.host.ui.create_window`` returns."""

    def __init__(self, host, options):
        self.id = len(host.windows) + 1
        self.options = options
        self.posted = []
        self._open = True

    def post(self, data):
        self.posted.append(json.loads(json.dumps(data)))

    def close(self):
        self._open = False
        if self.options["on_close"] is not None:
            self.options["on_close"]()

    def is_open(self):
        return self._open


class _ExecutionResult:
    def __init__(self, status="", message="", data=""):
        self.status = status
        self.message = message
        self.data = data

    @staticmethod
    def success(message="", data=""):
        return _ExecutionResult("success", message, data)

    @staticmethod
    def skipped(message=""):
        return _ExecutionResult("skipped", message)


class FakeHost:
    """The host as one test sees it. ``install`` puts it in place of ``orca``."""

    def __init__(self, language="en", presets=(), storage=None, pages=True, permissions=True,
                 agent_api=True, filaments=(), filament_presets=()):
        self.unknown = []
        self.absent = set()
        self.preset_keys_read = set()
        self.permission_requests = []
        self.capabilities = []
        self.plugin_class = None
        self.windows = []
        self.configs = {}
        self.language = language
        self.ui_thread = threading.current_thread()
        self.invalid_thread_calls = []
        self.storage = storage
        self.in_callback = True
        self.current_printer_index = 0
        self.preset_changes = []
        self.dialogs = []
        self.answer_message = lambda: "no"
        printers = _PresetCollection([_Preset(self, name, dict(config)) for name, config in presets])
        selected = [(_Preset(self, name, config), fid) for name, config, fid in filaments]
        available = None if filament_presets is None else _PresetCollection([
            _Preset(self, name, config, visible, compatible) for name, config, visible, compatible in filament_presets
        ])
        bundle = _PresetBundle(self, printers, selected, available)
        host = self

        class PythonPluginBase:
            def __init__(self):
                self.posted = []

            def get_name(self):
                raise NotImplementedError

            def get_config(self):
                return json.dumps(host.configs.get(self.get_name(), {}))

            def on_load(self):
                pass

            def on_unload(self):
                pass

        class PagesPluginCapabilityBase(PythonPluginBase):
            def post_message(self, data):
                # The host turns the value into JSON; one it cannot encode is an error.
                self.posted.append(json.loads(json.dumps(data)))

        class ScriptPluginCapabilityBase(PythonPluginBase):
            pass

        class PrinterAgentBase(PythonPluginBase):
            pass

        class AgentInfo:
            def __init__(self, id, name, version, description):
                self.id, self.name, self.version, self.description = id, name, version, description

        def job_params(**fields):
            defaults = dict(dev_id="", project_name="", filename="", plate_index=0, connection_type="",
                            dev_ip="", task_use_ams=False, ams_mapping_info="", ams_mapping2="")
            if not fields.keys() <= defaults.keys():
                raise TypeError("unexpected Orca JobParams field")
            defaults.update(fields)
            return _Namespace(host, "orca.printer_agent.JobParams", **defaults)

        class base:
            def register_capabilities(self):
                pass

        def plugin(cls):
            if not (isinstance(cls, type) and issubclass(cls, base)):
                raise ValueError("@orca.plugin must decorate a subclass of orca.base")
            if host.plugin_class is not None:
                raise ValueError("exactly one @orca.plugin class is allowed per plugin")
            host.plugin_class = cls
            return cls

        def register_capability(cls):
            if not (isinstance(cls, type) and issubclass(cls, PythonPluginBase)):
                raise ValueError("Registered class must inherit from a PluginCapability base")
            host.capabilities.append(cls)

        def request_permissions(fs_read=(), fs_readwrite=(), network_http=(), network_socket=(),
                                process=(), threading=False, network=(), fs_create=(), fs_delete=()):
            for url in network:
                if not str(url).startswith(("http://", "https://")) or len(str(url)) < 8:
                    raise ValueError("request_permissions(network=...) requires an http(s) URL with a host")
            host.permission_requests.append({
                "fs_read": list(fs_read), "fs_readwrite": list(fs_readwrite),
                "network_http": list(network_http), "network_socket": list(network_socket),
                "process": list(process), "threading": bool(threading), "network": list(network),
                "fs_create": list(fs_create), "fs_delete": list(fs_delete),
            })

        def app_info():
            if threading.current_thread() is not host.ui_thread:
                host.invalid_thread_calls.append("app_info")
                raise RuntimeError("app_info() must be called on the main thread")
            return {"version": "2.5.2", "build": "f92a7c0", "mode": "editor", "language": host.language}

        def storage_folder():
            if not host.in_callback or host.storage is None:
                raise RuntimeError("plugin.storage() must be called from a plugin callback")
            return str(host.storage)

        def create_window(html, title="OrcaSlicer", width=820, height=600, on_message=None,
                          on_close=None, style=0, on_submit=None):
            window = _Window(host, {
                "html": html, "title": title, "width": width, "height": height,
                "on_message": on_message, "on_close": on_close, "style": style, "on_submit": on_submit,
            })
            host.windows.append(window)
            return window

        def begin_update(preset_name=""):
            target = bundle.current_printer_preset()
            if target is None or (preset_name and preset_name != target.name):
                raise ValueError("the target preset is unavailable")
            return _PresetTransaction(host, bundle, target)

        def message(text, title="OrcaSlicer", buttons="ok", icon="info"):
            host.dialogs.append((text, title, buttons, icon))
            return host.answer_message()

        members = {
            "base": base,
            "plugin": plugin,
            "register_capability": register_capability,
            "ExecutionResult": _ExecutionResult,
            "PythonPluginBase": PythonPluginBase,
            "script": _Namespace(self, "orca.script", ScriptPluginCapabilityBase=ScriptPluginCapabilityBase),
            "host": _Namespace(
                self, "orca.host",
                app_info=app_info,
                preset_bundle=lambda: bundle,
                preset=_Namespace(self, "orca.host.preset", printer=_Namespace(
                    self, "orca.host.preset.printer", begin_update=begin_update)),
                plugin=_Namespace(self, "orca.host.plugin", storage=storage_folder),
                ui=_Namespace(self, "orca.host.ui", create_window=create_window, message=message),
            ),
        }
        if agent_api:
            members["printer_agent"] = _Namespace(self, "orca.printer_agent",
                PrinterAgentBase=PrinterAgentBase, AgentInfo=AgentInfo,
                JobParams=job_params,
                FilamentSyncMode=_Namespace(self, "orca.printer_agent.FilamentSyncMode", Subscription=1))
        else:
            self.absent.add("orca.printer_agent")
        if pages:
            members["pages"] = _Namespace(self, "orca.pages", PagesPluginCapabilityBase=PagesPluginCapabilityBase)
        else:
            # An older OrcaSlicer: looking for the page API there is how a plugin finds out.
            self.absent.add("orca.pages")
        if permissions:
            members["request_permissions"] = request_permissions
        else:
            self.absent.add("orca.request_permissions")
        self.module = _Namespace(self, "orca", **members)

    def install(self):
        sys.modules["orca"] = self.module  # type: ignore[assignment]
        return self

    def load_plugin(self):
        """Do what OrcaSlicer does after importing the module; returns the capability."""
        if self.plugin_class is None:
            raise AssertionError("the module did not mark a class with @orca.plugin")
        # register_capabilities() runs outside any plugin callback (PythonPluginBridge.cpp),
        # so the host does not name the plugin's folder yet.
        self.in_callback = False
        self.plugin_class().register_capabilities()
        self.in_callback = True
        return self.capabilities[0]()
