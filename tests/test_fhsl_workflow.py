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
        shared = (workflows / 'publish-fhsl-orcacloud.yml').read_text(encoding='utf-8')
        farm = (workflows / 'publish-orcacloud.yml').read_text(encoding='utf-8')
        endpoint = r'https://api\.orcaslicer\.com/api/v1/plugin-publish/plugins/([0-9a-f-]+)/releases'
        routes = {
            'fhsl-hard-surface': '39e01610-37b6-43e5-a950-bf5b40f1348b',
            'fhsl-nature-organics': '36c49e1e-b7f5-46ce-9f43-16b4e72fb55c',
            'fhsl-textiles-materials': '3d6d63b7-bee0-4b14-bbd1-4f977e4dbaa5',
        }
        self.assertNotIn('types: [published]', shared)
        self.assertIn('workflow_call:', shared)
        self.assertIn('"$pack" != "$EXPECTED_PACK"', shared)
        self.assertIn('--pattern "$wheel" --pattern SHA256SUMS', shared)
        self.assertIn('--form-string "metadata=$metadata"', shared)
        self.assertIn('ref: ${{ github.sha }}', shared)
        self.assertIn('f"plugins/{pack}/description.md"', shared)
        self.assertIn('"description": description', shared)
        self.assertIn('"description_path": description_path', shared)
        self.assertIn('audience=orcacloud', shared)
        self.assertTrue(set(routes.values()).isdisjoint(re.findall(endpoint, farm)))
        for pack, plugin_id in routes.items():
            with self.subTest(pack=pack):
                source = (workflows / f'publish-{pack}-orcacloud.yml').read_text(encoding='utf-8')
                self.assertEqual(re.findall(endpoint, source), [plugin_id])
                self.assertIn('types: [published]', source)
                self.assertNotIn('workflow_dispatch:', source)
                self.assertIn('id-token: write', source)
                self.assertIn('uses: ./.github/workflows/publish-fhsl-orcacloud.yml', source)
                self.assertIn(f'pack: {pack}', source)
                self.assertEqual(
                    re.findall(r"startsWith\(github\.event\.release\.tag_name, '([^']+)'\)", source),
                    [f'{pack}-v'],
                )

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
