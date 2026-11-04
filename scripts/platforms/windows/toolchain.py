"""Discover the installed MSVC toolchain without requiring a developer terminal."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


def vswhere():
    found = shutil.which('vswhere')
    candidate = Path(os.environ.get('ProgramFiles(x86)', '')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
    return found or (str(candidate) if candidate.is_file() else None)


def generator():
    if shutil.which('cl'):
        return ['-G', 'Ninja']
    tool = vswhere()
    if not tool:
        raise RuntimeError('Install Visual Studio Build Tools with Desktop development with C++.')
    result = subprocess.run([tool, '-latest', '-products', '*', '-requires',
        'Microsoft.VisualStudio.Component.VC.Tools.x86.x64', '-format', 'json'], capture_output=True, text=True, check=True)
    installs = json.loads(result.stdout)
    if not installs:
        raise RuntimeError('Visual Studio is installed, but its C++ build tools are missing.')
    major = installs[0]['installationVersion'].split('.')[0]
    help_text = subprocess.check_output(['cmake', '--help'], text=True)
    match = re.search(r'Visual Studio ' + re.escape(major) + r' \d{4}', help_text)
    if not match:
        raise RuntimeError('Update CMake to support the installed Visual Studio version.')
    return ['-G', match[0], '-A', 'x64']


def nsis():
    found = shutil.which('makensis')
    candidate = Path(os.environ.get('ProgramFiles(x86)', '')) / 'NSIS/makensis.exe'
    if found: return found
    if candidate.is_file(): return str(candidate)
    raise RuntimeError('Install NSIS to create Windows setup executables.')
