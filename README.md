# OrcaSlicer Plugins

Custom Python plugins for **OrcaSlicer**'s plugin system (PR #14530), built on the
`orca` host API.

## Repository Layout

Each plugin lives in its own directory under `plugins/`:

*   **[`plugins/print-farm/`](plugins/print-farm/)** — cross-vendor dashboard of your networked 3D printers:
    live status, temperatures and print progress for Moonraker / OctoPrint /
    generic hosts, with each printer's web interface one click away. OrcaSlicer's
    own Multi-device tab is Bambu-only; this covers everyone. Its `print-farm-vX.Y.Z`
    GitHub release and trusted Orca Cloud publication are automated.
*   **[`plugins/bumpmesh/`](plugins/bumpmesh/)** — experimental integration for
    transferring current Orca model geometry into BumpMesh by CNC Kitchen
    through the Plugin Pages API. It keeps a manual release kit pending CNC
    Kitchen's decision about taking over the integration.

*   **FHSL texture libraries** — three independent texture packs with checked image inventories and deterministic builds.
    * [Hard Surface](plugins/fhsl-hard-surface/) — 53 height maps.
    * [Nature & Organics](plugins/fhsl-nature-organics/) — 38 height maps.
    * [Textiles & Materials](plugins/fhsl-textiles-materials/) — 48 height maps.
    Each pack's prefixed GitHub tag builds one draft release. Publishing that release
    starts the pack's own Orca Cloud workflow.

Every plugin directory owns its runtime source, version, `README.md`,
`description.md`, `CHANGELOG.md`, package builder, tests and publishing notes.
Plugins are built and released independently; a release never takes notes or
assets from another plugin directory.

## Local Installation

To load a plugin into OrcaSlicer:

1. Locate the native plugins directory:
   * **Windows:** `%APPDATA%/OrcaSlicer/orca_plugins/`
   * **Linux:** `~/.config/OrcaSlicer/orca_plugins/`
2. Copy the plugin's folder (e.g. `plugins/print-farm/`) into that directory.
3. Restart OrcaSlicer so the built-in Plugin Manager discovers the manifest.

## Publishing

The Plugin Hub accepts manifest versions only as three numeric components in
`X.Y.Z` form (for example, `0.1.0`). Pre-release or build suffixes such as
`0.1.0-alpha.1`, `0.1.0-rc1`, and `0.1.0+build.4` are rejected. Mark alpha or
beta maturity in the listing text instead of the version field.

Print Farm and the FHSL packs each use their own tag prefix and Orca Cloud Release workflow URL. Print Farm
uses `print-farm-vX.Y.Z`. FHSL uses `fhsl-hard-surface-vX.Y.Z`,
`fhsl-nature-organics-vX.Y.Z`, and `fhsl-textiles-materials-vX.Y.Z`.
When the owner publishes a stable GitHub Release, GitHub OIDC authenticates
the workflow and Orca Cloud updates the listing from that release's checked
wheel, changelog and plugin `description.md`. Edit the repository file to
change the description for future releases.
See [Orca Cloud's GitHub publishing guide](https://cloud.orcaslicer.com/wiki/#publish-from-github).
BumpMesh keeps its own manual publishing kit and instructions
until CNC Kitchen decides whether to take over the integration.

The release console discovers projects under `plugins/<slug>/`. Each package
declares its distribution and version in `pyproject.toml`. By convention its
builder is `build_package.py`, the build workflow is `release-<slug>.yml`,
and `publish-<slug>-orcacloud.yml` routes published `<slug>-vX.Y.Z` releases
to that plugin's Orca Cloud listing. The workflows live in `.github/workflows/`.
A custom builder or shared workflow can be declared in the package's
`[tool.orca-release]` table. See the FHSL packages for a shared builder with
arguments. Checkouts with an unfinished release configuration also appear in
the menu with the missing requirement.

## FHSL builds and diagnostics

The release builder needs Python 3.12+ and Pillow 11.3.0. From this checkout:

```powershell
python tools/fhsl_package.py --plugin fhsl-hard-surface
python -m unittest discover -s tests -p 'test_fhsl*.py' -v
```

Each build writes `wheels/`, `SHA256SUMS` and `RELEASE_NOTES.md` under the
selected plugin's `dist/release-X.Y.Z/`. The builder checks the full image
contents and exact texture manifest before auditing the wheel. The internal
import modules are short (`fhslh`, `fhsln`, `fhslt`, maps in `t/`) to keep installed
Windows paths well below 260 characters. Distribution identities and existing library capability
names are preserved. PNG L8 format
alone does not establish that every OrcaSlicer installation loads the full pack.

For missing-texture reports, run the read-only inspector with the data directory
shown by OrcaSlicer's configuration-folder command:

```powershell
python tools/inspect_fhsl.py --data-dir '<OrcaSlicer data directory>' > fhsl-report.json
```

The report lists installed copies, their enabled state and versions, texture
counts and wheel/extracted-file integrity. Account IDs are redacted and paths
are relative. PNG pixel decoding and the running host's capability registry
are outside the inspector's scope. A failed Windows native open probe is
reported separately from OrcaSlicer's own behavior.

## License

Open-source under the **AGPL v3** license.
