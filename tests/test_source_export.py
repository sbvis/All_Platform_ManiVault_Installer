import subprocess
import tempfile
from pathlib import Path
import unittest
import zipfile
from scripts.common.repository.export_source import export_source


class SourceExportTests(unittest.TestCase):
    def fixture(self, root, files):
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)

    def test_excludes_private_state_even_if_tracked_and_keeps_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'repository'
            keep = {'.manivault-root':'', '.gitignore':'*.log', 'Start.py':'print("start")',
                    'installer_database/projects.json':'{"records": []}',
                    'installer_materials/projects/demo/license.txt':'License text',
                    'scripts/common/build.py':'print("build")'}
            exclude = {'.github/workflows/tests.yml':'workflow', 'installer_database/local/settings.json':'local',
                       'installer_database/history/runs.json':'history', 'scripts/account.p8':'private',
                       'scripts/.env':'local', '.gitmodules':'old submodules', 'sources/Core/source.cpp':'generated'}
            self.fixture(root, {**keep, **exclude})
            (root/'Start.py').write_text('print("updated")')
            output = Path(temp)/'source.zip'
            self.assertEqual(export_source(root, output), len(keep))
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()), set(keep))
                self.assertIn(b'updated', archive.read('Start.py'))

    def test_credential_findings_prevent_replacing_existing_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'repository'
            self.fixture(root, {'scripts/example.py':'value = "gh' + 'p_' + 'A'*30 + '"'})
            output = Path(temp)/'source.zip'; output.write_bytes(b'previous')
            with self.assertRaisesRegex(ValueError, 'privacy audit'):
                export_source(root, output)
            self.assertEqual(output.read_bytes(), b'previous')
