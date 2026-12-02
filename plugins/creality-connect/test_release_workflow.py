"""The release path of Creality Connect: tag, GitHub release, Orca Cloud.

The two workflows cannot be run here, so these tests hold what must not drift:
which releases they act on, what is checked before anything is sent, and what
never reaches a public log.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
REPOSITORY = ROOT.parents[1]
sys.path.insert(0, str(ROOT))

import build_package  # noqa: E402

RELEASE = (REPOSITORY / ".github/workflows/release-creality-connect.yml").read_text(encoding="utf-8")
PUBLISH = (REPOSITORY / ".github/workflows/publish-creality-connect-orcacloud.yml").read_text(encoding="utf-8")
VERSION = build_package.current_version()
TAG = "creality-connect-v" + VERSION


def test_the_release_workflow_builds_a_draft_from_this_plugins_tag_only():
    assert "'creality-connect-v*'" in RELEASE
    assert "build_package.py --check-tag" in RELEASE
    assert "python -m pytest" in RELEASE and "node --test test_protocol.js" in RELEASE
    assert "sha256sum --check SHA256SUMS" in RELEASE
    assert "--verify-tag" in RELEASE
    # The owner publishes the draft; the workflow never does, and never starts the Orca Cloud one.
    assert "--draft" in RELEASE and "--draft=false" not in RELEASE
    assert "gh workflow run" not in RELEASE
    assert "persist-credentials: false" in RELEASE


def test_orca_cloud_gets_only_this_plugins_published_releases():
    assert "types: [published]" in PUBLISH
    assert "workflow_dispatch" not in PUBLISH
    assert "id-token: write" in PUBLISH and "audience=orcacloud" in PUBLISH
    assert "if: startsWith(github.event.release.tag_name, '%s')" % build_package.TAG_PREFIX in PUBLISH
    assert "build_package.py --orcacloud-metadata" in PUBLISH
    assert "sparse-checkout: plugins/creality-connect" in PUBLISH
    assert "ref: refs/tags/${{ github.event.release.tag_name }}" in PUBLISH
    # JSON with ';' or '@' in it is mangled by curl -F; --form-string sends it as written.
    assert '--form-string "metadata=$metadata"' in PUBLISH and '-F "metadata=$metadata"' not in PUBLISH
    assert '-F "files=@$PLUGIN_FILE"' in PUBLISH
    # The repository is public and so are its logs: Orca Cloud's check results stay out of them.
    assert "cat response.json" not in PUBLISH
    assert "{status: $status, version, level: .security.level}" in PUBLISH


def test_the_publish_address_is_this_plugins_own_or_not_set_yet():
    addresses = re.findall(r'^  PUBLISH_URL: "(.*)"$', PUBLISH, re.M)
    assert len(addresses) == 1
    plugin_url = r"https://api\.orcaslicer\.com/api/v1/plugin-publish/plugins/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/releases"
    assert addresses[0] == "" or re.fullmatch(plugin_url, addresses[0])
    # The address shared by a whole repository is refused once the repository has two plugins.
    assert "plugin-publish/releases" not in PUBLISH
    # An address that is not set stops the job before anything is downloaded or sent.
    assert PUBLISH.index("Require this plugin's publish address") < PUBLISH.index("actions/checkout")


def test_the_tag_check_accepts_the_current_version_and_nothing_else():
    script = [sys.executable, str(ROOT / "build_package.py"), "--check-tag"]
    assert subprocess.run(script + [TAG], capture_output=True).returncode == 0
    for wrong in ("v" + VERSION, "print-farm-v" + VERSION, TAG + ".1", "creality-connect-v9.9.9"):
        assert subprocess.run(script + [wrong], capture_output=True).returncode != 0


@pytest.fixture(scope="module")
def released(tmp_path_factory):
    """A built release as the publish workflow meets it after `gh release download`."""
    root = tmp_path_factory.mktemp("release")
    wheel = build_package.build(root)
    return {
        "wheel": wheel,
        "checksums": "%s  ./%s\n" % (hashlib.sha256(wheel.read_bytes()).hexdigest(), wheel.name),
        "release": {"tagName": TAG, "isDraft": False, "isPrerelease": False,
                    "body": (root / "RELEASE_NOTES.md").read_text(encoding="utf-8")},
        "description": build_package.DESCRIPTION.read_text(encoding="utf-8"),
    }


def metadata(released, **changes):
    case = dict(released, **changes)
    return build_package.orcacloud_metadata(case["release"], case["wheel"], case["checksums"], case["description"])


def test_a_good_release_gives_orca_cloud_the_version_the_notes_and_the_description(released):
    sent = metadata(released)
    assert sent["version"] == VERSION
    notes = build_package.changelog_section(VERSION).encode("utf-8")
    expected = notes[:build_package.CHANGELOG_MAX_BYTES].decode("utf-8", errors="ignore").rstrip()
    assert sent["changelog"] == expected and "SHA256SUMS" not in sent["changelog"]
    assert sent["description"] == released["description"]
    assert sent["description_path"] == "plugins/creality-connect/description.md"
    assert (REPOSITORY / sent["description_path"]).is_file()
    json.dumps(sent)


@pytest.mark.parametrize("change, reason", [
    ({"release": {"tagName": "print-farm-v0.0.1", "isDraft": False, "isPrerelease": False, "body": "x"}}, "tag"),
    ({"release": {"tagName": TAG, "isDraft": True, "isPrerelease": False, "body": "x"}}, "published"),
    ({"release": {"tagName": TAG, "isDraft": False, "isPrerelease": True, "body": "x"}}, "published"),
    ({"release": {"tagName": TAG, "isDraft": False, "isPrerelease": False, "body": "## Print Farm 0.0.1\n- x"}}, "section"),
    ({"release": {"tagName": TAG, "isDraft": False, "isPrerelease": False,
                  "body": "## Creality Connect %s\n\n%s\n" % (VERSION, build_package.CHECKSUM_NOTE)}}, "empty"),
    ({"checksums": "0" * 64 + "  ./creality_connect-%s-py3-none-any.whl\n" % VERSION}, "SHA256SUMS"),
    ({"checksums": ""}, "SHA256SUMS"),
    ({"description": "Too short."}, "description"),
    ({"description": "x" * 10_001}, "description"),
])
def test_a_release_that_does_not_agree_with_itself_sends_nothing(released, change, reason):
    with pytest.raises(ValueError, match=reason):
        metadata(released, **change)


def test_another_versions_wheel_under_this_tag_is_refused(released, tmp_path):
    renamed = tmp_path / released["wheel"].name.replace(VERSION, "9.9.9")
    renamed.write_bytes(released["wheel"].read_bytes())
    with pytest.raises(ValueError, match="Expected the wheel"):
        metadata(released, wheel=renamed)


def test_the_description_in_the_repository_fits_orca_clouds_rule():
    text = build_package.DESCRIPTION.read_text(encoding="utf-8")
    assert build_package.checked_description(text) == text


def test_a_picture_or_link_that_would_not_show_on_the_page_stops_the_release():
    body = "The screen of a Creality printer inside OrcaSlicer, for printers on stock firmware. " * 2
    shows = build_package.checked_description
    # A picture by path must be a file of the plugin; README.md stands in for one here.
    assert shows(body + "![Screen](README.md)")
    assert shows(body + "![Screen](https://example.org/screen.png) and [the guide](https://example.org/guide)")
    for broken, reason in (
        ("![Screen](media/missing.png)", "image"),
        ("![Screen](<HOSTED-URL-01>)", "image"),
        ("![Screen](../print-farm/printers.svg)", "image"),
        ("[the guide](PUBLISHING.md)", "full link"),
    ):
        with pytest.raises(ValueError, match=reason):
            shows(body + broken)
