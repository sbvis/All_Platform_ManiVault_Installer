"""Install the pinned Qt kit from Qt's prebuilt archives with aqtinstall."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


DEFAULT_MODULES = (
    'qt5compat', 'qtmultimedia', 'qtpositioning', 'qtserialport', 'qtsvg',
    'qttools', 'qtwebchannel', 'qtwebengine',
)
# These modules are shipped in Qt's base desktop archives for supported kits,
# rather than as separately listed aqt add-on archives on every platform.
BASE_ARCHIVE_MODULES = frozenset({'qtsvg', 'qttools'})
MODULE_CONFIGS = {
    'qt5compat': 'Qt6Core5Compat',
    'qtmultimedia': 'Qt6Multimedia',
    'qtpositioning': 'Qt6Positioning',
    'qtserialport': 'Qt6SerialPort',
    'qtsvg': 'Qt6Svg',
    'qtwebchannel': 'Qt6WebChannel',
    'qtwebengine': 'Qt6WebEngineCore',
}
AQT_VERSION = '3.3.1.dev13'
# aqtinstall 3.3.0 cannot parse the Qt 6.10 Windows ARM64 WebEngine
# extension feed. Use the upstream fix from PR #941 until it is released.
AQT_SOURCE = 'git+https://github.com/miurahr/aqtinstall.git@4a53344c99a2db45c06e62e3c39510dcabc53ca7'


def qt_architecture(system: str, architecture: str) -> str:
    if system == 'windows' and architecture == 'x64':
        return 'win64_msvc2022_64'
    if system == 'windows' and architecture == 'arm64':
        # Use Qt's native Windows ARM64 repository. The x64-hosted
        # cross-compiled kit omits Qt WebEngine, which the application needs.
        return 'win64_msvc2022_arm64'
    if system == 'linux' and architecture == 'x64':
        return 'linux_gcc_64'
    if system == 'linux' and architecture == 'arm64':
        return 'linux_gcc_arm64'
    raise ValueError(f'No prebuilt Qt kit is configured for {system}/{architecture}.')


def qt_install_folder(system: str, architecture: str) -> str:
    """Return aqt's Qt installation folder (distinct from its archive token)."""
    folders = {
        ('windows', 'x64'): 'msvc2022_64',
        ('windows', 'arm64'): 'msvc2022_arm64',
        ('linux', 'x64'): 'gcc_64',
        ('linux', 'arm64'): 'gcc_arm64',
    }
    try:
        return folders[(system, architecture)]
    except KeyError:
        raise ValueError(f'No prebuilt Qt install folder is configured for {system}/{architecture}.') from None


def required_modules(extra_modules: str = '') -> list[str]:
    modules = list(DEFAULT_MODULES)
    modules.extend(item for item in re.split(r'[,\s]+', extra_modules.strip()) if item)
    if any(not re.fullmatch(r'qt[a-zA-Z0-9]+', item) for item in modules):
        raise ValueError('Additional Qt modules must use Qt module names such as qtcharts or qtgraphs.')
    return sorted(set(modules))


def kit_path(libraries: Path, system: str, architecture: str, version: str) -> Path:
    return libraries / 'qt' / version / qt_install_folder(system, architecture)


def _kit_components_ready(kit: Path, system: str, modules: list[str]) -> bool:
    required = [kit / 'lib/cmake/Qt6/Qt6Config.cmake',
                kit / 'lib/cmake/Qt6WebEngineCore/Qt6WebEngineCoreConfig.cmake']
    required.extend(kit / 'lib/cmake' / MODULE_CONFIGS[module] /
                    (MODULE_CONFIGS[module] + 'Config.cmake')
                    for module in modules if module in MODULE_CONFIGS)
    if not all(path.is_file() for path in required):
        return False
    if 'qttools' in modules:
        suffix = '.exe' if system == 'windows' else ''
        if not all((kit / 'bin' / (name + suffix)).is_file()
                   for name in ('assistant', 'designer', 'linguist')):
            return False
    return True


