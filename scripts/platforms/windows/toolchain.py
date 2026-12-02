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


def generator(architecture='x64', force_visual_studio=False):
    target = {'x64': 'x64', 'arm64': 'ARM64'}.get(architecture)
    if target is None:
        raise ValueError(f'Unsupported Windows target architecture: {architecture}')
    if shutil.which('cl') and not force_visual_studio:
        return ['-G', 'Ninja']
    tool = vswhere()
    if not tool:
        raise RuntimeError('Install Visual Studio Build Tools with Desktop development with C++.')
    component = ('Microsoft.VisualStudio.Component.VC.Tools.ARM64' if architecture == 'arm64'
                 else 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64')
    result = subprocess.run([tool, '-latest', '-products', '*', '-requires', component,
        '-format', 'json'], capture_output=True, text=True, check=True)
    installs = json.loads(result.stdout)
    if not installs:
        raise RuntimeError('Visual Studio is installed, but its C++ build tools are missing.')
    major = installs[0]['installationVersion'].split('.')[0]
    help_text = subprocess.check_output(['cmake', '--help'], text=True)
    match = re.search(r'Visual Studio ' + re.escape(major) + r' \d{4}', help_text)
    if not match:
        raise RuntimeError('Update CMake to support the installed Visual Studio version.')
    return ['-G', match[0], '-A', target]


def nsis():
    found = shutil.which('makensis')
    candidate = Path(os.environ.get('ProgramFiles(x86)', '')) / 'NSIS/makensis.exe'
    if found: return found
    if candidate.is_file(): return str(candidate)
    raise RuntimeError('Install NSIS to create Windows setup executables.')
