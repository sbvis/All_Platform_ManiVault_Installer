"""Encrypt signing credentials outside the checkout using a system-keyring key."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import tempfile
from installer_runtime.common.platform import host

SERVICE = 'ManiVault Installer Signing'


def native_keyring():
    try:
        import keyring
        backend = keyring.get_keyring()
        candidates = getattr(backend, 'backends', [backend])
        allowed = ('keyring.backends.macOS', 'keyring.backends.Windows', 'keyring.backends.SecretService', 'keyring.backends.kwallet')
        for candidate in candidates:
            if type(candidate).__module__.startswith(allowed) and candidate.priority > 0:
                return candidate
    except Exception:
        pass
    raise ValueError('Unlock your system credential store and retry. A secure macOS Keychain, Windows Credential Locker, or Linux desktop keyring is required.')


class CredentialStore:
    def __init__(self, workspace: Path, system: str | None = None, directory: Path | None = None, vault=None):
        self.system = system or host()
        self.workspace = workspace.resolve()
        identifier = hashlib.sha256(str(self.workspace).encode()).hexdigest()[:24]
        self.account = identifier + '-' + self.system
        if directory is None:
            if self.system == 'macos':
                base = Path.home() / 'Library/Application Support'
            elif self.system == 'windows':
                base = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local')))
            else:
                base = Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local/share')))
            directory = base / 'ManiVaultInstaller/signing'
        self.directory = directory.resolve()
        if self.directory.is_relative_to(self.workspace):
            raise ValueError('Signing credential storage must be outside the repository.')
        self.path = self.directory / (self.account + '.encrypted')
        self._vault = vault

    @property
    def configured(self):
        return self.path.is_file()

    @property
    def vault(self):
        if self._vault is None:
            self._vault = native_keyring()
        return self._vault

    def load(self):
        if not self.configured:
            return {}
        try:
            from cryptography.fernet import Fernet
            key = self.vault.get_password(SERVICE, self.account)
            if not key:
                raise ValueError('Signing credentials need their system-keyring key. Unlock the credential store or delete and re-enter signing credentials.')
            return json.loads(Fernet(key.encode()).decrypt(self.path.read_bytes()))
        except ValueError:
            raise
        except Exception:
            raise ValueError('Saved signing credentials could not be unlocked. Unlock the system credential store, or delete and re-enter them.') from None

    def save(self, values):
        from cryptography.fernet import Fernet
        try:
            key = self.vault.get_password(SERVICE, self.account)
            if not key:
                key = Fernet.generate_key().decode()
                self.vault.set_password(SERVICE, self.account, key)
            ciphertext = Fernet(key.encode()).encrypt(json.dumps(values).encode())
        except Exception:
            raise ValueError('Signing credentials could not be saved to the secure system credential store.') from None
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != 'nt':
            self.directory.chmod(0o700)
        descriptor, temporary = tempfile.mkstemp(prefix='.signing-', dir=self.directory)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(ciphertext)
                stream.flush()
                os.fsync(stream.fileno())
            Path(temporary).replace(self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def delete(self):
        try:
            if self.vault.get_password(SERVICE, self.account) is not None:
                self.vault.delete_password(SERVICE, self.account)
        except Exception:
            raise ValueError('The system credential store could not delete the saved signing key. Unlock it and retry.') from None
        self.path.unlink(missing_ok=True)
