"""Keep recipe-generated folders retryable while protecting source edits."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == 'nt', 'Mac shell recipe checks')
class SourceRetryTests(unittest.TestCase):
    def test_generated_files_are_allowed_but_source_edits_are_protected(self):
        for recipe, variable in [('build_flann_universal.sh', 'FLANN_DIR'), ('build_glfw3_universal.sh', 'GLFW_DIR')]:
            with self.subTest(recipe=recipe), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                subprocess.run(['git', 'init', '-q', directory], check=True)
                (root / 'source.cpp').write_text('original')
                subprocess.run(['git', '-C', directory, 'add', 'source.cpp'], check=True)
                source = (ROOT / 'scripts/platforms/macos/dependencies' / recipe).read_text()
                expression = re.search(r'\$\((git -C "\$' + variable + r'" status .*?)\)" \]', source).group(1)
                def status():
                    return subprocess.check_output(['bash', '-c', expression], env=dict(os.environ, **{variable: directory}), text=True).strip()
                # Record the original source using fixture-local Git identity.
                subprocess.run(['git', '-C', directory, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
                for folder in ['build_arm64', 'install_x86_64', 'build_universal']:
                    output = root / folder; output.mkdir(); (output / 'output').write_text('generated')
                self.assertEqual(status(), '')
                (root / 'notes.txt').write_text('user file')
                self.assertIn('notes.txt', status())
                (root / 'notes.txt').unlink()
                (root / 'source.cpp').write_text('edited')
                self.assertIn('source.cpp', status())

    def test_hdilib_retry_allows_generated_files_and_protects_user_files(self):
        source = (ROOT / 'scripts/platforms/macos/dependencies/build_hdilibvulkan.sh').read_text()
        expression = re.search(r'generated_changes=\$\((.*?)\)\n', source).group(1)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['git', 'init', '-q', directory], check=True)
            for folder in ['build_universal', 'install_universal', 'vcpkg_installed']:
                output = root / folder
                output.mkdir()
                (output / 'output').write_text('generated')
            def status():
                return subprocess.check_output(['bash', '-c', expression], env=dict(os.environ, HDILIB_SRC=directory), text=True).strip()
            self.assertEqual(status(), '')
            (root / 'user.cpp').write_text('keep')
            self.assertIn('user.cpp', status())
