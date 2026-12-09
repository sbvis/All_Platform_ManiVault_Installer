import contextlib
import datetime as dt
import io
import json
import secrets
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from installer_runtime.common.signing.credentials import CredentialStore, SERVICE
from installer_runtime.common.signing.settings import save_settings, public_settings
from scripts.common.signing.runner import SigningRunner


class Vault:
    def __init__(self): self.values = {}
    def get_password(self, service, account): return self.values.get((service, account))
    def set_password(self, service, account, password): self.values[service, account] = password
    def delete_password(self, service, account): self.values.pop((service, account), None)


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'repository'
        self.root.mkdir()
        self.vault = Vault()
    def store(self, system):
        return CredentialStore(self.root, system, self.base / 'private-signing', self.vault)

    def test_credentials_encrypted_outside_repository_and_deleted_from_vault(self):
        store = self.store('macos')
        self.assertFalse(store.configured)
        secret = secrets.token_urlsafe(24)
        result = save_settings(store, {'values': {'certificate_mode': 'system', 'identity': 'Developer ID Application: Fixture (ABCDEFGHIJ)',
            'notary_mode': 'apple-id', 'apple_id': 'fixture@example.invalid', 'team_id': 'ABCDEFGHIJ', 'apple_password': secret}})
        self.assertTrue(result['configured'])
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn(secret.encode(), store.path.read_bytes())
        self.assertFalse(any(self.root.iterdir()))
        self.assertEqual(store.load()['apple_password'], secret)
        store.delete()
        self.assertFalse(store.path.exists())
        self.assertEqual(self.vault.values, {})

    def test_platforms_and_workspaces_have_separate_credentials(self):
        windows = self.store('windows')
        save_settings(windows, {'values': {'certificate_mode': 'system', 'identity': 'A' * 40}})
        self.assertTrue(windows.configured)
        self.assertFalse(self.store('linux').configured)
        other = CredentialStore(self.base / 'other-repository', 'windows', self.base / 'private-signing', self.vault)
        self.assertFalse(other.configured)
        with self.assertRaisesRegex(ValueError, 'outside'):
            CredentialStore(self.root, 'linux', self.root / 'credentials', self.vault)

    def test_locked_keyring_and_invalid_settings_fail_without_plaintext_fallback(self):
        vault = Vault()
        vault.set_password = lambda *_: (_ for _ in ()).throw(RuntimeError('locked'))
        store = CredentialStore(self.root, 'windows', self.base / 'private-signing', vault)
        with self.assertRaisesRegex(ValueError, 'secure system'):
            save_settings(store, {'values': {'identity': 'A' * 40}})
        self.assertFalse(store.path.exists())
        with self.assertRaisesRegex(ValueError, 'thumbprint'):
            save_settings(self.store('windows'), {'values': {'identity': 'not-a-certificate'}})
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            save_settings(self.store('linux'), {'values': {'gpg_key_id': '--command'}})

    def test_partial_notarization_configuration_is_not_saved(self):
        store = self.store('macos')
        with self.assertRaisesRegex(ValueError, 'requires'):
            save_settings(store, {'values': {'identity': 'Developer ID Application: Fixture', 'notary_mode': 'apple-id', 'apple_id': 'fixture@example.invalid'}})
        self.assertFalse(store.configured)

    def test_signing_tool_errors_redact_passwords(self):
        secret = secrets.token_urlsafe(24)
        runner = SigningRunner({'certificate_password': secret})
        result = subprocess.CompletedProcess(['tool'], 1, stdout='', stderr='invalid password ' + secret)
        with patch('scripts.common.signing.runner.subprocess.run', return_value=result), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError) as error:
                runner.run(['tool', secret], 'Signing fixture')
        self.assertNotIn(secret, str(error.exception))
        self.assertIn('[redacted]', str(error.exception))

    def test_step_seven_only_runs_when_configured(self):
        import importlib.util
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('signing_workflow_engine_test', root / 'scripts/common/workflow/installer_engine.py')
        engine = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(engine)
        environment = self.base / 'project.env'
        environment.touch()
        for configured, expected in [(False, [5,6]), (True, [5,6,7])]:
            environment.with_name('native-context.json').write_text(json.dumps({'signing_configured':configured}))
            numbers=[]
            def stage(number, logs, operation, *args):
                numbers.append(number)
                return self.base/'installer.dmg' if number==5 else None
            with patch.object(engine, 'workflow_stage', side_effect=stage):
                engine.package_verify_sign(environment, [])
            self.assertEqual(numbers, expected)

    def test_windows_signing_uses_sha256_timestamping_and_verification(self):
        from scripts.platforms.windows.signing import sign_file
        from unittest.mock import MagicMock
        runner=MagicMock()
        values={'certificate_mode':'system','identity':'A'*40,'timestamp_url':'https://timestamp.example.invalid'}
        with patch('scripts.platforms.windows.signing.signing_tool',return_value=Path('signtool.exe')):
            sign_file(self.base/'app.exe',values,runner)
        sign=list(map(str,runner.run.call_args_list[0].args[0]))
        verify=list(map(str,runner.run.call_args_list[1].args[0]))
        self.assertIn('/fd',sign);self.assertIn('SHA256',sign);self.assertIn('/tr',sign)
        self.assertIn('verify',verify);self.assertIn('/pa',verify)
