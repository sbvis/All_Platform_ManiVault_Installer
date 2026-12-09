"""Check ignore policy without modifying the project's Git metadata."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('git'), 'Git is required')
class GitignoreTests(unittest.TestCase):
    def test_generated_data_is_ignored_and_shared_sources_are_kept(self):
        ignored = [
            'libraries/.tools/vcpkg/vcpkg', 'libraries/native/windows-x64/prepared.json',
            'libraries/.vcpkg/binary-cache/package.zip', 'builds/example/build/CMakeCache.txt',
            'libraries/.mv/c123456789abc/CMakeCache.txt', '.mv/b01/buildtrees/qtwebengine/configure.log',
            'libraries/.vcpkg-work-short-windows-x64/b/qtbase/build.ninja',
            '.vcpkg-work-short-windows-x64/b/qtbase/build.ninja',
            'sources/example/core/CMakeLists.txt', 'application/setup.exe',
            '.venv/bin/python', '.installer_runtime/server/instance.json',
            'installer_database/local/run_output/run.log', 'installer_database/.database.lock',
            'scripts/.locks/shared-dependencies.lock', 'ui/.DS_Store', 'Desktop.ini',
            'scripts/platforms/macos/project_profiles/generated.env', '.env.local',
            'download.tar.gz.part.123', 'reports/app.dSYM/Contents/Info.plist',
            'installer_materials/projects/example/._icon.png', 'assets/IconX',
        ]
        kept = [
            'Start.cmd', '.manivault-root', 'README.md', 'requirements.txt',
            'libraries/README.md', 'sources/.gitkeep', 'builds/.gitkeep',
            'installer_database/dependencies.json', 'installer_database/defaults/settings.json',
            'scripts/platforms/windows/packaging.py', 'scripts/common/native_backend.py',
            'ui/app.js', '.tests/test_native_platforms.py', '.github/workflows/tests.yml',
            '.vscode/tasks.json', '.vscode/launch.json', 'CMakePresets.json', '.env.example',
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy2(ROOT / '.gitignore', root / '.gitignore')
            subprocess.run(['git', 'init', '-q', directory], check=True)
            result = subprocess.run(['git', '-C', directory, 'check-ignore', '--no-index', '--stdin', '-z'],
                                    input=('\0'.join(ignored + kept) + '\0').encode(), capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(set(result.stdout.decode().rstrip("\0").split("\0")), set(ignored))

    def test_tracked_source_paths_can_be_checked_out_on_windows(self):
        if not (ROOT / '.git').exists():
            self.skipTest('No project Git metadata')
        result = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z'], capture_output=True, check=True)
        for relative in result.stdout.decode('utf-8').split('\0'):
            if not relative or not (ROOT / relative).exists():
                continue
            with self.subTest(path=relative):
                for part in relative.split('/'):
                    self.assertFalse(any(ord(char) < 32 or char in '<>:"\\|?*' for char in part), relative)
                    self.assertEqual(part, part.rstrip(' .'), relative)
                    self.assertNotIn(part.split('.')[0].upper(), {'CON', 'PRN', 'AUX', 'NUL', *('COM'+str(i) for i in range(1,10)), *('LPT'+str(i) for i in range(1,10))}, relative)
