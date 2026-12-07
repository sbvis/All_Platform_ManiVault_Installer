import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('workflow_events_engine',next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())/'scripts/common/workflow/installer_engine.py')
engine=importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

class WorkflowEventsTests(unittest.TestCase):
    def test_operation_logs_keyword_and_success_markers(self):
        logs=[]
        def operation(*,logs): logs.append(('INFO','test','operation'))
        with contextlib.redirect_stdout(io.StringIO()): engine.workflow_stage(1,logs,operation,logs=logs)
        self.assertIn('[studio-stage:1:running]',logs[0][2])
        self.assertIn('[studio-stage:1:completed]',logs[-1][2])

    def test_failure_is_preserved_and_recorded(self):
        logs=[]
        def fail(): raise RuntimeError('failed fixture')
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError,'failed fixture'):
            engine.workflow_stage(4,logs,fail)
        self.assertIn('[studio-stage:4:failed]',logs[-1][2])

    def test_nonzero_diagnosis_marks_failure(self):
        logs=[]
        with contextlib.redirect_stdout(io.StringIO()):
            result=engine.workflow_stage(3,logs,lambda:1)
        self.assertEqual(result,1)
        self.assertIn('[studio-stage:3:failed]',logs[-1][2])

    def test_dependency_preflight_uses_existing_macos_script(self):
        calls = []
        def run(command, **kwargs):
            calls.append(command)
            if kwargs.get('stage') == 'dependency prerequisites':
                self.assertTrue(Path(command[1]).is_file())
                raise RuntimeError('preflight checked')
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'manifest.json'
            manifest.write_text(json.dumps({'dependencies': []}))
            with patch.object(engine, 'host', return_value='macos'), patch.object(engine, 'run_logged', side_effect=run):
                with self.assertRaisesRegex(RuntimeError, 'preflight checked'):
                    engine.install_dependencies(manifest, {}, 'if-missing', [])
        self.assertEqual(Path(calls[0][1]).parent.name, 'dependencies')

    def test_individual_library_does_not_unconditionally_provision_qt(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'dependencies.json'
            manifest.write_text(json.dumps({'dependencies': []}))
            with patch.object(engine, 'host', return_value='macos'), patch.object(engine, 'run_logged') as run:
                engine.install_dependencies(manifest, {'Profile ID': 'workspace'}, 'if-missing', [], selected='lz4')
            commands = [call.args[0] for call in run.call_args_list]
            self.assertEqual(len(commands), 2)
            self.assertTrue(commands[-1][1].endswith('run_dependency_manager.sh'))
            self.assertNotIn('vcpkg_backend.py', ' '.join(str(value) for command in commands for value in command))
