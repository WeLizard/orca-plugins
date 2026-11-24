from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class FHSLWorkflowTests(unittest.TestCase):
    def test_tag_validation_precedes_tag_checkout(self):
        source = (ROOT / '.github/workflows/release-fhsl.yml').read_text(encoding='utf-8')
        self.assertLess(source.index('Validate the tag before checkout'), source.index('uses: actions/checkout'))
        self.assertIn('ref: refs/tags/', source)
        self.assertIn('persist-credentials: false', source)

    def test_pack_tags_do_not_target_print_farm(self):
        source = (ROOT / '.github/workflows/release-fhsl.yml').read_text(encoding='utf-8')
        for pack in ('hard-surface', 'nature-organics', 'textiles-materials'):
            self.assertIn(f"'fhsl-{pack}-v*'", source)
            self.assertFalse(f'fhsl-{pack}-v1.0.2'.startswith('print-farm-v'))
        self.assertIn("project['project']['version'] != version", source)
        self.assertIn("int(segment) > 10", source)

    def test_each_pack_publishes_to_its_own_listing(self):
        workflows = ROOT / '.github/workflows'
        source = (workflows / 'publish-fhsl-orcacloud.yml').read_text(encoding='utf-8')
        farm = (workflows / 'publish-orcacloud.yml').read_text(encoding='utf-8')
        endpoint = r'https://api\.orcaslicer\.com/api/v1/plugin-publish/plugins/([0-9a-f-]+)/releases'
        routes = dict(re.findall(r'(fhsl-[a-z-]+)\) url="' + endpoint, source))
        self.assertEqual(set(routes), {'fhsl-hard-surface', 'fhsl-nature-organics', 'fhsl-textiles-materials'})
        self.assertEqual(len(set(routes.values()) | set(re.findall(endpoint, farm))), 4)
        for pack in routes:
            self.assertIn(f"startsWith(github.event.release.tag_name, '{pack}-v')", source)
        self.assertIn('types: [published]', source)
        self.assertIn('--pattern "$wheel" --pattern SHA256SUMS', source)
        self.assertIn('--form-string "metadata=$metadata"', source)

    def test_release_preserves_published_artifacts(self):
        source = (ROOT / '.github/workflows/release-fhsl.yml').read_text(encoding='utf-8')
        self.assertIn('sha256sum --check SHA256SUMS', source)
        self.assertIn('--verify-tag', source)
        self.assertIn('--draft', source)
        self.assertIn('gh release view', source)
        self.assertNotIn('--clobber', source)
        self.assertNotIn('id-token: write', source)
        self.assertNotIn('api.orcaslicer.com', source)


if __name__ == '__main__':
    unittest.main()
