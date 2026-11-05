#!/usr/bin/env python3
"""Reject incomplete Mach-O slices before publishing a universal installer."""
import argparse
from pathlib import Path
import subprocess

MACHO = {bytes.fromhex(value) for value in ['feedface', 'cefaedfe', 'feedfacf', 'cffaedfe', 'cafebabe', 'bebafeca', 'cafebabf', 'bfbafeca']}


def verify(root: Path, architectures: list[str]) -> int:
    if not architectures:
        raise ValueError('At least one installer architecture is required')
    checked = set()
    failures = []
    for path in root.rglob('*'):
        if not path.is_file() or path.resolve() in checked:
            continue
        checked.add(path.resolve())
        with path.open('rb') as stream:
            if stream.read(4) not in MACHO:
                continue
        if any(subprocess.run(['lipo', '-verify_arch', arch, str(path)], capture_output=True, text=True).returncode for arch in architectures):
            failures.append(str(path.relative_to(root)))
    if failures:
        raise ValueError('Installer contains binaries missing required architectures (' + ', '.join(architectures) + '):\n' + '\n'.join(failures))
    print('Installer architecture verification passed for ' + ', '.join(architectures))
    return len(checked)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--architectures', default='x86_64;arm64')
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('Installer staging folder is missing')
    try:
        verify(args.root, [value for value in args.architectures.split(';') if value])
    except ValueError as exc:
        parser.exit(1, str(exc) + '\n')
