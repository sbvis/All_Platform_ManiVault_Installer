"""Keep Core's mandatory source inputs visible to dependency preparation."""
import json
from pathlib import Path
import tempfile
import unittest
from scripts.common.dependencies.install_source import verify_artifacts

ROOT = Path(__file__).resolve().parents[1]


class RequiredCoreSourcesTests(unittest.TestCase):
    def test_core_header_is_registered_and_required_by_every_configured_project(self):
        base = ROOT / 'installer_database'
        pins = json.loads((base / 'source_pins.json').read_text())['dependencies']
        source = next(pin for pin in pins if pin['name'] == 'biovault_bfloat16')
        self.assertEqual(source['version'], 'v1.0.2')
        self.assertIn('biovault_bfloat16.h', source['artifacts'])
        requirements = json.loads((base / 'project_dependencies.json').read_text())['records']
        projects = json.loads((base / 'projects.json').read_text())['records']
        for project in projects:
            matches = [row for row in requirements if row['Profile ID'] == project['Profile ID'] and row['Dependency'] == source['name']]
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]['Kind'], 'pin')
            self.assertEqual(matches[0]['Version'], source['version'])
            self.assertTrue(matches[0]['Required'])

    def test_version_marker_cannot_hide_a_missing_required_header(self):
        entry = {'name': 'sample', 'artifacts': ['header.h']}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / '.installer-version').write_text('v1')
            with self.assertRaisesRegex(ValueError, 'header.h'):
                verify_artifacts(source, entry)
            (source / 'header.h').write_text('header')
            verify_artifacts(source, entry)

    def test_native_core_layouts_receive_the_pinned_header_and_license(self):
        from scripts.common.dependencies.core_sources import seed_core_sources
        for nested in [False, True]:
            with self.subTest(nested=nested), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); core = root / 'core'
                base = core / 'ManiVault' if nested else core
                declaration = base / 'CMakeLists.txt' if nested else base / 'cmake/DownloadDependencies.cmake'
                declaration.parent.mkdir(parents=True)
                text = 'SOURCE_DIR ${CMAKE_CURRENT_SOURCE_DIR}/external/biovault/biovault_bfloat16/'
                declaration.write_text(text)
                source = root / 'libraries/bfloat-v1'; source.mkdir(parents=True)
                manifest = root / 'source_pins.json'
                entry = {'name':'biovault_bfloat16','source':'bfloat-v1','version':'v1',
                         'version_file':'.installer-version','artifacts':['biovault_bfloat16.h','LICENSE']}
                manifest.write_text(json.dumps({'dependencies':[entry]}))
                with self.assertRaisesRegex(ValueError, 'Prepare biovault'):
                    seed_core_sources(core, root / 'libraries', manifest)
                (source / '.installer-version').write_text('v1')
                for name in entry['artifacts']: (source / name).write_text('pinned '+name)
                seed_core_sources(core, root / 'libraries', manifest)
                for name in entry['artifacts']:
                    self.assertEqual((base / 'external/biovault/biovault_bfloat16' / name).read_text(), 'pinned '+name)
                self.assertEqual(declaration.read_text(), text)
