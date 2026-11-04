"""Temporary short build paths for Chromium/Qt WebEngine on Windows."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess


@contextmanager
def short_build_paths(state: Path):
    work = state / 'vcpkg-work'
    work.mkdir(parents=True, exist_ok=True)
    drive = None
    # A forced termination can bypass finally. Reuse only this workspace's
    # mapping; the dependency lock prevents another preparation using it.
    mappings = subprocess.run(['subst'], capture_output=True, text=True)
    for line in (mappings.stdout or '').splitlines():
        source, separator, target = line.partition(' => ')
        if separator and os.path.normcase(os.path.abspath(target.strip())) == os.path.normcase(os.path.abspath(work)):
            drive = source[:2]
            break
    for letter in 'ZYXWVUTSRQPONMLKJIHGF':
        if drive is not None:
            break
        candidate = letter + ':'
        if not Path(candidate + '\\').exists():
            result = subprocess.run(['subst', candidate, str(work)], capture_output=True)
            if result.returncode == 0:
                drive = candidate
                break
    if drive is None:
        raise RuntimeError('No free drive letter is available for the short Qt WebEngine build path.')
    try:
        yield ['--x-buildtrees-root=' + drive + '/b', '--x-packages-root=' + drive + '/p']
    finally:
        subprocess.run(['subst', drive, '/D'], capture_output=True)
