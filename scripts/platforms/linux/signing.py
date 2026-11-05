"""Optional GPG detached signatures for Linux AppImages."""
import base64
import os
from pathlib import Path
import shutil
import tempfile
from scripts.common.signing.runner import private_file


def sign(artifact, env_file, context, values, runner, root):
    gpg = shutil.which('gpg') or shutil.which('gpg2')
    if not gpg:
        raise RuntimeError('GPG is required for Linux signing. Install GnuPG and retry Step 7.')
    with tempfile.TemporaryDirectory(prefix='manivault-gpg-') as directory:
        temporary = Path(directory)
        command = [gpg, '--batch', '--yes']
        isolated = values.get('key_source') == 'file'
        if isolated:
            home = temporary / 'keyring'
            home.mkdir(mode=0o700)
            command += ['--homedir', home]
        try:
            if isolated:
                key = private_file(temporary, 'private-key.asc', base64.b64decode(values['gpg_private_key']))
                runner.run([*command, '--pinentry-mode', 'loopback', '--passphrase-fd', '0', '--import', key],
                           'Importing the local GPG signing key', input=values.get('gpg_passphrase', '') + '\n')
            signature = artifact.with_name(artifact.name + '.asc')
            runner.run([*command, '--pinentry-mode', 'loopback', '--passphrase-fd', '0', '--armor',
                        '--local-user', values['gpg_key_id'], '--output', signature, '--detach-sign', artifact],
                       'Signing the AppImage with GPG', input=values.get('gpg_passphrase', '') + '\n')
            runner.run([*command, '--verify', signature, artifact], 'Verifying the AppImage signature')
            public = artifact.with_name(artifact.name + '.public-key.asc')
            public.write_text(runner.run([*command, '--armor', '--export', values['gpg_key_id']], 'Exporting the public verification key'))
            return [signature, public]
        finally:
            if isolated and shutil.which('gpgconf'):
                runner.run(['gpgconf', '--homedir', home, '--kill', 'gpg-agent'], 'Closing the temporary GPG keyring', quiet=True)
