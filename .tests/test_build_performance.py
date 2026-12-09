import importlib.util
import tempfile
import unittest
import os
import base64
from pathlib import Path
from installer_runtime.common.performance import automatic_jobs
from installer_runtime.server import validate_build_settings
from scripts.platforms.windows.packaging import uninstall_process_commands

spec = importlib.util.spec_from_file_location('source_timestamps', next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file()) / 'scripts/common/lib/source_timestamps.py')
timestamps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(timestamps)

class BuildPerformanceTests(unittest.TestCase):
    def test_auto_parallelism_respects_memory_and_cpu(self):
        self.assertEqual(automatic_jobs(16, 8*1024**3), 2)
        self.assertEqual(automatic_jobs(4, 64*1024**3), 4)
        self.assertEqual(automatic_jobs(32, 128*1024**3), 32)
        self.assertEqual(automatic_jobs(8, 2*1024**3), 1)

    def test_windows_uninstaller_closes_running_app_before_removing_files(self):
        commands = uninstall_process_commands('Cytosplore EvoViewer.exe')
        script_commands = [line for line in commands if '-EncodedCommand ' in line]
        scripts = [
            base64.b64decode(line.split('-EncodedCommand ', 1)[1].split("'", 1)[0])
            .decode('utf-16le')
            for line in script_commands
        ]
        self.assertEqual(len(scripts), 2)
        self.assertIn('CloseMainWindow()', scripts[0])
        self.assertIn('AddSeconds(8)', scripts[0])
        self.assertIn('Get-Process -Name', scripts[1])
        joined = '\n'.join(commands)
        self.assertIn('taskkill.exe', joined)
        self.assertIn('/T /F', joined)
        self.assertIn('IDYES mv_uninstall_force_close IDNO mv_uninstall_cancel', joined)

    def test_windows_uninstaller_has_no_process_hook_without_executable(self):
        self.assertEqual(uninstall_process_commands(''), [])

    def test_auto_and_defaults_valid_for_both_build_endpoints(self):
        self.assertEqual(validate_build_settings({}), (0,'if-missing',0,False))
        self.assertEqual(validate_build_settings({'jobs':0,'mode':'skip'}),(0,'skip',0,False))
        for bad in [None, 'bad', -1, 129, True, 1.5]:
            with self.assertRaises(ValueError): validate_build_settings({'jobs':bad})
        with self.assertRaises(ValueError): validate_build_settings({'mode':'invalid'})

    def test_unchanged_overlay_does_not_trigger_recompilation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'source'; root.mkdir()
            file = root/'source.cpp'; file.write_text('original')
            original = file.stat().st_mtime_ns
            state = Path(directory)/'snapshot.json'
            timestamps.begin(root,state)
            file.write_text('original')
            timestamps.finish(root,state)
            self.assertEqual(file.stat().st_mtime_ns,original)
            timestamps.begin(root,state)
            file.write_text('changed')
            os.utime(file,ns=(original,original))
            timestamps.finish(root,state)
            self.assertGreater(file.stat().st_mtime_ns,original)
            self.assertFalse(state.exists())

    def test_repeat_source_preparation_reuses_fingerprints(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'source';root.mkdir()
            file=root/'source.cpp';file.write_text('unchanged source')
            state=Path(directory)/'snapshot.json'
            timestamps.begin(root,state);timestamps.finish(root,state)
            with patch.object(timestamps,'digest',wraps=timestamps.digest) as digest:
                timestamps.begin(root,state);timestamps.finish(root,state)
                digest.assert_not_called()
            before=file.stat().st_mtime_ns
            file.write_text('changed same mtime')
            os.utime(file,ns=(before,before))
            with patch.object(timestamps,'digest',wraps=timestamps.digest) as digest:
                timestamps.begin(root,state)
                self.assertGreater(digest.call_count,0)
                self.assertGreater(file.stat().st_mtime_ns,before)