def kit_is_ready(libraries: Path, system: str, architecture: str, version: str,
                 extra_modules: str = '') -> bool:
    kit = kit_path(libraries, system, architecture, version)
    expected = {'version': version, 'architecture': qt_architecture(system, architecture),
                'modules': required_modules(extra_modules)}
    if not _kit_components_ready(kit, system, expected['modules']):
        return False
    marker = kit / '.manivault-qt-kit.json'
    if not marker.exists():
        # Recover an already complete aqt install if the process exited before
        # writing its receipt; the requested component set is checked above.
        return True
    try:
        return json.loads(marker.read_text(encoding='utf-8')) == expected
    except (OSError, ValueError):
        return False


def qt_host_tools_ready(libraries: Path, version: str) -> bool:
    """Check x64 Qt build and deployment tools required for Windows ARM64."""
    kit = qt_host_tools_path(libraries, version)
    required = [kit / 'lib/cmake/Qt6/Qt6Config.cmake',
                kit / 'lib/cmake/Qt6CoreTools/Qt6CoreToolsConfig.cmake']
    required.extend(kit / 'bin' / (tool + '.exe')
                    for tool in ('moc', 'rcc', 'uic', 'windeployqt', 'qtpaths'))
    return all(path.is_file() for path in required)


def qt_host_tools_path(libraries: Path, version: str) -> Path:
    """Keep host executables separate from a user's x64 target Qt kit."""
    return libraries / 'qt-host' / version / qt_install_folder('windows', 'x64')


def _python(venv: Path) -> Path:
    return venv / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def _aqt_environment() -> dict[str, str]:
    """Use the shared, bounded-timeout and verified-mirror policy for every Qt kit."""
    env = dict(os.environ)
    env.setdefault('AQT_CONFIG', str(Path(__file__).with_name('aqt.ini')))
    return env


def _aqt_python(libraries: Path) -> Path:
    tools = libraries / '.tools'
    venv = tools / 'aqtinstall'
    python = _python(venv)
    if not python.is_file():
        venv.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, '-m', 'venv', str(venv)], check=True)
    installed = subprocess.run([str(python), '-c',
        "from importlib.metadata import version; print(version('aqtinstall'))"],
        capture_output=True, text=True)
    if installed.returncode or installed.stdout.strip() != AQT_VERSION:
        subprocess.run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--retries', '5', '--timeout', '60', AQT_SOURCE], check=True)
    return python


def install_qt_host_tools(libraries: Path, version: str) -> Path:
    """Install a minimal, separate x64 Qt kit for ARM64 host-side tools."""
    kit = qt_host_tools_path(libraries, version)
    if qt_host_tools_ready(libraries, version):
        print(f'Qt {version} x64 host tools are already ready at {kit}', flush=True)
        return kit

    output_root = libraries / 'qt-host'
    resolved_root = output_root.resolve()
    if not resolved_root.is_relative_to(libraries.resolve()):
        raise RuntimeError(f'Refusing to install Qt host tools outside {libraries}.')
    if kit.exists() or kit.is_symlink():
        resolved_kit = kit.resolve()
        if not resolved_kit.is_relative_to(resolved_root):
            raise RuntimeError(f'Refusing to install Qt host tools outside {output_root}.')
    archives = libraries / '.downloads/qt' / version / qt_architecture('windows', 'x64')
    archives.mkdir(parents=True, exist_ok=True)
    python = _aqt_python(libraries)
    command = [str(python), '-m', 'aqt', 'install-qt', 'windows', 'desktop', version,
               qt_architecture('windows', 'x64'), '--outputdir', str(output_root),
               '--archive-dest', str(archives), '--keep', '--archives', 'qtbase']
    # Keep the host kit to Qt's base archive: it provides Qt6CoreTools,
    # windeployqt, qtpaths, moc, rcc, and uic without add-on modules. Keeping
    # it in qt-host prevents a forced ARM64 rebuild from replacing the x64
    # target kit with this smaller tool-only installation.
    subprocess.run(command, check=True, env=_aqt_environment())
    if not qt_host_tools_ready(libraries, version):
        raise RuntimeError(f'Qt {version} x64 host-tools installation is missing Qt6CoreTools, moc, rcc, uic, windeployqt, or qtpaths.')
    print(f'Qt {version} x64 host tools are ready at {kit}', flush=True)
    return kit


