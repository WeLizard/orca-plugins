# Publishing Print Farm

Print Farm is released independently from every other plugin in this
repository. Its version is defined by `PLUGIN_VERSION` and the PEP 723 metadata
in `printers_plugin.py`; both values must match the newest numeric section in
`CHANGELOG.md`.

## Build

```powershell
python build_package.py
```

The command creates the installable wheel under
`dist/release-X.Y.Z/wheels/`, a staged package under
`dist/release-X.Y.Z/printers-X.Y.Z/`, checksums and release notes derived only
from this directory's changelog. A new build replaces that versioned output
directory; preserve any candidate already being tested before rebuilding.
The source checkout is the development form; Print Farm
has no separate localhost/prod backend contour, so a second byte-identical dev
wheel is intentionally not produced. As with the FilamentHub plugin, the wheel
contains one Python module with the validated locale catalogs embedded; the
staged package also keeps the standalone JSON files for review and translation.

## Release

1. Verify the wheel in a compatible OrcaSlicer build.
2. Check that the existing Print Farm listing is linked to `WeLizard/orca-plugins`
   in **Edit plugin > GitHub publishing**.
3. Create and push the Print Farm tag `print-farm-vX.Y.Z`.
   The tag must contain the current trusted-publishing workflow. Published tags
   are immutable: if an older tag contains an invalid workflow, create a new
   plugin version instead of repointing or republishing that tag.
4. The Print Farm workflow tests and builds only `plugins/print-farm/`, creates
   the matching draft GitHub release and uploads the verified assets.
5. After checking the draft assets, publish that GitHub release through the
   owner's authenticated session. The resulting `release.published` event
   starts [Print Farm's Orca Cloud workflow](../../.github/workflows/publish-orcacloud.yml).
   It sends the verified wheel, changelog and [description.md](description.md)
   from the release commit to the connected listing. The file replaces the
   listing description on each release.
6. Verify the GitHub release, Orca Cloud card and downloadable wheel before
   announcing the update.

The owner performs the push and final publication checks.
