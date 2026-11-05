"""Developer ID application signing, notarization and stapled DMG output."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import secrets
import shutil
import tempfile
import sys
from scripts.common.signing.runner import private_file
from scripts.common.packaging import publish_installer

MACHO = {bytes.fromhex(value) for value in ['feedface', 'cefaedfe', 'feedfacf', 'cffaedfe', 'cafebabe', 'bebafeca', 'cafebabf', 'bfbafeca']}


@contextmanager
def signing_identity(values, runner, temporary):
    keychain = None
    try:
        identity = values.get('identity', '')
        if values.get('certificate_mode') == 'file':
            keychain = temporary / 'signing.keychain-db'
            password = secrets.token_urlsafe(32)
            runner.secrets.append(password)
            certificate = private_file(temporary, 'certificate.p12', base64.b64decode(values['certificate_data']))
            runner.run(['security', 'create-keychain', '-p', password, keychain], 'Creating a temporary signing keychain')
            runner.run(['security', 'set-keychain-settings', '-lut', '21600', keychain], 'Preparing the temporary keychain')
            runner.run(['security', 'unlock-keychain', '-p', password, keychain], 'Unlocking the temporary signing keychain')
            runner.run(['security', 'import', certificate, '-k', keychain, '-P', values.get('certificate_password', ''), '-T', '/usr/bin/codesign'], 'Importing the signing certificate')
            runner.run(['security', 'set-key-partition-list', '-S', 'apple-tool:,apple:', '-s', '-k', password, keychain], 'Allowing the signing tool to use the imported private key')
        command = ['security', 'find-identity', '-v', '-p', 'codesigning'] + ([keychain] if keychain else [])
        identities = runner.run(command, 'Checking the Developer ID signing identity')
        import re
        found = re.findall(r'([A-Fa-f0-9]{40})\s+"([^"]+)"', identities)
        matches = [(fingerprint, label) for fingerprint, label in found if not identity or identity in {fingerprint, label}]
        matches = [(fingerprint, label) for fingerprint, label in matches if 'Developer ID Application:' in label]
        if len(matches) != 1:
            raise RuntimeError('Choose one valid Developer ID Application certificate, including its private key, for macOS distribution signing.')
        yield matches[0][0], keychain
    finally:
        if keychain is not None:
            runner.run(['security', 'delete-keychain', keychain], 'Deleting the temporary signing keychain', quiet=True)


def notarize(path, values, runner, temporary):
    mode = values.get('notary_mode', 'none')
    if mode == 'none':
        return False
    if mode == 'api-key':
        key = temporary / 'notary-key.p8'
        if not key.exists():
            private_file(temporary, key.name, base64.b64decode(values['api_key_data']))
        auth = ['--key', key, '--key-id', values['key_id'], '--issuer', values['issuer_id']]
    else:
        auth = ['--apple-id', values['apple_id'], '--team-id', values['team_id'], '--password', values['apple_password']]
    output = runner.run(['xcrun', 'notarytool', 'submit', path, *auth, '--wait', '--output-format', 'json'],
                        'Uploading ' + path.name + ' to Apple and waiting for notarization')
    try:
        result = json.loads(output)
    except ValueError:
        raise RuntimeError('Apple returned an unreadable notarization response.') from None
    if result.get('status') != 'Accepted':
        request_id = str(result.get('id', ''))
        raise RuntimeError('Apple did not accept notarization. Request ' + request_id + '. Review the certificate, hardened runtime and Apple notarization report before retrying.')
    print('Apple notarization accepted.', flush=True)
    return True


def sign(artifact, env_file, context, values, runner, root):
    from scripts.common.signing.workflow import environment
    env = environment(env_file)
    staged = Path(env['INSTALL_DMG_TEMP_DIR']) / env['VOLUME_NAME'] / env['VOLUME_NAME']
    app = staged / (env['VOLUME_NAME'] + '.app')
    if not app.is_dir():
        raise RuntimeError('The prepared Mac app is missing. Create the installer before running Step 7.')
    with tempfile.TemporaryDirectory(prefix='manivault-apple-signing-') as directory:
        temporary = Path(directory)
        entitlements = private_file(temporary, 'runtime.plist', plistlib.dumps({
            'com.apple.security.cs.allow-jit': True,
            'com.apple.security.cs.allow-unsigned-executable-memory': True,
            'com.apple.security.cs.disable-library-validation': True,
        }))
        with signing_identity(values, runner, temporary) as (identity, keychain):
            base = ['codesign', '--force', '--sign', identity, '--timestamp', '--options', 'runtime']
            if keychain:
                base += ['--keychain', keychain]
            binaries, visited = [], set()
            for path in staged.rglob('*'):
                if not path.is_file() or path.is_symlink() or path.resolve() in visited:
                    continue
                with path.open('rb') as stream:
                    if stream.read(4) not in MACHO:
                        continue
                visited.add(path.resolve())
                binaries.append(path)
            for path in sorted(binaries, key=lambda p: len(p.parts), reverse=True):
                options = ['--entitlements', entitlements] if '/Contents/MacOS/' in str(path) else []
                runner.run([*base, *options, path], 'Signing ' + path.name)
            bundles = [p for p in staged.rglob('*') if p.is_dir() and not p.is_symlink() and p.suffix in {'.app', '.framework'}]
            for bundle in sorted(bundles, key=lambda p: len(p.parts), reverse=True):
                options = ['--entitlements', entitlements] if bundle.suffix == '.app' else []
                runner.run([*base, *options, bundle], 'Sealing ' + bundle.name)
            runner.run(['codesign', '--verify', '--strict', '--deep', app], 'Verifying the signed application')
            if values.get('notary_mode', 'none') != 'none':
                archive = temporary / 'application.zip'
                runner.run(['ditto', '-c', '-k', '--keepParent', staged, archive], 'Preparing the app and external plugins for Apple notarization')
                notarize(archive, values, runner, temporary)
                runner.run(['xcrun', 'stapler', 'staple', app], 'Stapling the application notarization ticket')
                runner.run(['xcrun', 'stapler', 'validate', app], 'Validating the application notarization ticket')
            signed = temporary / artifact.name
            child_env = dict(os.environ, MANIVAULT_PYTHON=sys.executable, MANIVAULT_SIGNING_FINALIZE='1', SIGNING_OUTPUT_FILE=str(signed))
            runner.run(['bash', root / 'scripts/platforms/macos/entrypoints/create_installer.sh', env_file],
                        'Creating the disk image containing the signed application', env=child_env, cwd=root)
            runner.run(['codesign', '--force', '--sign', identity, '--timestamp', *(['--keychain', keychain] if keychain else []), signed], 'Signing the disk image')
            runner.run(['codesign', '--verify', '--strict', signed], 'Verifying the signed disk image')
            if notarize(signed, values, runner, temporary):
                runner.run(['xcrun', 'stapler', 'staple', signed], 'Stapling the disk-image notarization ticket')
                runner.run(['xcrun', 'stapler', 'validate', signed], 'Validating the disk-image notarization ticket')
            else:
                print('Developer ID signing completed; Apple notarization is not configured.', flush=True)
            publish_installer(signed, artifact)
    return []
