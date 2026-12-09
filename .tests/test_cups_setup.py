import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())


@unittest.skipIf(os.name == "nt", "Unix launcher/recipe; native Windows tests cover the Windows workflow")
class CupsSetupTests(unittest.TestCase):
    def test_cleanup_requires_previous_configuration(self):
        for configured in [False, True]:
            with self.subTest(configured=configured), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / 'cups-2.4.14'
                source.mkdir()
                tools = root / 'tools'
                tools.mkdir()
                configure = source / 'configure'
                configure.write_text('#!/bin/bash\nexit 42\n')
                configure.chmod(0o755)
                make = tools / 'make'
                make.write_text('#!/bin/bash\necho "$*" >> "$LIBRARIES_ROOT/make-calls"\n[ -f Makedefs ]\n')
                make.chmod(0o755)
                if configured:
                    (source / 'Makedefs').touch()
                result = subprocess.run(['bash', str(ROOT / 'scripts/platforms/macos/dependencies/build_cups_universal.sh')],
                    env=dict(os.environ, LIBRARIES_ROOT=str(root), CUPS_VERSION='2.4.14', PATH=str(tools)+':'+os.environ['PATH']),
                    capture_output=True, text=True)
                self.assertEqual(result.returncode, 42, result.stderr)
                calls = root / 'make-calls'
                self.assertEqual(calls.exists(), configured)
                if configured:
                    self.assertEqual(calls.read_text().strip(), 'clean')
