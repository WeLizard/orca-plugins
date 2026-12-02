# Publishing Creality Connect

Creality Connect is released on its own: its own version, its own tag, its own GitHub release and its own page on Orca Cloud. The repository holds other plugins; their releases do not touch this one.

## Version

The version is written twice in `creality_connect_plugin.py`: in the header block (`# version = "..."`) and in `PLUGIN_VERSION`. The builder refuses to build when they differ.

Each part of the version counts to ten: after `0.0.10` comes `0.1.0`. A version that has not been published keeps its number; changes go into its section of `CHANGELOG.md` and the package is rebuilt.

The top section of `CHANGELOG.md` must be `## <version>`. Its text becomes the GitHub release notes and the changelog on Orca Cloud.

## Build and check locally

```
python -m pytest
node --test test_protocol.js test_exclusion_protocol.js test_history.js test_camera_ui.js test_job_upload_protocol.js test_filament_catalog.js
python validate_locales.py
python build_package.py
```

The builder writes into `dist/release-<version>/`:

- `wheels/creality_connect-<version>-py3-none-any.whl` - the package to install or upload;
- `SHA256SUMS` - its checksum;
- `RELEASE_NOTES.md` - the text of the GitHub release;
- `creality-connect-<version>/` - the same module unpacked, with `description.md`.

Two builds of the same sources give the same bytes on any system, so the checksum identifies what was tested: the wheel the release workflow builds is the wheel you tried.

## Release

1. Install the wheel in OrcaSlicer through **Plugins > Install local plugin** and go through the screen with a printer. Publish only a version whose wheel was tested.
2. Push the commits to `main`.
3. Push the tag `creality-connect-v<version>`. `release-creality-connect.yml` checks the tag against the version, runs the tests, builds the package and creates a **draft** GitHub release with the wheel and `SHA256SUMS`.
4. Compare the checksum in the draft with the one you tested, then publish the draft on GitHub.
5. Publishing the release starts `publish-creality-connect-orcacloud.yml`. It checks the release once more and sends it to the plugin's page on Orca Cloud.

A published release is never replaced: a fix gets a new version.

## What Orca Cloud receives

| What | Where it comes from |
| --- | --- |
| Version | the tag, after `creality-connect-v` |
| Package | the wheel attached to the GitHub release |
| Changelog | the release notes, the `## Creality Connect <version>` section |
| Description | `description.md` at the released commit |

The description on the plugin's page is replaced by `description.md` with every release. An edit made on the site is lost at the next release, so edit the file. Orca Cloud accepts 100 to 10,000 characters; the builder checks this. Links in it must be full links. An image is written as a path relative to `description.md` and is shown from the released commit. The icon is still set on the site.

Before anything is sent the workflow checks that the tag, the wheel's name and version, its checksum, the release notes and the description agree. If they do not, the run fails and nothing is published.

## First release: connect the plugin's page

The publish workflow needs the address of this plugin's page, `PUBLISH_URL` in `.github/workflows/publish-creality-connect-orcacloud.yml`. With an empty address the workflow stops at its first step. Version 0.0.1 went through these steps on 2026-12-02 and the address is set; they stay here for reference.

1. Create the plugin on Orca Cloud by uploading the tested wheel by hand.
2. On Orca Cloud open **Plugins > Shared > Creality Connect > Edit plugin > GitHub publishing**, enter the repository and press **Connect**.
3. Copy the **Release workflow URL** shown there into `PUBLISH_URL` and commit it before the tag of the next version.

Orca Cloud's guide: https://cloud.orcaslicer.com/wiki/#publish-from-github

The workflow's log is public. It prints only the outcome, the version and the risk level; the full answer of Orca Cloud's checks is on the plugin's page.
