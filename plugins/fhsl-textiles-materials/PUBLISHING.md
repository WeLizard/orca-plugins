# Publishing FHSL — Textiles & Materials

This plugin lives in the shared `orca-plugins` monorepo and has an independent numeric version, changelog, and wheel. The import package (`fhslt`) is intentionally shorter than its stable distribution and plugin ID (`filamenthub_surface_textiles_materials`). Its GitHub Release tag is `fhsl-textiles-materials-vX.Y.Z`; the matching workflow builds and attaches only this plugin's wheel.

Build locally from the repository root with Python 3.12+ and Pillow installed:

```powershell
python tools/fhsl_package.py --plugin fhsl-textiles-materials
```

The wheel, `SHA256SUMS`, and `RELEASE_NOTES.md` are written under `plugins/fhsl-textiles-materials/dist/release-X.Y.Z/`. CI can pass `--output <release-root>` to write that same layout elsewhere.

In Orca Cloud, open **Edit plugin > GitHub publishing** for this existing
texture pack and connect `WeLizard/orca-plugins`.

Verify the exact wheel in OrcaSlicer and check the draft release assets before
publishing the GitHub Release. The publish workflow checks the tag, wheel and
checksum before sending this pack to its Orca Cloud listing.
