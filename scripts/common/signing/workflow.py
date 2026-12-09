#!/usr/bin/env python3
"""Sign only when this workspace has local credentials for the host platform."""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.manivault-root').is_file())
sys.path.insert(0, str(ROOT))
from installer_runtime.common.platform import host, installer_suffixes  # noqa: E402
from installer_runtime.common.signing.credentials import CredentialStore  # noqa: E402
from scripts.common.packaging import publish_installer  # noqa: E402
from scripts.common.signing.runner import SigningRunner  # noqa: E402


def environment(path: Path):
    values = {}
    for line in path.read_text().splitlines():
        key, separator, raw = line.partition('=')
        if separator and key.replace('_', '').isalnum():
            parts = shlex.split(raw)
            values[key] = parts[0] if parts else ''
    return values


def verify_installer(path: Path, system: str):
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError('Packaging did not produce a complete installer.')
    if path.suffix.lower() not in {value.lower() for value in installer_suffixes(system)}:
        raise RuntimeError('The generated installer has the wrong platform format.')
    if system == 'macos':
        subprocess.run(['hdiutil', 'verify', str(path)], check=True, stdout=subprocess.DEVNULL)
    else:
        with path.open('rb') as stream:
            magic = stream.read(4)
        if system == 'windows' and magic[:2] != b'MZ':
            raise RuntimeError('The Windows installer is not a valid executable.')
        if system == 'linux' and magic != b'\x7fELF':
            raise RuntimeError('The AppImage is not a valid Linux executable.')
    print('Installer integrity verified: ' + path.name, flush=True)
    if system == 'macos':
        print('Mac distribution signing and notarization are optional; ad-hoc signed installers can run locally.', flush=True)


def sign_generated(artifact: Path, env_file: Path, root: Path = ROOT, store=None):
    store = store or CredentialStore(root)
    if not store.configured:
        raise ValueError('No signing credentials are configured for this operating system.')
    values = store.load()
    config = json.loads(env_file.with_name('native-context.json').read_text())
    runner = SigningRunner(values)
    if store.system == 'macos':
        from scripts.platforms.macos.signing import sign
    elif store.system == 'windows':
        from scripts.platforms.windows.signing import sign
    else:
        from scripts.platforms.linux.signing import sign
    extras = sign(artifact, env_file, config, values, runner, root) or []
    verify_installer(artifact, store.system)
    destination = Path(config.get('signing_output_directory') or artifact.parent)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / artifact.name
    if target.resolve() != artifact.resolve():
        publish_installer(artifact, target)
    for extra in extras:
        publish_installer(extra, destination / extra.name)
    stat = target.stat()
    checksum = hashlib.sha256()
    with target.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    digest = checksum.hexdigest()
    metadata = {'platform': store.system, 'signed': True, 'notarized': store.system == 'macos' and values.get('notary_mode', 'none') != 'none',
                'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns, 'sha256': digest,
                'signed_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'sidecars': [extra.name for extra in extras]}
    from installer_runtime.common.database import _write_json
    _write_json(target.with_name(target.name + '.signing.json'), metadata)
    print('Signed and verified installer published: ' + target.name, flush=True)
    return target


def sign_windows_file(path: Path):
    store = CredentialStore(ROOT, 'windows')
    if host() != 'windows' or not store.configured:
        raise ValueError('Windows signing credentials are required for this signing operation.')
    from scripts.platforms.windows.signing import sign_file
    values = store.load()
    sign_file(path, values, SigningRunner(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['sign', 'verify', 'windows-file'])
    parser.add_argument('artifact', type=Path)
    parser.add_argument('--context', type=Path)
    args = parser.parse_args()
    def stop(_signum, _frame):
        raise SystemExit(130)
    signal.signal(signal.SIGTERM, stop)
    if args.action == 'verify':
        verify_installer(args.artifact, host())
    elif args.action == 'windows-file':
        sign_windows_file(args.artifact)
    else:
        if args.context is None:
            parser.error('Signing requires the generated project environment.')
        sign_generated(args.artifact, args.context)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print('Signing failed: ' + str(exc), file=sys.stderr)
        raise SystemExit(1)