def install_qt(libraries: Path, system: str, architecture: str, version: str,
               extra_modules: str = '', mode: str = 'if-missing') -> Path:
    """Install only the default project modules and explicitly requested extras."""
    arch = qt_architecture(system, architecture)
    modules = required_modules(extra_modules)

    output_root = libraries / 'qt'
    # aqt's architecture token identifies the archive, while its extracted
    # directory uses Qt's kit folder name (for example msvc2022_64).
    # Keep all readiness checks, receipts, and cleanup pointed at the same
    # directory used by kit_path().
    kit = kit_path(libraries, system, architecture, version)
    marker = kit / '.manivault-qt-kit.json'
    receipt = {'version': version, 'architecture': arch, 'modules': modules}
    qt_config = kit / 'lib/cmake/Qt6/Qt6Config.cmake'
    webengine_config = kit / 'lib/cmake/Qt6WebEngineCore/Qt6WebEngineCoreConfig.cmake'
    if mode != 'always' and kit_is_ready(libraries, system, architecture, version, extra_modules):
        if not marker.exists():
            marker.write_text(json.dumps(receipt, sort_keys=True, indent=2) + '\n', encoding='utf-8')
        print(f'Qt {version} prebuilt kit is already ready at {kit}', flush=True)
        return kit

    allowed_root = output_root.resolve()
    if kit.exists():
        resolved_kit = kit.resolve()
        if not resolved_kit.is_relative_to(allowed_root):
            raise RuntimeError(f'Refusing to replace a Qt kit outside {allowed_root}.')
        shutil.rmtree(resolved_kit)
    kit.parent.mkdir(parents=True, exist_ok=True)

    python = _aqt_python(libraries)

    if system == 'windows':
        # Qt publishes the supported ARM64 binaries, including WebEngine,
        # under the windows_arm64 host. The windows host's cross-compiled
        # archive is a different and incomplete module set.
        target = 'windows_arm64' if architecture == 'arm64' else 'windows'
    else:
        target = 'linux_arm64' if architecture == 'arm64' else 'linux'
    available_text = subprocess.check_output(
        [str(python), '-m', 'aqt', 'list-qt', target, 'desktop', '--modules', version, arch],
        text=True, env=_aqt_environment())
    available = {name for name in re.split(r'\s+', available_text) if re.fullmatch(r'qt[a-zA-Z0-9]+', name)}
    missing = sorted(set(modules) - available - BASE_ARCHIVE_MODULES)
    if missing:
        raise RuntimeError(f'Qt {version} {target}/{arch} does not provide the requested modules: {", ".join(missing)}.')
    install_modules = sorted(set(modules) & available)

    archives = libraries / '.downloads/qt' / version / arch
    archives.mkdir(parents=True, exist_ok=True)
    command = [str(python), '-m', 'aqt', 'install-qt', target, 'desktop', version, arch,
               '--outputdir', str(output_root), '--archive-dest', str(archives), '--keep']
    if install_modules:
        command.extend(['--modules', *install_modules])
    subprocess.run(command, check=True, env=_aqt_environment())
    if not qt_config.is_file() or not webengine_config.is_file():
        raise RuntimeError(f'Qt {version} {arch} installation is missing its Qt6 or QtWebEngine CMake package.')
    if not _kit_components_ready(kit, system, modules):
        raise RuntimeError(f'Qt {version} {arch} installation is missing one or more requested module components.')
    marker.write_text(json.dumps(receipt, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    print(f'Qt {version} prebuilt kit is ready at {kit}', flush=True)
    return kit
