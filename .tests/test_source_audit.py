import json
import unittest
from scripts.common.repository.audit import inspect_text, inspect_configuration


class SourceAuditTests(unittest.TestCase):
    def test_credentials_are_reported_without_values(self):
        value = 'gh' + 'p_' + 'A' * 30
        findings = inspect_text('example.txt', value)
        self.assertEqual(findings, [('example.txt', 1, 'GitHub token')])
        self.assertNotIn(value, repr(findings))
        self.assertTrue(inspect_text('file', 'https://' + 'name:password@host/repo'))
        self.assertTrue(inspect_text('file', '/Users/' + 'someone/project/'))

    def test_standard_os_relocation_patterns_are_allowed(self):
        self.assertEqual(inspect_text('packager.sh', "grep -E '/Users/|/usr/local/|/opt/homebrew/'"), [])
        self.assertEqual(inspect_text('source.json', 'https://github.com/ManiVaultStudio/core.git'), [])

    def test_shared_paths_are_portable_on_every_host(self):
        for value in ['/private/work/build', 'C:\\Builds\\installer']:
            data = json.dumps({'records': [{'Build root': value}]})
            self.assertTrue(inspect_configuration('installer_database/projects.json', data))
        self.assertEqual(inspect_configuration('installer_database/projects.json', json.dumps({'records': [{'Build root': 'builds/example'}]})), [])

    def test_posix_absolute_paths_are_detected_with_windows_path_semantics(self):
        from pathlib import PureWindowsPath
        from unittest.mock import patch
        from scripts.common.repository import audit as module
        with patch.object(module, 'Path', PureWindowsPath):
            self.assertTrue(module.inspect_configuration('installer_database/projects.json',
                json.dumps({'records': [{'Build root': '/private/work/build'}]})))
