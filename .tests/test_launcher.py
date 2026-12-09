import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from installer_runtime import bootstrap

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.manivault-root').is_file())


class LauncherTests(unittest.TestCase):
    def test_old_python_explains_required_version_before_install(self):
        with patch.object(bootstrap.sys, 'version_info', (3, 9)), patch.object(bootstrap.subprocess, 'run') as run:
            with self.assertRaisesRegex(SystemExit, 'Python 3.10 or newer'): bootstrap.main()
            run.assert_not_called()

    def test_all_root_launchers_preserve_arguments_and_use_checkout_location(self):
        self.assertIn('%*', (ROOT / 'Start.cmd').read_text())
        self.assertIn('%~dp0', (ROOT / 'Start.cmd').read_text())
        self.assertIn('"$@"', (ROOT / 'Start.sh').read_text())
        self.assertIn('"$@"', (ROOT / 'Start.command').read_text())
        self.assertIn('installer_runtime.bootstrap', (ROOT / 'Start.py').read_text())

    def test_fresh_runtime_installs_requirements_before_launch_and_preserves_flags(self):
        with tempfile.TemporaryDirectory(prefix='Launcher With Spaces ') as directory:
            root = Path(directory); (root / '.manivault-root').touch(); (root / 'installer_runtime').mkdir()
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                if '-m' in command and 'venv' in command:
                    runtime = Path(command[-1]); python = runtime / ('Scripts/python.exe' if bootstrap.os.name == 'nt' else 'bin/python')
                    python.parent.mkdir(parents=True); python.touch()
                    return subprocess.CompletedProcess(command, 0)
                if '-c' in command: return subprocess.CompletedProcess(command, 1)
                return subprocess.CompletedProcess(command, 0)
            with patch.object(bootstrap, '__file__', str(root / 'installer_runtime/bootstrap.py')), patch.object(bootstrap.sys, 'version_info', (3, 12)), patch.object(bootstrap.sys, 'argv', ['Start.py', '--no-browser', '--listen-port', '58000']), patch.object(bootstrap.subprocess, 'run', side_effect=run), patch.object(bootstrap.subprocess, 'call', return_value=0) as launch:
                self.assertEqual(bootstrap.main(), 0)
            self.assertTrue(any('venv' in command for command in calls))
            self.assertTrue(any('pip' in command and '--retries' in command for command in calls))
            self.assertEqual(launch.call_args.args[0][-3:], ['--no-browser', '--listen-port', '58000'])
            self.assertEqual(launch.call_args.kwargs['cwd'], root.resolve())

    def test_failed_setup_never_starts_server(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / '.manivault-root').touch(); (root / 'installer_runtime').mkdir()
            with patch.object(bootstrap, '__file__', str(root / 'installer_runtime/bootstrap.py')), patch.object(bootstrap.sys, 'version_info', (3, 12)), patch.object(bootstrap.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'venv')), patch.object(bootstrap.subprocess, 'call') as launch:
                with self.assertRaises(subprocess.CalledProcessError): bootstrap.main()
                launch.assert_not_called()
