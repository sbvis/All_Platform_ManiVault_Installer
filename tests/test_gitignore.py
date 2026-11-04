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
            'sources/example/core/CMakeLists.txt', 'application/setup.exe',
            '.venv/bin/python', '.installer_runtime/server/instance.json',
            'installer_database/local/run_output/run.log', 'installer_database/.database.lock',
            'scripts/.locks/shared-dependencies.lock', 'ui/.DS_Store', 'Desktop.ini',
            'scripts/platforms/macos/project_profiles/generated.env', '.env.local',
            'download.tar.gz.part.123', 'reports/app.dSYM/Contents/Info.plist',
        ]
        kept = [
            'Start.cmd', '.manivault-root', 'README.md', 'requirements.txt',
            'libraries/README.md', 'sources/.gitkeep', 'builds/.gitkeep',
            'installer_database/dependencies.json', 'installer_database/defaults/settings.json',
            'scripts/platforms/windows/packaging.py', 'scripts/common/native_backend.py',
            'ui/app.js', 'tests/test_native_platforms.py', '.github/workflows/tests.yml',
            '.vscode/tasks.json', '.vscode/launch.json', 'CMakePresets.json', '.env.example',
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy2(ROOT / '.gitignore', root / '.gitignore')
            subprocess.run(['git', 'init', '-q', directory], check=True)
            result = subprocess.run(['git', '-C', directory, 'check-ignore', '--no-index', '--stdin'],
                                    input='\n'.join(ignored + kept) + '\n', text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(set(result.stdout.splitlines()), set(ignored))
