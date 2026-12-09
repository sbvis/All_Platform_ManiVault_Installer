#!/usr/bin/env python3
"""Export reviewed source without repository identity or machine-local state."""
import argparse
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
import zipfile
from scripts.common.repository.audit import inspect_text, inspect_configuration, ROOT

SOURCE_DIRS = {'docs', 'installer_database', 'installer_materials', 'installer_runtime', 'scripts', '.tests', 'ui'}
SOURCE_FILES = {'.gitignore', '.manivault-root', 'README.md', 'requirements.txt', 'Start.py', 'Start.sh', 'Start.cmd', 'Start.command', 'LICENSE', 'LICENSE.md', 'LICENSE.txt'}
BLOCKED_PARTS = {'.git', '.github', '.ssh', '.aws', '.azure', '.secrets', '__pycache__', '.venv', 'node_modules'}
PRIVATE_SUFFIXES = {'.p8', '.p12', '.pfx', '.key', '.pem', '.keystore', '.keychain', '.keychain-db', '.pyc', '.log'}


def export_source(root, destination):
    root, destination = Path(root).resolve(), Path(destination).resolve()
    raw = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], capture_output=True, check=True).stdout
    contents = []
    for name in sorted(set(raw.decode('utf-8').split('\0')) - {''}):
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Invalid source file path.')
        if relative.parts[0] not in SOURCE_DIRS and name not in SOURCE_FILES:
            continue
        if set(relative.parts) & BLOCKED_PARTS or relative.suffix.lower() in PRIVATE_SUFFIXES:
            continue
        if name.startswith(('installer_database/local/', 'installer_database/history/', 'installer_database/legacy/')):
            continue
        if relative.name.startswith('.env') and relative.name not in {'.env.example', '.env.template'}:
            continue
        if relative.name in {'.netrc', '.npmrc', '.pypirc', 'id_rsa', 'id_ed25519', 'id_ecdsa', '.database.lock', '.transaction.json'}:
            continue
        path = root / name
        if path.is_symlink():
            raise ValueError('Source export does not allow symbolic links: ' + name)
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b'\0' not in data:
            try:
                text = data.decode('utf-8')
            except UnicodeDecodeError:
                text = None
            if text is not None and (inspect_text(name, text) or inspect_configuration(name, text)):
                raise ValueError('Source privacy audit failed for ' + name + '; values were not printed.')
        contents.append((name, data, path.stat().st_mode))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        archive = Path(temporary) / 'source.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
            for name, data, mode in contents:
                info = zipfile.ZipInfo(name)
                info.external_attr = (mode & 0xFFFF) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                output.writestr(info, data)
        archive.replace(destination)
    return len(contents)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='builds/share/installer-source.zip')
    args = parser.parse_args()
    destination = Path(args.output).expanduser()
    if not destination.is_absolute():
        destination = ROOT / destination
    count = export_source(ROOT, destination)
    print(f'Exported {count} source files. Git history, GitHub configuration, credentials, and local state are excluded.')


if __name__ == '__main__':
    main()
