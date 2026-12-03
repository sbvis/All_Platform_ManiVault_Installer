"""Exercise the release gate against actual thin and universal Mach-O files."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from scripts.platforms.macos.package import verify_architectures
from scripts.platforms.macos.package.verify_architectures import verify


class ArchitectureCommandTests(unittest.TestCase):
    def test_lipo_receives_the_binary_before_the_architecture_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'fixture.dylib'
            binary.write_bytes(bytes.fromhex('cffaedfe') + b'\0' * 4)
            with patch.object(verify_architectures.subprocess, 'run',
                              return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
                self.assertEqual(verify(root, ['arm64']), 1)
            self.assertEqual(run.call_args.args[0],
                             ['lipo', str(binary), '-verify_arch', 'arm64'])


@unittest.skipUnless(sys.platform == 'darwin', 'Requires Apple compiler and lipo')
class InstallerArchitectureTests(unittest.TestCase):
    def test_rejects_thin_plugin_then_accepts_universal_plugin(self):
        with tempfile.TemporaryDirectory(prefix='Universal Installer ') as directory:
            root = Path(directory)
            source = root / 'fixture.c'
            source.write_text('int fixture(void) { return 0; }\n')
            stage = root / 'installer'
            stage.mkdir()
            for arch in ['x86_64', 'arm64']:
                subprocess.run(['clang', '-arch', arch, '-c', str(source), '-o', str(root / (arch + '.o'))], check=True)
            binary = stage / 'plugin.o'
            binary.write_bytes((root / 'arm64.o').read_bytes())
            with self.assertRaisesRegex(ValueError, 'plugin.o'):
                verify(stage, ['x86_64', 'arm64'])
            subprocess.run(['lipo', '-create', str(root / 'x86_64.o'), str(root / 'arm64.o'), '-output', str(binary)], check=True)
            (stage / 'readme.txt').write_text('not a binary')
            (stage / 'alias').symlink_to(binary.name)
            verify(stage, ['x86_64', 'arm64'])
