import tempfile
import unittest
from pathlib import Path

from scripts.common.source_patches.patch_xsc_openmp_captures import patch_source


class MacOSSourcePatchTests(unittest.TestCase):
    def test_xsc_openmp_patch_rewrites_structured_binding_captures_idempotently(self):
        with tempfile.TemporaryDirectory() as temporary:
            plugin = Path(temporary)
            source = plugin / 'src/StreamedPointData.h'
            trait = plugin / 'src/TraitExploration.inl'
            source.parent.mkdir(parents=True)
            source.write_text('''void f() {
                const auto [begin, end] = jobs[job];
                use(begin, end);
}
void g() {
                const auto [begin, end] = jobs[job];
                use(begin, end);
}
''', encoding='utf-8')
            trait.write_text('''void f() {
        for (const auto& [name, column] : matrix.geneIndex) {
            use(name, column);
        }
}
''', encoding='utf-8')

            self.assertTrue(patch_source(plugin))
            patched_source = source.read_text(encoding='utf-8')
            self.assertEqual(patched_source.count('const auto jobRange = jobs[job];'), 2)
            self.assertEqual(patched_source.count('const auto begin = jobRange.first;'), 2)
            self.assertIn('const auto& name = geneEntry.first;', trait.read_text(encoding='utf-8'))
            self.assertIn('const auto column = geneEntry.second;', trait.read_text(encoding='utf-8'))

            patched = (source.read_bytes(), trait.read_bytes())
            self.assertFalse(patch_source(plugin))
            self.assertEqual(patched, (source.read_bytes(), trait.read_bytes()))

    def test_xsc_openmp_patch_rejects_unrecognized_source_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            plugin = Path(temporary)
            (plugin / 'src').mkdir()
            (plugin / 'src/StreamedPointData.h').write_text('changed upstream source', encoding='utf-8')
            (plugin / 'src/TraitExploration.inl').write_text('', encoding='utf-8')

            with self.assertRaisesRegex(RuntimeError, 'did not recognize'):
                patch_source(plugin)

    def test_xsc_openmp_patch_finds_moved_source_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            plugin = Path(temporary)
            source = plugin / 'src/pointdata/PointDataRanges.hpp'
            trait = plugin / 'src/exploration/GeneTraits.inl'
            source.parent.mkdir(parents=True)
            trait.parent.mkdir(parents=True)
            source.write_text(
                'const auto [begin, end] = jobs[job];\n', encoding='utf-8')
            trait.write_text(
                'for (const auto& [name, column] : matrix.geneIndex) {\n',
                encoding='utf-8')

            self.assertTrue(patch_source(plugin))
            self.assertIn('const auto jobRange = jobs[job];',
                          source.read_text(encoding='utf-8'))
            self.assertIn('const auto& name = geneEntry.first;',
                          trait.read_text(encoding='utf-8'))

    def test_xsc_openmp_patch_is_not_required_when_target_code_is_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            plugin = Path(temporary)
            (plugin / 'src').mkdir()
            (plugin / 'src/OtherPluginCode.h').write_text(
                'void unrelated();\n', encoding='utf-8')

            self.assertFalse(patch_source(plugin))


if __name__ == '__main__':
    unittest.main()
