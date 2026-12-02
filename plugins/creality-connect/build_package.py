"""Build the installable Creality Connect package.

OrcaSlicer imports one top-level module from the wheel, so this merges the
plugin, its channel driver, its job and local HTTP code into that module, puts
the screen files and the translations next to it and packs it all as a wheel::

    python build_package.py

    dist/release-<version>/wheels/creality_connect-<version>-py3-none-any.whl
    dist/release-<version>/SHA256SUMS
    dist/release-<version>/RELEASE_NOTES.md              the text of the GitHub release
    dist/release-<version>/creality-connect-<version>/   the same files, unpacked

The wheel is written directly, entry by entry, so two builds of the same
sources give the same bytes.

The release workflows call this file too: ``--orcacloud-metadata`` checks a
published GitHub release against its wheel and writes what Orca Cloud is sent.
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import hashlib
import io
import json
import re
import shutil
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "creality_connect_plugin.py"
DRIVER = ROOT / "creality_connect_driver.py"
JOBS = ROOT / "creality_connect_jobs.py"
LOCAL_HTTP = ROOT / "creality_connect_local_http.py"
LOCALES = ROOT / "creality_connect_locales"
ASSETS = ROOT / "creality_connect_ui"
DESCRIPTION = ROOT / "description.md"
CHANGELOG = ROOT / "CHANGELOG.md"
PRODUCT_NAME = "Creality Connect"
# A release of this plugin is tagged creality-connect-v<version>; the repository holds other plugins.
TAG_PREFIX = "creality-connect-v"
# Where the description lives in the repository. Orca Cloud resolves the images it names from here.
DESCRIPTION_PATH = "plugins/creality-connect/description.md"
# Orca Cloud's rule for a public plugin's description, in characters.
DESCRIPTION_MIN = 100
DESCRIPTION_MAX = 10_000
CHANGELOG_MAX_BYTES = 4000
CHECKSUM_NOTE = "Package checksums are available in `SHA256SUMS`."
ASSET_NAMES = ("page.html", "config.html", "protocol.js",
               "app.js", "panels.js", "look_creality.js", "look_mainsail.js", "look_fluidd.js", "start.js",
               "app.css", "look_creality.css", "look_mainsail.css", "look_fluidd.css")
MODULE = "creality_connect_plugin"
DISTRIBUTION = "creality_connect"
PLUGIN_ID = "creality-connect"
DRIVER_BEGIN = "# BEGIN CC_DRIVER"
DRIVER_END = "# END CC_DRIVER"
JOBS_BEGIN = "# BEGIN CC_JOBS"
JOBS_END = "# END CC_JOBS"
LOCAL_HTTP_BEGIN = "# BEGIN CC_LOCAL_HTTP"
LOCAL_HTTP_END = "# END CC_LOCAL_HTTP"

# What the released module may import. The plugin reaches a printer over plain
# sockets and keeps a few files in its own folder; it needs nothing else.
# Adding a name here widens what OrcaSlicer and Orca Cloud see the plugin do,
# so it is a decision to name in the change, not a formality.
ALLOWED_IMPORTS = frozenset({
    "base64", "collections", "errno", "hashlib", "http.client", "http.server", "json", "os", "pathlib", "queue", "re",
    "socket", "stat", "struct", "threading", "time", "urllib.parse", "xml.etree",
    "zipfile", "zlib", "orca",
})
# No other programs or dynamic code. The Device server binds through HTTPServer.
FORBIDDEN_NAMES = frozenset({"eval", "exec", "compile", "__import__", "open_new", "startfile"})
FORBIDDEN_ATTRIBUTES = frozenset({
    "bind", "listen", "accept", "system", "popen", "spawnv", "execv", "startfile", "create_server",
})


def plugin_metadata(source: str) -> dict:
    lines = source.splitlines()
    try:
        start = lines.index("# /// script")
        end = lines.index("# ///", start + 1)
    except ValueError as error:
        raise ValueError("PEP 723 metadata block is missing") from error
    body = []
    for line in lines[start + 1:end]:
        if not line.startswith("#"):
            raise ValueError("Every PEP 723 metadata line must be a comment")
        body.append(line[2:] if line.startswith("# ") else line[1:])
    metadata = tomllib.loads("\n".join(body))
    plugin = metadata.get("tool", {}).get("orcaslicer", {}).get("plugin", {})
    if plugin.get("id") != PLUGIN_ID:
        raise ValueError("Plugin id must remain %r" % PLUGIN_ID)
    version = plugin.get("version")
    if not isinstance(version, str) or re.fullmatch(r"\d+\.\d+\.\d+", version) is None:
        raise ValueError("Plugin version must use numeric X.Y.Z format")
    # Each part counts to ten: after 0.0.10 comes 0.1.0.
    if any(int(part) > 10 for part in version.split(".")):
        raise ValueError("No part of the version may exceed 10")
    if metadata.get("dependencies") != []:
        raise ValueError("The plugin has no dependencies; its wheel carries none")
    return metadata


def runtime_version(source: str) -> str:
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "PLUGIN_VERSION" for target in node.targets
        ):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    raise ValueError("PLUGIN_VERSION constant is missing")


def current_version() -> str:
    source = SOURCE.read_text(encoding="utf-8")
    version = plugin_metadata(source)["tool"]["orcaslicer"]["plugin"]["version"]
    if runtime_version(source) != version:
        raise ValueError("Metadata version %r does not match PLUGIN_VERSION" % version)
    return version


def _top_level_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _with_module(source: str, path: Path, begin: str, end: str) -> str:
    """Put a bundled module's definitions where the plugin imports them."""
    if source.count(begin) != 1 or source.count(end) != 1:
        raise ValueError(f"{path.name} import markers are missing or repeated")
    head, rest = source.split(begin, 1)
    imported_block, tail = rest.split(end, 1)
    module = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    module_tree = ast.parse(module, filename=path.name)
    imported = {
        alias.name
        for node in ast.parse(imported_block.strip()).body if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    defined = _top_level_names(module_tree)
    if not imported or not imported <= defined:
        raise ValueError(f"the plugin imports names that {path.name} does not define: {sorted(imported - defined)}")
    clashes = (defined - {"__all__"}) & _top_level_names(ast.parse(head + tail))
    if clashes:
        raise ValueError(f"names defined by both the plugin and {path.name}: {sorted(clashes)}")
    return head + f"# {path.name}, merged by build_package.py.\n" + module.rstrip("\n") + "\n" + tail.lstrip("\n")


def package_files() -> dict[str, bytes]:
    """The texts and page files that travel next to the module, by their path in the wheel.

    They stay plain files rather than literals inside the module: Orca Cloud's automatic check
    does not read a module this large, and OrcaSlicer lets a plugin read its own folder.
    """
    files = {}
    for path in sorted(LOCALES.glob("*.json")):
        catalog = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(catalog, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in catalog.items()
        ):
            raise ValueError("invalid locale catalog: %s" % path.name)
        files["%s/%s" % (LOCALES.name, path.name)] = path.read_bytes().replace(b"\r\n", b"\n")
    if "%s/en.json" % LOCALES.name not in files:
        raise ValueError("the English catalog is required")
    present = sorted(path.name for path in ASSETS.iterdir() if path.is_file())
    if present != sorted(ASSET_NAMES):
        raise ValueError("creality_connect_ui holds %s, expected %s" % (present, sorted(ASSET_NAMES)))
    for name in ASSET_NAMES:
        files["%s/%s" % (ASSETS.name, name)] = (ASSETS / name).read_bytes().replace(b"\r\n", b"\n")
    return files


def release_violations(source: str) -> list[str]:
    """What in the released module goes beyond what the plugin is meant to do."""
    problems = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in ALLOWED_IMPORTS:
                    problems.append("import %s" % alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module not in ALLOWED_IMPORTS:
                problems.append("from %s import ..." % node.module)
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            problems.append("use of %s" % node.id)
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRIBUTES:
            problems.append("use of .%s" % node.attr)
    return sorted(set(problems))


def release_source() -> str:
    source = SOURCE.read_text(encoding="utf-8").replace("\r\n", "\n")
    plugin_metadata(source)
    source = _with_module(source, DRIVER, DRIVER_BEGIN, DRIVER_END)
    source = _with_module(source, JOBS, JOBS_BEGIN, JOBS_END)
    release = _with_module(source, LOCAL_HTTP, LOCAL_HTTP_BEGIN, LOCAL_HTTP_END)
    build_marker = '_BUILD_ID = ""'
    if release.count(build_marker) != 1:
        raise ValueError("the build identifier marker is missing or repeated")
    # The identifier covers the files next to the module too, so a changed text gives a new build.
    digest = hashlib.sha256(release.encode("utf-8"))
    for name, payload in sorted(package_files().items()):
        digest.update(name.encode("utf-8") + b"\0" + payload)
    build_id = digest.hexdigest()[:10]
    release = release.replace(build_marker, f'_BUILD_ID = "{build_id}"', 1)
    ast.parse(release, filename=MODULE + ".py[release]")
    violations = release_violations(release)
    if violations:
        raise ValueError("the release module goes beyond its limits: " + "; ".join(violations))
    return release


def _record_digest(payload: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest())
    return "sha256=" + digest.rstrip(b"=").decode("ascii")


def _core_metadata(version: str) -> bytes:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if project.get("dependencies") != []:
        raise ValueError("pyproject.toml must declare no dependencies")
    authors = project.get("authors") or [{}]
    fields = {
        "Name": project.get("name"),
        "Summary": project.get("description"),
        "Author": authors[0].get("name"),
        "Requires-Python": project.get("requires-python"),
    }
    if not all(isinstance(value, str) and value for value in fields.values()):
        raise ValueError("pyproject.toml project metadata is incomplete")
    # LF only: OrcaSlicer's wheel reader keeps a CR as part of a field on Windows.
    lines = ["Metadata-Version: 2.4", "Name: " + fields["Name"], "Version: " + version,
             "Summary: " + fields["Summary"], "Author: " + fields["Author"],
             "Requires-Python: " + fields["Requires-Python"], "", ""]
    return "\n".join(lines).encode("utf-8")


def write_wheel(module_bytes: bytes, version: str, wheels_dir: Path) -> Path:
    dist_info = "%s-%s.dist-info" % (DISTRIBUTION, version)
    payloads = {
        MODULE + ".py": module_bytes,
        **package_files(),
        dist_info + "/METADATA": _core_metadata(version),
        dist_info + "/WHEEL": (
            "Wheel-Version: 1.0\n"
            "Generator: creality-connect build_package.py\n"
            "Root-Is-Purelib: true\n"
            "Tag: py3-none-any\n"
            "\n"
        ).encode("utf-8"),
        dist_info + "/top_level.txt": (MODULE + "\n").encode("utf-8"),
    }
    rows = [[name, _record_digest(payloads[name]), str(len(payloads[name]))] for name in sorted(payloads)]
    rows.append([dist_info + "/RECORD", "", ""])
    record = io.StringIO(newline="")
    csv.writer(record, lineterminator="\n").writerows(rows)
    payloads[dist_info + "/RECORD"] = record.getvalue().encode("utf-8")

    wheels_dir.mkdir(parents=True, exist_ok=True)
    wheel_path = wheels_dir / ("%s-%s-py3-none-any.whl" % (DISTRIBUTION, version))
    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(payloads):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, payloads[name])
    return wheel_path


def validate_wheel(wheel_path: Path, version: str) -> None:
    dist_info = "%s-%s.dist-info" % (DISTRIBUTION, version)
    expected = {MODULE + ".py"} | {dist_info + "/" + name for name in ("METADATA", "WHEEL", "top_level.txt", "RECORD")}
    expected |= {"%s/%s" % (folder, name) for folder, names in
                 ((LOCALES.name, [path.name for path in LOCALES.glob("*.json")]), (ASSETS.name, ASSET_NAMES))
                 for name in names}
    with zipfile.ZipFile(wheel_path) as archive:
        names = set(archive.namelist())
        if names != expected:
            raise ValueError("wheel contents differ from the release contract: %s" % sorted(names ^ expected))
        if archive.read(dist_info + "/top_level.txt") != (MODULE + "\n").encode("ascii"):
            raise ValueError("OrcaSlicer requires exactly one top-level module")
        metadata = archive.read(dist_info + "/METADATA")
        if b"\r" in metadata:
            raise ValueError("wheel METADATA must use LF line ends")
        if ("Version: %s\n" % version).encode("ascii") not in metadata:
            raise ValueError("wheel METADATA does not carry version %s" % version)
        if runtime_version(archive.read(MODULE + ".py").decode("utf-8")) != version:
            raise ValueError("PLUGIN_VERSION inside the wheel is not %s" % version)
        for row in csv.reader(io.StringIO(archive.read(dist_info + "/RECORD").decode("utf-8"))):
            if row[1] and _record_digest(archive.read(row[0])) != row[1]:
                raise ValueError("RECORD digest mismatch for %s" % row[0])


def changelog_section(version: str) -> str:
    """The text under the top ``## <version>`` heading of CHANGELOG.md."""
    lines = CHANGELOG.read_text(encoding="utf-8").splitlines()
    headings = [
        (index, match.group(1))
        for index, line in enumerate(lines)
        if (match := re.fullmatch(r"## (\d+\.\d+\.\d+)", line.strip()))
    ]
    if not headings:
        raise ValueError("CHANGELOG.md has no '## X.Y.Z' section")
    if headings[0][1] != version:
        raise ValueError("The top CHANGELOG.md section is %s, expected %s" % (headings[0][1], version))
    end = headings[1][0] if len(headings) > 1 else len(lines)
    body = "\n".join(lines[headings[0][0] + 1:end]).strip()
    if not body:
        raise ValueError("CHANGELOG.md section %s is empty" % version)
    return body


def render_release_notes(version: str) -> str:
    return "## %s %s\n\n%s\n\n%s\n" % (PRODUCT_NAME, version, changelog_section(version), CHECKSUM_NOTE)


def checked_description(text: str) -> str:
    """The description as Orca Cloud takes it, or the reason it would not show as written.

    Orca Cloud shows an image named by a path from the released commit, so the
    file has to be in the repository, in the plugin's folder. Every other target
    must be a full link: Orca Cloud leaves it as written.
    """
    if not DESCRIPTION_MIN <= len(text.strip()) <= DESCRIPTION_MAX:
        raise ValueError("description.md must hold %d to %d characters, it holds %d"
                         % (DESCRIPTION_MIN, DESCRIPTION_MAX, len(text.strip())))
    for image, target in re.findall(r"(!?)\[[^\]]*\]\(\s*<?([^)>\s]*)>?[^)]*\)", text):
        if re.match(r"https?://[^/\s]+\.[^/\s]+", target):
            continue
        if not image:
            raise ValueError("description.md: the link %r must be a full link" % target)
        path = (ROOT / target).resolve() if target else None
        if path is None or not path.is_file() or ROOT not in path.parents:
            raise ValueError("description.md: the image %r is neither a file in the plugin's folder "
                             "nor a full link" % target)
    return text


def orcacloud_metadata(release: dict, wheel_path: Path, checksums: str, description: str) -> dict:
    """Check a published GitHub release against its wheel; return what Orca Cloud is sent.

    ``release`` is ``gh release view --json tagName,isDraft,isPrerelease,body``.
    The version comes from the tag, the changelog from the release notes and the
    description from the repository at that tag. Anything that does not agree
    raises ``ValueError`` and nothing is sent.
    """
    match = re.fullmatch(re.escape(TAG_PREFIX) + r"(\d+\.\d+\.\d+)", str(release.get("tagName")))
    if match is None:
        raise ValueError("The release tag is not %s<version>" % TAG_PREFIX)
    version = match.group(1)
    if release.get("isDraft") or release.get("isPrerelease"):
        raise ValueError("Only a published, non-prerelease GitHub release is sent to Orca Cloud")
    expected_name = "%s-%s-py3-none-any.whl" % (DISTRIBUTION, version)
    if wheel_path.name != expected_name:
        raise ValueError("Expected the wheel %s, got %s" % (expected_name, wheel_path.name))
    digests = [
        fields[0].lower()
        for fields in (line.split(maxsplit=1) for line in checksums.splitlines() if line.strip())
        if len(fields) == 2 and Path(fields[1].removeprefix("*").removeprefix("./")).name == expected_name
    ]
    if len(digests) != 1:
        raise ValueError("SHA256SUMS must hold exactly one line for the plugin wheel")
    if digests[0] != hashlib.sha256(wheel_path.read_bytes()).hexdigest():
        raise ValueError("The released wheel does not match SHA256SUMS")
    validate_wheel(wheel_path, version)

    heading = "## %s %s" % (PRODUCT_NAME, version)
    lines = str(release.get("body") or "").splitlines()
    if heading not in lines:
        raise ValueError("The release notes have no %r section" % heading)
    notes = []
    for line in lines[lines.index(heading) + 1:]:
        if line.startswith("## ") or line.startswith("Package checksums are available"):
            break
        notes.append(line)
    changelog = "\n".join(notes).strip()
    if not changelog:
        raise ValueError("The release notes section of %s is empty" % version)
    encoded = changelog.encode("utf-8")
    if len(encoded) > CHANGELOG_MAX_BYTES:
        changelog = encoded[:CHANGELOG_MAX_BYTES].decode("utf-8", errors="ignore").rstrip()
    return {
        "version": version,
        "changelog": changelog,
        "description": checked_description(description),
        "description_path": DESCRIPTION_PATH,
    }


def _empty_dir(path: Path) -> None:
    if path.exists():
        for child in path.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
    path.mkdir(parents=True, exist_ok=True)


def build(output_root: Path) -> Path:
    """Build the release under ``output_root`` and return the wheel's path."""
    version = current_version()
    if not DESCRIPTION.is_file():
        raise FileNotFoundError("Plugin Hub description is missing: %s" % DESCRIPTION)
    checked_description(DESCRIPTION.read_text(encoding="utf-8"))
    release_notes = render_release_notes(version)
    module_bytes = release_source().encode("utf-8")

    package_dir = output_root / ("%s-%s" % (PLUGIN_ID, version))
    _empty_dir(package_dir)
    (package_dir / (MODULE + ".py")).write_bytes(module_bytes)
    for name, payload in package_files().items():
        (package_dir / name).parent.mkdir(exist_ok=True)
        (package_dir / name).write_bytes(payload)
    shutil.copy2(DESCRIPTION, package_dir / DESCRIPTION.name)
    plugin = plugin_metadata(SOURCE.read_text(encoding="utf-8"))["tool"]["orcaslicer"]["plugin"]
    (package_dir / "package-metadata.json").write_text(json.dumps({
        "id": plugin["id"],
        "name": plugin["name"],
        "description": plugin["description"],
        "author": plugin["author"],
        "version": version,
        "entry_file": MODULE + ".py",
        "sha256": hashlib.sha256(module_bytes).hexdigest(),
        "locales": sorted(path.stem for path in LOCALES.glob("*.json")),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    wheels_dir = output_root / "wheels"
    _empty_dir(wheels_dir)
    wheel_path = write_wheel(module_bytes, version, wheels_dir)
    validate_wheel(wheel_path, version)
    (output_root / "SHA256SUMS").write_text(
        "%s  %s\n" % (hashlib.sha256(wheel_path.read_bytes()).hexdigest(),
                      wheel_path.relative_to(output_root).as_posix()),
        encoding="utf-8", newline="\n",
    )
    (output_root / "RELEASE_NOTES.md").write_text(release_notes, encoding="utf-8", newline="\n")
    return wheel_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Creality Connect OrcaSlicer plugin package")
    parser.add_argument("--output", type=Path, default=None,
                        help="Output root (default: dist/release-<current version>)")
    parser.add_argument("--orcacloud-metadata", nargs=4, type=Path, default=None,
                        metavar=("RELEASE_JSON", "WHEEL", "SHA256SUMS", "OUTPUT"),
                        help="Check a published GitHub release and write the metadata for Orca Cloud")
    parser.add_argument("--check-tag", default=None, metavar="TAG",
                        help="Fail unless TAG is the release tag of the current version")
    args = parser.parse_args()
    if args.check_tag is not None:
        expected = TAG_PREFIX + current_version()
        if args.check_tag != expected:
            raise SystemExit("Release tag %r does not match the plugin version; expected %r"
                             % (args.check_tag, expected))
        print("%s is the tag of the current version" % expected)
        return 0
    if args.orcacloud_metadata:
        release_json, wheel, checksums, output = args.orcacloud_metadata
        metadata = orcacloud_metadata(
            json.loads(release_json.read_text(encoding="utf-8")), wheel,
            checksums.read_text(encoding="utf-8"), DESCRIPTION.read_text(encoding="utf-8"),
        )
        output.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8", newline="\n")
        print("%s %s: release checked" % (PRODUCT_NAME, metadata["version"]))
        return 0
    output_root = args.output.resolve() if args.output else ROOT / "dist" / ("release-" + current_version())
    wheel_path = build(output_root)
    print(wheel_path)
    print("sha256  " + hashlib.sha256(wheel_path.read_bytes()).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
