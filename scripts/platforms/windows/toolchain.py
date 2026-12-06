"""Discover the installed MSVC toolchain without requiring a developer terminal."""
import os
from pathlib import Path
import shutil
import subprocess


def ninja(environment=None):
    """Find Ninja even when a per-user package install is not on PATH."""
    environment = environment or os.environ
    found = shutil.which('ninja', path=environment.get('PATH'))
    if found:
        return found
    candidates = [
        Path(os.environ.get('ProgramFiles', '')) / 'CMake/bin/ninja.exe',
        Path.home() / '.local/bin/ninja.exe',
    ]
    for program_files in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)')):
        if program_files:
            candidates.extend(Path(program_files).glob('Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja/ninja.exe'))
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return str(candidate)
    winget = Path(os.environ.get('LOCALAPPDATA', '')) / 'Microsoft/WinGet/Packages'
    if winget.is_dir():
        for package in sorted(winget.glob('Ninja-build.Ninja_*')):
            executable = package / 'ninja.exe'
            if executable.is_file():
                return str(executable)
    return None


def vswhere():
    found = shutil.which('vswhere')
    candidate = Path(os.environ.get('ProgramFiles(x86)', '')) / 'Microsoft Visual Studio/Installer/vswhere.exe'
    return found or (str(candidate) if candidate.is_file() else None)


def require_target_compiler(architecture='x64'):
    """Fail early with the exact Visual Studio component needed for a target."""
    if architecture not in {'x64', 'arm64'}:
        raise ValueError(f'Unsupported Windows target architecture: {architecture}')
    tool = vswhere()
    if not tool:
        raise RuntimeError('Visual Studio C++ Build Tools are required to build Windows targets.')
    component = ('Microsoft.VisualStudio.Component.VC.Tools.ARM64' if architecture == 'arm64'
                 else 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64')
    result = subprocess.run([tool, '-latest', '-products', '*', '-requires', component,
        '-property', 'installationPath'], capture_output=True, text=True, check=True)
    if not result.stdout.strip():
        raise RuntimeError(
            f'Visual Studio is missing the {architecture} C++ toolchain. '
            f'In Visual Studio Installer, modify the installed instance and add {component}.'
        )
    return result.stdout.strip()


def generator(architecture='x64', force_visual_studio=False, environment=None):
    if architecture not in {'x64', 'arm64'}:
        raise ValueError(f'Unsupported Windows target architecture: {architecture}')
    executable = ninja(environment)
    if not executable:
        raise RuntimeError('Ninja is required for Windows CMake builds. Install Ninja and retry.')
    # initialize_ninja_msvc() must be called first when C++ tools are not in PATH.
    return ['-G', 'Ninja', '-DCMAKE_MAKE_PROGRAM=' + executable]


def initialize_ninja_msvc(environment, architecture='x64'):
    """Set the Visual C++ environment so CMake/Ninja can build this target."""
    target_arch = {'x64': 'x64', 'arm64': 'arm64'}.get(architecture)
    if target_arch is None:
        raise ValueError(f'Unsupported Windows target architecture: {architecture}')
    ninja_executable = ninja(environment)
    if not ninja_executable:
        raise RuntimeError('Ninja is required for Windows CMake builds. Install Ninja and retry.')
    ninja_directory = str(Path(ninja_executable).parent)
    if ninja_directory not in environment.get('PATH', '').split(os.pathsep):
        environment['PATH'] = ninja_directory + os.pathsep + environment.get('PATH', '')
    host_arch = 'arm64' if 'arm64' in environment.get('PROCESSOR_ARCHITECTURE', '').lower() else 'x64'
    active_target = environment.get('VSCMD_ARG_TGT_ARCH', '').lower()
    if shutil.which('cl', path=environment.get('PATH')) and (active_target == target_arch or (not active_target and host_arch == target_arch)):
        return

    tool = vswhere()
    if not tool:
        raise RuntimeError('Visual Studio C++ Build Tools are required to configure Ninja on Windows.')
    installation = Path(require_target_compiler(target_arch))
    vcvars = installation / 'VC/Auxiliary/Build/vcvarsall.bat'
    if not vcvars.is_file():
        raise RuntimeError(f'Visual Studio C++ environment script was not found: {vcvars}')
    target_argument = target_arch if host_arch == target_arch else f'{host_arch}_{target_arch}'
    command = f'call "{vcvars}" {target_argument} >nul && set'
    # Pass cmd's command line as raw text. Building an argv list makes Python
    # escape the quotes in the vcvars path with backslashes; cmd.exe does not
    # treat those as quote escapes and fails when Visual Studio is under a
    # directory containing spaces.
    configured = subprocess.run(f'cmd.exe /d /c {command}', capture_output=True,
        text=True, check=False, encoding='mbcs', errors='replace')
    if configured.returncode:
        detail = (configured.stderr or configured.stdout).strip()[-2000:]
        raise RuntimeError('Visual Studio C++ environment setup failed' + (': ' + detail if detail else '.'))
    for line in configured.stdout.splitlines():
        separator = line.find('=')
        if separator > 0:
            name = line[:separator]
            # os.environ is case-insensitive on Windows, but its copy is an
            # ordinary dict. Normalize keys from `set` so PATH from vcvars
            # replaces any inherited Path spelling instead of creating a
            # second, stale entry that subprocess discovery ignores.
            existing = next((key for key in environment if key.casefold() == name.casefold()), None)
            if existing is not None:
                del environment[existing]
            environment['PATH' if name.casefold() == 'path' else name] = line[separator + 1:]
    if not shutil.which('cl', path=environment.get('PATH')):
        raise RuntimeError('Visual Studio did not provide the requested C++ compiler for Ninja.')


def nsis():
    found = shutil.which('makensis')
    candidate = Path(os.environ.get('ProgramFiles(x86)', '')) / 'NSIS/makensis.exe'
    if found: return found
    if candidate.is_file(): return str(candidate)
    raise RuntimeError('Install NSIS to create Windows setup executables.')
