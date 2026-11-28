# Publishing FHSL — Hard Surface

This plugin lives in the shared `orca-plugins` monorepo and has an independent numeric version, changelog, and wheel. The import package (`fhslh`) is intentionally shorter than its stable distribution and plugin ID (`filamenthub_surface_hard_surface`). Its GitHub Release tag is `fhsl-hard-surface-vX.Y.Z`; the matching workflow builds and attaches only this plugin's wheel.

Build locally from the repository root with Python 3.12+ and Pillow installed:

```powershell
python tools/fhsl_package.py --plugin fhsl-hard-surface
```

The wheel, `SHA256SUMS`, and `RELEASE_NOTES.md` are written under `plugins/fhsl-hard-surface/dist/release-X.Y.Z/`. CI can pass `--output <release-root>` to write that same layout elsewhere.

In Orca Cloud, open **Edit plugin > GitHub publishing** for this existing
texture pack and connect `WeLizard/orca-plugins`.

Verify the exact wheel in OrcaSlicer and check the draft release assets before
publishing the stable GitHub Release.
[This pack's Orca Cloud workflow](../../.github/workflows/publish-fhsl-hard-surface-orcacloud.yml)
checks the tag, wheel and checksum before sending the wheel, changelog and
[description.md](description.md) from the release commit to the connected
listing. The file replaces the listing description on each release.
