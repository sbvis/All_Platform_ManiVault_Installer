#!/usr/bin/env python3
"""Install a registered source pin without changing its saved configuration."""
from __future__ import annotations
import argparse
import json
import re
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())
sys.path.insert(0, str(ROOT))
from installer_runtime.common import locking as fcntl  # noqa: E402


def verify_artifacts(source: Path, entry: dict) -> None:
    for value in entry.get('artifacts', []):
        artifact = (source / value).resolve()
        if not artifact.is_relative_to(source.resolve()) or not artifact.is_file() or artifact.stat().st_size == 0:
            raise ValueError(f"{entry['name']} source is incomplete: required file {value} is missing. Uninstall this cached source and install it again.")


def pinned_checkout_ready(source: Path, entry: dict, version: str) -> bool:
    actual = subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'], capture_output=True, text=True)
    expected = subprocess.run(['git', '-C', str(source), 'rev-parse', '--verify', f'{version}^{{commit}}'], capture_output=True, text=True)
    if actual.returncode or expected.returncode or actual.stdout.strip() != expected.stdout.strip():
        return False
    patch_name = str(entry.get('patch_file') or '').strip()
    if patch_name:
        patch_file = (Path(__file__).parent / patch_name).resolve()
        if not patch_file.is_file():
            return False
        patch_text = patch_file.read_bytes().replace(b'\r\n', b'\n')
        forward = subprocess.run(['git', 'apply', '--check', '-p1'], cwd=source,
                                  input=patch_text, capture_output=True)
        reverse = subprocess.run(['git', 'apply', '--check', '--reverse', '-p1'], cwd=source,
                                  input=patch_text, capture_output=True)
        if forward.returncode and reverse.returncode:
            return False
    return True


def install_source(name: str, root: Path = ROOT) -> Path:
    manifest_path = root / 'installer_database/source_pins.json'
    entry = next((item for item in json.loads(manifest_path.read_text())['dependencies'] if item['name'] == name), None)
    if entry is None:
        raise ValueError('Source is no longer registered.')
    libraries = (root / 'libraries').resolve()
    source = (libraries / entry['source']).resolve()
    if source == libraries or not source.is_relative_to(libraries):
        raise ValueError('Source folder must remain inside libraries.')
    version = str(entry.get('version') or entry.get('git_tag') or '')
    marker = source / str(entry.get('version_file') or '.installer-version')
    if source.is_dir():
        if marker.is_file() and marker.read_text().strip() == version:
            try:
                verify_artifacts(source, entry)
            except ValueError:
                cache_valid = False
            else:
                cache_valid = pinned_checkout_ready(source, entry, version)
            if not cache_valid:
                # A stale receipt must not make an incomplete, modified, or
                # wrong-revision checkout look reusable. Preserve it for
                # recovery, then fetch the verified pinned source below.
                previous = libraries / '.previous_sources' / f'{name}-incomplete'
                if previous.exists():
                    import time
                    previous = previous.with_name(previous.name + '-' + str(int(time.time())))
                previous.parent.mkdir(parents=True, exist_ok=True)
                source.rename(previous)
                print(f'Preserved invalid {name} source in {previous}; reinstalling the pinned source.', flush=True)
            else:
                print(f'{name} {version} is already installed.')
                return source
        if source.exists():
            check = subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'], capture_output=True, text=True)
            expected = subprocess.run(['git', '-C', str(source), 'rev-parse', '--verify', f'{version}^{{commit}}'], capture_output=True, text=True)
            if check.returncode == expected.returncode == 0 and check.stdout.strip() == expected.stdout.strip():
                verify_artifacts(source, entry)
                if entry.get('version_file'):
                    marker.write_text(version + '\n')
                return source
            raise ValueError('The cache folder contains another version. Change version to use a new cache folder.')
    url = str(entry.get('sourceUrl') or '')
    if not re.fullmatch(r'https://(?:github|gitlab)\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?', url):
        raise ValueError('Set this source’s repository URL before installing.')
    libraries.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.source-install-', dir=libraries))
    try:
        checkout = temporary / 'checkout'
        subprocess.run(['git', 'clone', '-c', 'core.autocrlf=false', '-c', 'core.longpaths=true', '--no-checkout', url, str(checkout)], check=True)
        subprocess.run(['git', '-C', str(checkout), 'fetch', 'origin', version], check=True)
        subprocess.run(['git', '-C', str(checkout), 'checkout', '--detach', 'FETCH_HEAD'], check=True)
        subprocess.run(['git', '-C', str(checkout), 'submodule', 'update', '--init', '--recursive'], check=True)
        verify_artifacts(checkout, entry)
        if entry.get('version_file'):
            (checkout / str(entry['version_file'])).write_text(version + '\n')
        source.parent.mkdir(parents=True, exist_ok=True)
        checkout.rename(source)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    print(f'Installed {name} {version}.', flush=True)
    return source


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    args = parser.parse_args()
    lock_path = ROOT / 'scripts/.locks/shared-dependencies.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            install_source(args.name)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            parser.exit(1, f'Source installation failed: {exc}\n')
