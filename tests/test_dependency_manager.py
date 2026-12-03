import os
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())
spec = importlib.util.spec_from_file_location('dependency_manager', ROOT / 'scripts/common/dependencies/dependency_manager.py')
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)


class DependencyManagerTests(unittest.TestCase):
    def test_macos_architecture_checks_pass_the_binary_before_the_architecture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'libsample.a').write_bytes(b'fixture')
            item = {'name': 'sample', 'version': '1.0', 'artifacts': ['libsample.a']}
            with patch.object(manager, 'LIBRARIES_ROOT', root), \
                 patch.object(manager.shutil, 'which', return_value='lipo'), \
                 patch.object(manager.subprocess, 'run',
                              return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(manager.missing_artifacts(item, ['x86_64', 'arm64']), [])
            commands = [call.args[0] for call in run.call_args_list]
            self.assertEqual([command[1:] for command in commands], [
                [str(root / 'libsample.a'), '-verify_arch', 'x86_64'],
                [str(root / 'libsample.a'), '-verify_arch', 'arm64'],
            ])

    @unittest.skipIf(os.name == "nt", "Unix recipe fixture")
    def test_nonexecutable_generated_script_receives_recipe_environment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts = root / 'dependencies'
            scripts.mkdir()
            output = root / 'installed'
            script = scripts / 'build_test.sh'
            script.write_text('''#!/bin/bash
set -eu
[ "$DEPENDENCY_NAME" = test ]
[ "$DEPENDENCY_VERSION" = v1 ]
[ "$DEPENDENCY_LINKAGE" = static ]
[ "$DEPENDENCY_RECIPE_JSON" = '{"buildSystem": "cmake"}' ]
touch "$TEST_OUTPUT"
''')
            script.chmod(0o644)
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'schemaVersion': 1, 'dependencies': [
                {'name': 'test', 'version': 'v1', 'script': script.name, 'linkage': 'static',
                 'artifacts': ['installed'], 'requires': [], 'recipe': {'buildSystem': 'cmake'}}]}))
            with patch.object(manager, 'SCRIPT_DIR', scripts), patch.object(manager, 'SCRIPTS_ROOT', root), patch.object(manager, 'LIBRARIES_ROOT', root), \
                 patch('sys.argv', ['manager', '--manifest', str(manifest)]), \
                 patch.dict('os.environ', {'TEST_OUTPUT': str(output), 'ARCHS': '', 'MANIVAULT_VCPKG_RECIPE': '1'}):
                self.assertEqual(manager.main(), 0)
            self.assertTrue(output.exists())
