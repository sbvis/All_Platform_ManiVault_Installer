"""Run the Mac package entry point against the reorganized shared folders."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == 'nt', 'Mac shell entry point')
class MacPackageEntrypointTests(unittest.TestCase):
    def test_shared_validator_is_reached_before_packaging(self):
        with tempfile.TemporaryDirectory(prefix='Installer With Spaces ') as directory:
            root = Path(directory)
            (root / '.manivault-root').touch()
            scripts = root / 'scripts'
            entrypoint = scripts / 'platforms/macos/entrypoints/create_installer.sh'
            entrypoint.parent.mkdir(parents=True)
            shutil.copy2(ROOT / entrypoint.relative_to(root), entrypoint)
            validator = scripts / 'common/profiles/validate_profile.py'
            validator.parent.mkdir(parents=True)
            validator.write_text('print("shared validator reached")\n')
            package = scripts / 'platforms/macos/package/final_create_dmgvulkan.sh'
            package.parent.mkdir()
            package.write_text('#!/bin/bash\nprintf "package reached\\n"\nprintf "folder icon: %s\\n" "$MAIN_FOLDER_ICON_FILE"\n')
            package.chmod(0o755)
            folder_icon = root / 'installer_materials/projects/fixture/macos/main-folder-icon.png'
            folder_icon.parent.mkdir(parents=True)
            folder_icon.touch()
            profile = root / 'project.env'
            profile.write_text('PROFILE_NAME=fixture\n')
            result = subprocess.run(['bash', str(entrypoint), str(profile)], cwd=root, text=True, capture_output=True, check=True)
            self.assertIn('shared validator reached', result.stdout)
            self.assertIn('package reached', result.stdout)
            self.assertIn(f'folder icon: {folder_icon}', result.stdout)
            # A machine's unrelated python3 must not override the project runtime.
            tools = root / 'tools'
            tools.mkdir()
            poison = tools / 'python3'
            poison.write_text('#!/bin/bash\nexit 99\n')
            poison.chmod(0o755)
            managed = tools / 'managed-python'
            managed.write_text('#!/bin/bash\necho "managed runtime selected"\nexec "$MANIVAULT_TEST_PYTHON" "$@"\n')
            managed.chmod(0o755)
            env = dict(os.environ, MANIVAULT_PYTHON=str(managed), MANIVAULT_TEST_PYTHON=sys.executable,
                       PATH=str(tools) + os.pathsep + os.environ['PATH'])
            result = subprocess.run(['bash', str(entrypoint), str(profile)], cwd=root, env=env, text=True, capture_output=True, check=True)
            self.assertIn('managed runtime selected', result.stdout)
            self.assertIn('package reached', result.stdout)
            self.assertIn(f'folder icon: {folder_icon}', result.stdout)

    def test_missing_qt_framework_in_external_plugin_dependency_blocks_packaging(self):
        import re
        source = (ROOT / 'scripts/platforms/macos/package/final_create_dmgvulkan.sh').read_text()
        function = re.search(r'^verify_qt_frameworks_present\(\) \{.*?^}', source, re.S | re.M).group(0)
        with tempfile.TemporaryDirectory(prefix='Qt Payload ') as directory:
            root = Path(directory)
            app = root / 'Product.app'
            frameworks = app / 'Contents/Frameworks'
            frameworks.mkdir(parents=True)
            bridge = root / 'PluginDependencies/Notebook/bridge.dylib'
            bridge.parent.mkdir(parents=True)
            bridge.touch()
            tools = root / 'tools'
            tools.mkdir()
            otool = tools / 'otool'
            otool.write_text('''#!/bin/bash
for input in "$@"; do
    [ "$input" = -L ] && continue
    echo "$input:"
    case "$input" in *bridge.dylib) printf '\\t@rpath/QtSerialPort.framework/Versions/A/QtSerialPort (compatibility version 6.0.0)\\n';; esac
done
''')
            otool.chmod(0o755)
            script = root / 'verify.sh'
            script.write_text('#!/bin/bash\nset -euo pipefail\n' + function + '\nverify_qt_frameworks_present "$1"\n')
            env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ['PATH'])
            result = subprocess.run(['bash', str(script), str(app)], env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('QtSerialPort', result.stdout)
            binary = frameworks / 'QtSerialPort.framework/Versions/A/QtSerialPort'
            binary.parent.mkdir(parents=True)
            binary.touch()
            result = subprocess.run(['bash', str(script), str(app)], env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
