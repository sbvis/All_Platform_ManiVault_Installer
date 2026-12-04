"""Conservative checks for registered dependencies mapped to system installs."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess

PACKAGE_NAMES = {
    'qt': ('Qt6',), 'openssl': ('openssl',), 'lz4': ('liblz4', 'lz4'),
    'flann': ('flann',), 'hdf5-zlib': ('hdf5',), 'fmt': ('fmt',),
    'glfw': ('glfw3',), 'qads': ('qtadvanceddocking', 'qt-advanced-docking-system'),
    'libpng': ('libpng',), 'imagemagick': ('MagickWand', 'ImageMagick'),
    'cups': ('cups',), 'kompute': ('kompute',),
}

# Public Qt CMake modules in the registered default set. The four bundled
# implementation libraries and BuildInternals are build details, not packages
# that consumers can request with find_package(Qt6 COMPONENTS ...).
QT_REQUIRED_COMPONENTS = (
    'Qt6Concurrent', 'Qt6Core', 'Qt6Core5Compat', 'Qt6DBus', 'Qt6Designer',
    'Qt6Gui', 'Qt6Help', 'Qt6LabsAnimation', 'Qt6LabsFolderListModel',
    'Qt6LabsPlatform', 'Qt6LabsQmlModels', 'Qt6LabsSettings',
    'Qt6LabsSharedImage', 'Qt6LabsSynchronizer', 'Qt6LabsWavefrontMesh',
    'Qt6Linguist', 'Qt6Multimedia', 'Qt6MultimediaWidgets', 'Qt6Network',
    'Qt6OpenGL', 'Qt6OpenGLWidgets', 'Qt6Positioning', 'Qt6PositioningQuick',
    'Qt6PrintSupport', 'Qt6Qml', 'Qt6QmlAssetDownloader', 'Qt6QmlCompiler',
    'Qt6QmlCore', 'Qt6QmlImportScanner', 'Qt6QmlIntegration',
    'Qt6QmlLocalStorage', 'Qt6QmlMeta', 'Qt6QmlModels', 'Qt6QmlNetwork',
    'Qt6QmlWorkerScript', 'Qt6QmlXmlListModel', 'Qt6Quick',
    'Qt6QuickControls2', 'Qt6QuickControls2Basic',
    'Qt6QuickControls2BasicStyleImpl', 'Qt6QuickControls2FluentWinUI3StyleImpl',
    'Qt6QuickControls2Fusion', 'Qt6QuickControls2FusionStyleImpl',
    'Qt6QuickControls2Imagine', 'Qt6QuickControls2ImagineStyleImpl',
    'Qt6QuickControls2Impl', 'Qt6QuickControls2Material',
    'Qt6QuickControls2MaterialStyleImpl', 'Qt6QuickControls2Universal',
    'Qt6QuickControls2UniversalStyleImpl', 'Qt6QuickControls2WindowsStyleImpl',
    'Qt6QuickDialogs2', 'Qt6QuickDialogs2QuickImpl', 'Qt6QuickDialogs2Utils',
    'Qt6QuickEffects', 'Qt6QuickLayouts', 'Qt6QuickTemplates2', 'Qt6QuickTest',
    'Qt6QuickVectorImage', 'Qt6QuickVectorImageHelpers', 'Qt6QuickWidgets',
    'Qt6SerialPort', 'Qt6SpatialAudio', 'Qt6Sql', 'Qt6Svg', 'Qt6SvgWidgets',
    'Qt6Test', 'Qt6UiPlugin', 'Qt6WebChannel', 'Qt6WebChannelQuick',
    'Qt6WebEngineCore', 'Qt6WebEngineQuick', 'Qt6WebEngineQuickDelegatesQml',
    'Qt6WebEngineWidgets', 'Qt6Widgets', 'Qt6Xml',
)


def _version_tuple(value: str) -> tuple[int, ...]:
    match = re.match(r'\s*(\d+(?:\.\d+){1,3})', value)
    return tuple(int(part) for part in match.group(1).split('.')) if match else ()


def required_system_components(entry: dict) -> tuple[str, ...]:
    config = (entry.get('recipe') or {}).get('system') or {}
    if isinstance(config, dict) and 'components' in config:
        value = config.get('components')
        return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip())) if isinstance(value, list) else ()
    return QT_REQUIRED_COMPONENTS if entry.get('name') == 'qt' else ()


def _component_exists(prefix: Path, component: str) -> bool:
    lib_dirs = [prefix / 'lib', prefix / 'lib64', *sorted((prefix / 'lib').glob('*/'))]
    cmake_roots = [directory / 'cmake' for directory in lib_dirs]
    names = (component, 'Qt6' + component) if not component.startswith('Qt6') else (component,)
    for root in cmake_roots:
        for name in names:
            if (root / name / f'{name}Config.cmake').is_file():
                return True
    for directory in lib_dirs:
        for suffix in ('pkgconfig', 'share/pkgconfig'):
            pc_dir = directory / suffix
            if any((pc_dir / f'{name}.pc').is_file() for name in names):
                return True
        for name in names:
            if any((directory / f'lib{name}{extension}').exists() for extension in ('.a', '.so', '.dylib', '.dll', '.lib')):
                return True
    return False


def _version_from_prefix(prefix: Path, name: str) -> tuple[str, str]:
    lib_dirs = [prefix / 'lib', prefix / 'lib64', *sorted((prefix / 'lib').glob('*/'))]
    if name == 'qt':
        for lib_dir in lib_dirs:
            version_file = lib_dir / 'cmake/Qt6/Qt6ConfigVersion.cmake'
            if version_file.is_file():
                match = re.search(r'PACKAGE_VERSION\s+["\']([^"\']+)', version_file.read_text(errors='replace'))
                if match:
                    return match.group(1), 'Qt6 CMake package'
    aliases = PACKAGE_NAMES.get(name, (name,))
    for lib_dir in lib_dirs:
        pc_dir = lib_dir / 'pkgconfig'
        if not pc_dir.is_dir():
            continue
        for alias in aliases:
            candidates = sorted(pc_dir.glob(alias + '*.pc'))
            for candidate in candidates:
                match = re.search(r'^Version:\s*(\S+)', candidate.read_text(errors='replace'), re.M)
                if match:
                    return match.group(1), candidate.name
    for lib_dir in lib_dirs:
        cmake_dir = lib_dir / 'cmake'
        if not cmake_dir.is_dir():
            continue
        for alias in aliases:
            candidates = sorted(cmake_dir.glob(alias + '*/' + alias + '*ConfigVersion.cmake'))
            for candidate in candidates:
                match = re.search(r'PACKAGE_VERSION\s+["\']([^"\']+)', candidate.read_text(errors='replace'))
                if match:
                    return match.group(1), candidate.name
    marker = prefix / '.installer-version'
    if marker.is_file():
        return marker.read_text(errors='replace').strip(), marker.name
    return '', ''


@lru_cache(maxsize=256)
def _check_cached(prefix_text: str, modified: int, name: str, wanted: str,
                  platform: str, architectures: tuple[str, ...], components: tuple[str, ...]) -> tuple[bool, str, str]:
    del modified
    prefix = Path(prefix_text)
    if not prefix.is_dir():
        return False, 'folder not found', ''
    actual, source = _version_from_prefix(prefix, name)
    expected_version = _version_tuple(wanted)
    actual_version = _version_tuple(actual)
    if not actual_version:
        return False, 'could not read an installed package version', ''
    if expected_version and actual_version < expected_version:
        return False, f'version {actual} is older than {wanted}', actual
    if not expected_version:
        return False, f'cannot compare the registered version {wanted}', actual

    if name == 'qt':
        cmake_roots = [directory / 'cmake' for directory in
                       (prefix / 'lib', prefix / 'lib64', *sorted((prefix / 'lib').glob('*/')))]
        missing = [component for component in components
                   if not any((root / component / f'{component}Config.cmake').is_file() for root in cmake_roots)]
        if missing:
            return False, 'missing Qt components: ' + ', '.join(missing), actual
    elif components:
        missing = [component for component in components if not _component_exists(prefix, component)]
        if missing:
            return False, 'missing system components: ' + ', '.join(missing), actual

    aliases = ('Qt',) if name == 'qt' else PACKAGE_NAMES.get(name, (name,))
    candidates: list[Path] = []
    for directory in (prefix / 'lib', prefix / 'lib64', prefix / 'bin', prefix / 'plugins', prefix / 'qml'):
        if not directory.is_dir():
            continue
        for path in directory.rglob('*'):
            if not path.is_file() and not path.is_symlink():
                continue
            lowered = path.name.lower()
            if name == 'qt' or any(alias.lower().replace('-', '') in lowered.replace('-', '') for alias in aliases):
                if path.suffix.lower() in {'.a', '.dylib', '.so', '.dll', '.lib'} or '.so.' in lowered:
                    candidates.append(path)
                elif '.framework' in str(path).lower() and path.name == path.parent.parent.parent.name.removesuffix('.framework'):
                    candidates.append(path)
    candidates = list(dict.fromkeys(candidates))
    if not candidates:
        return False, f'no {name} library binaries were found under the mapped folder', actual

    if platform == 'macos':
        lipo = shutil.which('lipo') or shutil.which('xcrun')
        if not lipo:
            return False, 'Apple lipo is unavailable for universal-architecture checks', actual
        for binary in candidates:
            command = [lipo, '-verify_arch', *architectures, str(binary)] if Path(lipo).name == 'lipo' else [lipo, 'lipo', '-verify_arch', *architectures, str(binary)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=8)
            if result.returncode:
                return False, f'{binary.name} does not contain every requested macOS architecture', actual
    elif platform == 'linux':
        tool = shutil.which('readelf')
        if not tool:
            return False, 'readelf is unavailable for Linux architecture checks', actual
        expected_machine = {'x64': 'Advanced Micro Devices X86-64', 'arm64': 'AArch64'}.get(architectures[0] if architectures else '', '')
        checked = False
        for binary in candidates:
            if binary.suffix.lower() not in {'.so', '.dylib'} and '.so.' not in binary.name.lower():
                continue
            result = subprocess.run([tool, '-h', str(binary)], capture_output=True, text=True, timeout=8)
            if result.returncode:
                continue
            machine = re.search(r'^\s*Machine:\s*(.+)$', result.stdout, re.M)
            if machine:
                checked = True
                if expected_machine.lower() not in machine.group(1).lower():
                    return False, f'{binary.name} has the wrong Linux architecture', actual
        if not checked:
            return False, 'no readable shared library was found for Linux architecture checks', actual
    elif platform == 'windows':
        tool = shutil.which('dumpbin')
        if not tool:
            return False, 'Visual Studio dumpbin is unavailable for Windows architecture checks', actual
        expected_machine = {'x64': ('8664', 'x64'), 'arm64': ('aa64', 'arm64')}.get(architectures[0] if architectures else '', ('', ''))
        checked = False
        for binary in candidates:
            if binary.suffix.lower() not in {'.dll', '.lib'}:
                continue
            result = subprocess.run([tool, '/headers', str(binary)], capture_output=True, text=True, timeout=8)
            if result.returncode:
                continue
            machine = re.search(r'machine \(([^)]+)\)', result.stdout, re.I)
            if machine:
                checked = True
                if not any(value in machine.group(1).lower() for value in expected_machine):
                    return False, f'{binary.name} has the wrong Windows architecture', actual
        if not checked:
            return False, 'no readable library was found for Windows architecture checks', actual
    return True, f'{actual} ({source}); architecture compatible', actual


def inspect_system_install(entry: dict, platform: str, architectures: list[str] | tuple[str, ...]) -> dict:
    """Return a status; an invalid mapping is a managed-build fallback."""
    config = (entry.get('recipe') or {}).get('system') or {}
    components = required_system_components(entry)
    if not isinstance(config, dict) or not config.get('enabled'):
        return {'configured': False, 'compatible': False, 'prefix': '', 'reason': '', 'components': list(components)}
    raw_prefix = str(config.get('prefix') or '').strip()
    if not raw_prefix:
        return {'configured': True, 'compatible': False, 'prefix': '', 'reason': 'system folder is empty', 'components': list(components)}
    prefix = Path(os.path.expandvars(raw_prefix)).expanduser()
    try:
        prefix = prefix.resolve()
    except OSError:
        return {'configured': True, 'compatible': False, 'prefix': raw_prefix, 'reason': 'system folder could not be resolved', 'components': list(components)}
    if not prefix.is_dir():
        return {'configured': True, 'compatible': False, 'prefix': str(prefix), 'reason': 'folder not found', 'components': list(components)}
    try:
        stamp = prefix.stat().st_mtime_ns
        for directory in (prefix / 'lib', prefix / 'lib64', prefix / 'bin', prefix / 'plugins', prefix / 'qml'):
            try: stamp ^= directory.stat().st_mtime_ns
            except OSError: pass
        if entry['name'] == 'qt':
            for library_directory in (prefix / 'lib', prefix / 'lib64', *sorted((prefix / 'lib').glob('*/'))):
                version_file = library_directory / 'cmake/Qt6/Qt6ConfigVersion.cmake'
                try: stamp ^= version_file.stat().st_mtime_ns
                except OSError: pass
                for component in components:
                    config = library_directory / 'cmake' / component / f'{component}Config.cmake'
                    try: stamp ^= config.stat().st_mtime_ns
                    except OSError: pass
        compatible, reason, actual = _check_cached(str(prefix), stamp, str(entry['name']),
            str(entry.get('version') or ''), platform, tuple(architectures), components)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        compatible, reason, actual = False, str(exc), ''
    return {'configured': True, 'compatible': compatible, 'prefix': str(prefix), 'reason': reason,
            'version': actual, 'components': list(components)}
