#!/usr/bin/env python3
"""Portable launcher; all runtime locations are derived from this checkout."""
from __future__ import annotations
import os
from pathlib import Path
import platform
import subprocess
import sys
import uuid


def main():
    if sys.version_info < (3, 10):
        raise SystemExit('ManiVault Studio needs Python 3.10 or newer.')
    root = next((parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file()), None)
    if root is None:
        raise SystemExit("This checkout is incomplete. Restore .manivault-root or clone the repository again.")
    runtime = root / '.venv'
    python = runtime / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if runtime.exists():
        try:
            valid = subprocess.run([str(python), '-c', 'import sys,platform; raise SystemExit(sys.version_info < (3,10) or platform.system() != ' + repr(platform.system()) + ')'], capture_output=True).returncode == 0
        except OSError:
            valid = False
        if not valid:
            runtime.rename(root / ('.venv.previous-' + uuid.uuid4().hex[:8]))
    if not python.is_file(): subprocess.run([sys.executable, '-m', 'venv', str(runtime)], check=True)
    modules = 'import psutil, keyring, cryptography' + ('; import dmgbuild' if sys.platform == 'darwin' else '')
    if subprocess.run([str(python), '-c', modules], capture_output=True).returncode:
        subprocess.run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '--retries', '5', '--timeout', '60', '-r', str(root / 'requirements.txt')], check=True)
    env = dict(os.environ, PATH=str(python.parent) + os.pathsep + os.environ.get('PATH', ''))
    return subprocess.call([str(python), str(root / 'installer_runtime/server.py'), *sys.argv[1:]], cwd=root, env=env)


if __name__ == '__main__':
    try: raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError) as exc:
        print('Setup could not finish. Check Python and network access, then reopen the launcher.\n' + str(exc), file=sys.stderr)
        raise SystemExit(1)
