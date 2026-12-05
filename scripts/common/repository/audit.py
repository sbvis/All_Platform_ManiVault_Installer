#!/usr/bin/env python3
"""Audit tracked source for common credential and portability mistakes.

Reports paths and line numbers only; matched credential values are never printed.
This is a focused guard, not a replacement for a dedicated secret scanner.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import subprocess

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / '.manivault-root').is_file())
PATTERNS = {
    'GitHub token': re.compile(r'(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})'),
    'private key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    'credential-bearing URL': re.compile(r'https?://[^\s/@]+@'),
    'personal home path': re.compile(r'(?:/Users/[A-Za-z0-9_.-]+/|/home/[A-Za-z0-9_.-]+/|[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+\\)'),
    'literal credential': re.compile(r'''(?i)(?:token|secret|password|api_key)\s*=\s*["'][^"'\s$<>]{12,}["']'''),
}
PATH_FIELDS = {'Source root', 'Build root', 'Install directory', 'Install copy directory',
               'DMG staging directory', 'Core source directory', 'Qt directory', 'Vulkan SDK directory',
               'Projects JSON', 'App JSON', 'App icon', 'Windows icon', 'Windows installer background',
               'Windows installer header image', 'Linux icon', 'Main folder icon', 'DMG background', 'Folder icons directory',
               'License directory', 'Assets directory', 'Installer materials root'}
PRIVATE_NAMES = {'.env', 'id_rsa', 'id_ed25519', 'id_ecdsa', '.netrc', '.npmrc', '.pypirc'}


def inspect_text(name: str, text: str) -> list[tuple[str, int, str]]:
    return [(name, number, label) for number, line in enumerate(text.splitlines(), 1)
            for label, pattern in PATTERNS.items() if pattern.search(line)]


def inspect_configuration(name: str, text: str) -> list[tuple[str, int, str]]:
    if not name.startswith('installer_database/') or not name.endswith('.json'):
        return []
    data = json.loads(text)
    issues = []
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in PATH_FIELDS and isinstance(item, str) and item and (PurePosixPath(item).is_absolute() or bool(PureWindowsPath(item).drive) or item.startswith("\\")):
                    issues.append((name, 0, 'absolute shared configuration path: ' + key))
                walk(item)
        elif isinstance(value, list):
            for item in value: walk(item)
    walk(data)
    return issues


def audit(root: Path) -> tuple[int, list[tuple[str, int, str]]]:
    result = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], capture_output=True, check=True)
    paths = [value for value in result.stdout.decode('utf-8').split('\0') if value]
    issues = []
    for name in paths:
        path = root / name
        if not path.is_file(): continue
        if path.name.lower() in PRIVATE_NAMES or path.suffix.lower() in {'.p12', '.pfx', '.key', '.pem', '.keystore'}:
            issues.append((name, 0, 'potential private credential file'))
        raw = path.read_bytes()
        if b'\0' in raw: continue
        try: content = raw.decode('utf-8')
        except UnicodeDecodeError: continue
        issues.extend(inspect_text(name, content))
        try:
            issues.extend(inspect_configuration(name, content))
        except json.JSONDecodeError as exc:
            issues.append((name, exc.lineno, 'invalid shared JSON configuration'))
    return len(paths), issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    count, issues = audit(args.root.resolve())
    for path, line, label in issues:
        print(f'{path}:{line}: {label}')
    if issues:
        print(f'Source audit failed: {len(issues)} finding(s). Values were not printed.')
        return 1
    print(f'Source audit passed for {count} tracked files.')
    return 0


if __name__ == '__main__':
    try: raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print('Source audit requires a Git checkout and valid shared JSON: ' + type(exc).__name__)
        raise SystemExit(1)
