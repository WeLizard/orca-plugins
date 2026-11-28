from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_orcacloud_publish_uses_only_the_connected_release_event() -> None:
    publish = (ROOT / ".github/workflows/publish-orcacloud.yml").read_text(
        encoding="utf-8"
    )
    release = (ROOT / ".github/workflows/release-printers.yml").read_text(
        encoding="utf-8"
    )

    assert "types: [published]" in publish
    assert "workflow_dispatch:" not in publish
    assert "id-token: write" in publish
    assert "github.event.release.tag_name" in publish
    assert "startsWith(github.event.release.tag_name, 'print-farm-v')" in publish
    assert 'expected_tag = f"print-farm-v{version}"' in publish
    assert (
        "https://api.orcaslicer.com/api/v1/plugin-publish/plugins/"
        "3d30ee0c-24ba-435e-ae23-6bbc76d8e949/releases"
    ) in publish
    assert "audience=orcacloud" in publish
    assert "ref: ${{ github.sha }}" in publish
    assert '"plugins/print-farm/description.md"' in publish
    assert '"description": description' in publish
    assert '"description_path": description_path' in publish
    assert "https://api.orcaslicer.com/api/v1/plugin-publish/releases" not in publish
    assert "'print-farm-v*'" in release
    assert 'expected_tag = f"print-farm-v{version}"' in release
    assert "--verify-tag" in release
    assert '--form-string "metadata=$metadata"' in publish
    assert '-F "metadata=$metadata"' not in publish
    assert '--pattern "SHA256SUMS"' in publish
    assert "GitHub wheel does not match SHA256SUMS" in publish
    assert "Runtime plugin version does not match the GitHub release" in publish
    assert "Wheel metadata version does not match the GitHub release" in publish
    assert "gh workflow run publish-orcacloud.yml" not in release
    assert "--draft" in release
    assert "--draft=false" not in release
    assert "sha256sum --check SHA256SUMS" in release
