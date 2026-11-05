"""Authenticode signing for deployed applications and their NSIS installer."""
import base64
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from scripts.common.signing.runner import private_file
from scripts.common.packaging import publish_installer


def signing_tool():
    found = shutil.which('signtool.exe') or shutil.which('signtool')
    if found:
        return Path(found)
    roots = [Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')),
             Path(os.environ.get('ProgramFiles', 'C:/Program Files'))]
    candidates = []
    for root in roots:
        candidates += list((root / 'Windows Kits/10/bin').glob('*/x64/signtool.exe'))
        candidates += list((root / 'Windows Kits/10/bin').glob('*/arm64/signtool.exe'))
    if not candidates:
        raise RuntimeError('Windows SDK SignTool is missing. Install Windows SDK signing tools, then retry Step 7.')
    return sorted(candidates, key=lambda path: path.parent.parent.name, reverse=True)[0]


def sign_file(path: Path, values, runner):
    tool = signing_tool()
    with tempfile.TemporaryDirectory(prefix='manivault-signing-') as directory:
        command = [tool, 'sign', '/fd', 'SHA256', '/td', 'SHA256', '/tr', values['timestamp_url']]
        if values.get('certificate_mode') == 'file':
            certificate = private_file(Path(directory), 'signing.pfx', base64.b64decode(values['certificate_data']))
            command += ['/f', certificate, '/p', values.get('certificate_password', '')]
        else:
            command += ['/s', 'My', '/sha1', values['identity']]
        runner.run([*command, path], 'Signing ' + path.name)
        runner.run([tool, 'verify', '/pa', '/all', path], 'Verifying ' + path.name)


def sign(artifact, env_file, context, values, runner, root):
    from scripts.common.native_backend import Backend
    backend = Backend(context, system='windows')
    stage = backend.build / 'installer-stage'
    config = backend.build / 'CPackConfig.cmake'
    if not stage.is_dir() or not config.is_file():
        raise RuntimeError('The Windows packaging stage is missing. Create the installer before signing it.')
    tool = signing_tool()
    for path in sorted(stage.rglob('*')):
        if path.is_file() and path.suffix.lower() in {'.exe', '.dll'}:
            try:
                runner.run([tool, 'verify', '/pa', '/all', path], 'Checking existing signature', quiet=True)
            except RuntimeError:
                sign_file(path, values, runner)
    with tempfile.TemporaryDirectory(prefix='manivault-nsis-') as directory:
        # NSIS signs the generated uninstaller through a helper that reads the
        # secure credential store. The generated build file contains no secrets.
        helper = root / 'scripts/common/signing/workflow.py'
        command = subprocess.list2cmdline([sys.executable, str(helper), 'windows-file']) + ' "%1"'
        escaped = command.replace('$', '$$').replace('`', '$\\`')
        defines = '!uninstfinalize `' + escaped + '` = 0'
        config_copy = Path(directory) / 'CPackConfig.cmake'
        config_copy.write_text(config.read_text() + '\nset(CPACK_NSIS_DEFINES [====[' + defines + ']====])\n')
        runner.run(['cpack', '--config', config_copy, '-G', 'NSIS'], 'Rebuilding the installer with the signed application and uninstaller', cwd=backend.build)
    rebuilt = backend.build / 'package-output' / artifact.name
    if not rebuilt.is_file():
        raise RuntimeError('NSIS did not produce the signed application installer.')
    sign_file(rebuilt, values, runner)
    publish_installer(rebuilt, artifact)
    return []
