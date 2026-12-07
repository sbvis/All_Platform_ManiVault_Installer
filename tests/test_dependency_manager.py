import io
import importlib.util
import json
import os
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
    def test_macos_dependency_recipes_receive_the_selected_apple_toolchain(self):
        environment = {'CC': 'selected-clang', 'SDKROOT': 'selected-sdk'}
        with patch.object(manager, 'host', return_value='macos'), \
             patch('scripts.common.dependencies.vcpkg_backend.macos_compiler_environment',
                   return_value=environment) as resolve, \
             patch.dict(os.environ, {'CC': 'inherited-clang'}, clear=True):
            manager.prepare_macos_build_environment()
            resolve.assert_called_once()
            self.assertEqual(os.environ['CC'], 'selected-clang')
            self.assertEqual(os.environ['SDKROOT'], 'selected-sdk')

    def test_non_macos_dependency_recipes_keep_their_environment(self):
        with patch.object(manager, 'host', return_value='linux'), \
             patch('scripts.common.dependencies.vcpkg_backend.macos_compiler_environment') as resolve:
            manager.prepare_macos_build_environment()
            resolve.assert_not_called()

    def test_macos_architecture_checks_pass_the_binary_before_the_architecture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'libsample.a').write_bytes(b'fixture')
            item = {'name': 'sample', 'version': '1.0', 'artifacts': ['libsample.a']}
            with patch.object(manager, 'LIBRARIES_ROOT', root), \
                 patch.object(manager, 'host', return_value='macos'), \
                 patch.object(manager.shutil, 'which', return_value='lipo'), \
                 patch.object(manager.subprocess, 'run',
                              return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(manager.missing_artifacts(item, ['x86_64', 'arm64']), [])
            commands = [call.args[0] for call in run.call_args_list]
            self.assertEqual([[Path(command[1]).resolve(), *command[2:]] for command in commands], [
                [(root / 'libsample.a').resolve(), '-verify_arch', 'x86_64'],
                [(root / 'libsample.a').resolve(), '-verify_arch', 'arm64'],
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
                 patch.object(manager, 'prepare_macos_build_environment'), \
                 patch.dict('os.environ', {'TEST_OUTPUT': str(output), 'ARCHS': '', 'MANIVAULT_VCPKG_RECIPE': '1'}):
                self.assertEqual(manager.main(), 0)
            self.assertTrue(output.exists())

    def test_tool_dependency_runs_its_pinned_setup_script(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts = root / 'dependencies'; scripts.mkdir()
            output = root / 'installed'
            script = scripts / 'build_vulkan_sdk.sh'
            script.write_text('''#!/bin/bash
set -eu
[ "$DEPENDENCY_NAME" = vulkan-sdk ]
[ "$DEPENDENCY_VERSION" = 1.4.350.0 ]
touch "$TEST_OUTPUT"
''')
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'schemaVersion': 1, 'dependencies': [
                {'name': 'vulkan-sdk', 'version': '1.4.350.0', 'script': script.name,
                 'linkage': 'tool', 'artifacts': ['installed'], 'requires': [],
                 'platforms': ['macos'], 'recipe': {'archive_sha256': 'a' * 64}}]}))
            def execute_tool(command, *, cwd, env, check):
                self.assertEqual(Path(command[1]), script)
                Path(env['TEST_OUTPUT']).touch()
                return subprocess.CompletedProcess(command, 0)

            with patch.object(manager, 'SCRIPT_DIR', scripts), patch.object(manager, 'SCRIPTS_ROOT', root), \
                 patch.object(manager, 'LIBRARIES_ROOT', root), patch.object(manager, 'host', return_value='macos'), \
                 patch('sys.argv', ['manager', '--manifest', str(manifest)]), \
                 patch('sys.stdout', io.StringIO()) as stdout, \
                 patch.object(manager, 'prepare_macos_build_environment'), \
                 patch.object(manager.subprocess, 'run', side_effect=execute_tool), \
                 patch.dict('os.environ', {'TEST_OUTPUT': str(output), 'ARCHS': '', 'MANIVAULT_VCPKG_RECIPE': '0'}):
                self.assertEqual(manager.main(), 0)
            self.assertIn('install pinned prebuilt archive', stdout.getvalue())
            self.assertTrue(output.exists())
