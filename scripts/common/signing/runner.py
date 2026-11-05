"""Run signing tools without exposing credentials in build logs."""
import os
from pathlib import Path
import subprocess


class SigningRunner:
    def __init__(self, values):
        self.secrets = [str(values.get(key) or '') for key in
                        ['certificate_password', 'apple_password', 'gpg_passphrase', 'certificate_data', 'api_key_data', 'gpg_private_key']]

    def run(self, command, label, *, input=None, env=None, cwd=None, quiet=False):
        if not quiet:
            print(label, flush=True)
        result = subprocess.run([str(value) for value in command], input=input, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd)
        output = (result.stdout or '') + (result.stderr or '')
        for secret in self.secrets:
            if secret:
                output = output.replace(secret, '[redacted]')
        if result.returncode:
            raise RuntimeError(label + ' failed. ' + output[-3000:])
        return result.stdout


def private_file(directory: Path, name: str, data: bytes):
    path = directory / name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(data)
    return path
