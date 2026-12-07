#!/usr/bin/env python3
"""Manage the existing universal dependency recipes as cached vcpkg overlay ports."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())
sys.path.insert(0, str(ROOT))
from installer_runtime.common import locking as fcntl
from installer_runtime.common.dependency_config import manifest_data, version_environment
from installer_runtime.common.performance import automatic_jobs, vcpkg_parallelism
from installer_runtime.common.system_install import inspect_system_install

BASELINE = 'afa249f12f52ed8a3b919f195495ba8b330288d1'
REPOSITORY = 'https://github.com/microsoft/vcpkg.git'
EXTERNAL = {'hdilib-vulkan'}


def run(command, **kwargs):
    subprocess.run([str(value) for value in command], check=True, **kwargs)


def macos_compiler_environment(environment: dict[str, str]) -> dict[str, str]:
    """Pin every macOS build to one selected Apple compiler, linker and SDK."""
    if sys.platform != 'darwin':
        return environment
    resolved = environment.copy()
    developer_dir = resolved.get('DEVELOPER_DIR', '').strip()
    if not developer_dir:
        try:
            developer_dir = subprocess.check_output(
                ['xcode-select', '-p'], text=True, stderr=subprocess.STDOUT
            ).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            detail = getattr(exc, 'output', None)
            detail = detail.decode(errors='replace') if isinstance(detail, bytes) else str(detail or exc)
            raise RuntimeError(
                "Apple's active developer directory could not be resolved with xcode-select -p. "
                'Install or select Xcode Command Line Tools, then run xcode-select --install. '
                f'Detail: {detail.strip()[-1200:]}'
            ) from None
    if not developer_dir or not Path(developer_dir).is_dir():
        raise RuntimeError(f"Apple's active developer directory is missing or invalid: {developer_dir or '(empty)'}. Select a valid Xcode/Command Line Tools installation.")
    resolved['DEVELOPER_DIR'] = developer_dir
    commands = {
        'CC': ['xcrun', '--find', 'clang'],
        'CXX': ['xcrun', '--find', 'clang++'],
        'LD': ['xcrun', '--find', 'ld'],
        'SDKROOT': ['xcrun', '--sdk', 'macosx', '--show-sdk-path'],
    }
    for variable, command in commands.items():
        try:
            value = subprocess.check_output(command, text=True, stderr=subprocess.STDOUT,
                                            env=resolved).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            detail = getattr(exc, 'output', None)
            detail = detail.decode(errors='replace') if isinstance(detail, bytes) else str(detail or exc)
            raise RuntimeError(
                f"Apple's active compiler/SDK could not be resolved with {' '.join(command)}. "
                'Install or select Xcode Command Line Tools, then run xcode-select --install. '
                f'Detail: {detail.strip()[-1200:]}'
            ) from None
        if not value or (variable != 'SDKROOT' and not Path(value).is_file()) or (variable == 'SDKROOT' and not Path(value).is_dir()):
            raise RuntimeError(f"Apple's active {variable} is missing or invalid: {value or '(empty)'}. Select a valid Xcode/Command Line Tools installation.")
        resolved[variable] = value
    # Managed universal dependency builds own their target flags. Carrying
    # shell-level arch/sysroot flags into vcpkg's compiler probe can make
    # CMake reject an otherwise valid active Apple compiler on another Mac.
    for variable in ('CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS'):
        resolved.pop(variable, None)
    resolved['CMAKE_OSX_SYSROOT'] = resolved['SDKROOT']
    print(
        "Using one Apple toolchain: "
        f"developer={resolved['DEVELOPER_DIR']}; CC={resolved['CC']}; "
        f"CXX={resolved['CXX']}; LD={resolved['LD']}; SDK={resolved['SDKROOT']}",
        flush=True,
    )
    return resolved


def bootstrap(libraries: Path) -> Path:
    checkout = libraries / '.tools/vcpkg'
    checkout.parent.mkdir(parents=True, exist_ok=True)
    if not checkout.exists():
        temporary = checkout.with_name('vcpkg-clone')
        if temporary.exists():
            shutil.rmtree(temporary)
        temporary.mkdir()
        run(['git', '-C', temporary, 'init'])
        if os.name == 'nt':
            run(['git', '-C', temporary, 'config', 'core.longpaths', 'true'])
        run(['git', '-C', temporary, 'remote', 'add', 'origin', REPOSITORY])
        run(['git', '-C', temporary, 'fetch', '--depth=1', 'origin', BASELINE])
        run(['git', '-C', temporary, 'checkout', '--detach', BASELINE])
        temporary.rename(checkout)
    commit = subprocess.check_output(['git', '-C', str(checkout), 'rev-parse', 'HEAD'], text=True).strip()
    if commit != BASELINE:
        raise RuntimeError(f'vcpkg checkout must be at the pinned baseline {BASELINE}; found {commit}')
    binary = checkout / ('vcpkg.exe' if os.name == 'nt' else 'vcpkg')
    if not binary.is_file():
        if os.name == 'nt':
            run(['cmd', '/d', '/c', str(checkout / 'bootstrap-vcpkg.bat'), '-disableMetrics'])
        else:
            run(['bash', checkout / 'bootstrap-vcpkg.sh', '-disableMetrics'])
    return binary


def output_roots(entry: dict) -> list[Path]:
    """Retain each recipe's complete install prefix, including headers/configs."""
    roots = set()
    for value in dict.fromkeys([*entry['artifacts'], *entry.get('runtimeArtifacts', [])]):
        path = Path(value)
        parts = path.parts[1:] if path.parts[0] in {'libraries', 'libs'} else path.parts
        if path.is_absolute() or '..' in parts:
            raise ValueError('Unsafe dependency artifact path')
        for index, part in enumerate(parts):
            if part in {'build_universal', 'install_universal', 'install_universal_static', 'build_arm64', 'install'}:
                roots.add(Path(*parts[:index + 1]))
                break
        else:
            candidate = Path(*parts)
            prefix = candidate.parent if candidate.suffix else candidate
            if prefix == Path('.'):
                raise ValueError(f'Place dependency outputs in an installation folder: {value}')
            roots.add(prefix)
    return sorted(path for path in roots if not any(path != parent and path.is_relative_to(parent) for parent in roots))



def dependency_order(name: str, entries: list[dict]) -> list[str]:
    by_name = {entry['name']: entry for entry in entries}
    result, visiting, visited = [], set(), set()
    def visit(current):
        if current in visiting:
            raise ValueError('Dependency cycle detected at ' + current)
        if current in visited:
            return
        if current not in by_name:
            raise ValueError('Unknown prerequisite: ' + current)
        visiting.add(current)
        requirements = list(by_name[current].get('requires', []))
        for requirement in requirements:
            visit(requirement)
        visiting.remove(current)
        visited.add(current)
        if current not in EXTERNAL:
            result.append(current)
    visit(name)
    return result


def prepare_ports(root: Path, libraries: Path, entries: list[dict], qt_version: str) -> Path:
    overlay = libraries / '.vcpkg/ports'
    overlay.mkdir(parents=True, exist_ok=True)
    all_entries = [entry for entry in entries if entry['name'] not in EXTERNAL]
    qt_entry = next((item for item in all_entries if item['name'] == 'qt'), None)
    qt_system = inspect_system_install(qt_entry, 'macos', ['x86_64', 'arm64']) if qt_entry else {'compatible': False}
    for entry in all_entries:
        port = overlay / ('mv-' + entry['name'])
        port.mkdir(exist_ok=True)
        recipe = port / 'recipe'
        if recipe.exists():
            shutil.rmtree(recipe)
        # Cache keys include recipe inputs, without unrelated app/configuration files.
        known = {'openssl', 'qt', 'openmp', 'lz4', 'flann', 'hdf5-zlib', 'cups', 'qads', 'fmt', 'kompute', 'glfw'}
        if entry['name'] in known or entry['script'].upper() == 'GENERIC':
            files = ['scripts/common/dependencies/vcpkg_recipe.py', 'scripts/common/dependencies/download_archive.sh']
            if entry['script'].upper() == 'GENERIC':
                files += ['scripts/common/dependencies/dependency_recipe.py', 'scripts/common/dependencies/cmake_config.py']
            else:
                files.append('scripts/platforms/macos/dependencies/' + entry['script'])
            if entry['name'] == 'qads':
                files.append('scripts/common/dependencies/patch_qt6_private_target.py')
            if entry['name'] == 'qt':
                files.append('scripts/platforms/macos/config/aqt.ini')
            for filename in files:
                destination = recipe / filename
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / filename, destination)
        else:
            shutil.copytree(root / 'scripts', recipe / 'scripts', ignore=shutil.ignore_patterns('.locks', '__pycache__'))
        required = set()
        by_name = {item['name']: item for item in entries}
        def visit(name):
            if name in required or name not in by_name:
                return
            required.add(name)
            for dependency in by_name[name].get('requires', []):
                visit(dependency)
        visit(entry['name'])
        if entry['name'] == 'kompute':
            visit('hdilib-vulkan')
        versions = version_environment([item for item in entries if item['name'] in required])
        plan = dict(entry, versions=versions, qt_version=qt_version if entry['name'] in {'qt', 'qads'} else None)
        if entry['name'] == 'qads' and qt_system['compatible']:
            plan['system_qt_prefix'] = qt_system['prefix']
        # Qt preparation and the shell manager must describe the same defaults;
        # an unset default must not invalidate every previously cached package.
        defaults = {'DEPENDENCY_BUILD_TYPE': 'Release', 'DEPENDENCY_MIN_MACOS_VERSION': '12.0',
                    'DEPENDENCY_ARCHS': 'x86_64;arm64'}
        plan['environment'] = {key: os.environ.get(key) or value for key, value in defaults.items()}
        qt_entry = next((item for item in entries if item['name'] == 'qt'), None)
        qt_extra_modules = ((qt_entry.get('recipe') or {}).get('extra_modules') if qt_entry else '') or os.environ.get('QT_EXTRA_MODULES', '')
        if qt_extra_modules:
            plan['environment']['QT_EXTRA_MODULES'] = qt_extra_modules
        plan['outputs'] = [str(path) for path in output_roots(entry)]
        (recipe / '.manivault-root').write_text('Recipe workspace\n')
        (recipe / 'plan.json').write_text(json.dumps(plan, sort_keys=True, indent=2) + '\n')
        dependencies = ['mv-' + name for name in entry.get('requires', []) if name not in EXTERNAL
                        and not (name == 'qt' and qt_system['compatible'])]
        (port / 'vcpkg.json').write_text(json.dumps({'name': 'mv-' + entry['name'],
            'version-string': entry['version'], 'description': 'ManiVault universal ' + entry['name'],
            'supports': 'osx', 'dependencies': dependencies}, indent=2) + '\n')
        (port / 'portfile.cmake').write_text('''# Existing recipes produce universal binaries independently of the host triplet.
set(VCPKG_POLICY_EMPTY_INCLUDE_FOLDER enabled)
set(VCPKG_POLICY_SKIP_ABSOLUTE_PATHS_CHECK enabled)
set(VCPKG_POLICY_SKIP_DUMPBIN_CHECKS enabled)
set(VCPKG_POLICY_SKIP_PKGCONFIG_CHECK enabled)
vcpkg_find_acquire_program(PYTHON3)
vcpkg_execute_required_process(
    COMMAND "${PYTHON3}" "${CMAKE_CURRENT_LIST_DIR}/recipe/scripts/common/dependencies/vcpkg_recipe.py"
        "${CMAKE_CURRENT_LIST_DIR}/recipe" "${CURRENT_BUILDTREES_DIR}"
        "${CURRENT_PACKAGES_DIR}" "${CURRENT_INSTALLED_DIR}"
    WORKING_DIRECTORY "${CURRENT_BUILDTREES_DIR}"
    LOGNAME universal-build
)
''')
    return overlay


def same_tree(first: Path, second: Path) -> bool:
    if not second.is_dir() or second.is_symlink():
        return False
    def signature(root):
        checksum = hashlib.sha256()
        for path in sorted(root.rglob('*')):
            checksum.update(str(path.relative_to(root)).encode())
            checksum.update(str(path.lstat().st_mode & 0o777).encode())
            if path.is_symlink():
                checksum.update(b'L' + os.readlink(path).encode())
            elif path.is_file():
                checksum.update(b'F')
                with path.open('rb') as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        checksum.update(chunk)
            else:
                checksum.update(b'D')
        return checksum.digest()
    return signature(first) == signature(second)


def publish(installed: Path, libraries: Path, names: list[str], overlay: Path) -> None:
    for name in names:
        plan = json.loads((overlay / ('mv-' + name) / 'recipe/plan.json').read_text())
        for relative in plan['outputs']:
            source = installed / 'share/manivault' / relative
            destination = libraries / relative
            if not source.is_dir():
                raise RuntimeError(f'vcpkg did not provide {relative}')
            if same_tree(source, destination):
                print(f'vcpkg: {relative} is already prepared', flush=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Keep source checkouts and unrelated files; update only install prefixes.
            staging = destination.with_name(destination.name + '.vcpkg-' + uuid.uuid4().hex[:8])
            shutil.copytree(source, staging, symlinks=True)
            backup = None
            if destination.exists() or destination.is_symlink():
                backup = libraries / '.vcpkg/previous' / uuid.uuid4().hex / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                destination.rename(backup)
            try:
                staging.rename(destination)
            except OSError:
                if backup is not None:
                    backup.rename(destination)
                raise
            print(f'vcpkg: prepared {relative}', flush=True)
        # HDILib's existing CMake invocation uses this historical fmt prefix.
        if name == 'fmt':
            alias = libraries / 'fmt/install_universal'
            target = libraries / plan['outputs'][0]
            if alias.is_symlink() and alias.resolve() == target.resolve():
                continue
            alias.parent.mkdir(parents=True, exist_ok=True)
            if alias.exists() or alias.is_symlink():
                backup = libraries / '.vcpkg/previous' / uuid.uuid4().hex / 'fmt/install_universal'
                backup.parent.mkdir(parents=True, exist_ok=True)
                alias.rename(backup)
            alias.symlink_to(os.path.relpath(target, alias.parent), target_is_directory=True)


def remove_installed(libraries: Path, name: str) -> bool:
    """Remove the active vcpkg package as well as the separately published SDK."""
    if name in EXTERNAL:
        return False
    installed = libraries / '.vcpkg/installed'
    records = sorted((installed / 'vcpkg/info').glob('mv-' + name + '_*.list'))
    metadata = libraries / '.vcpkg/manifest/vcpkg.json'
    if not records and not metadata.is_file():
        return False
    (libraries / '.vcpkg').mkdir(parents=True, exist_ok=True)
    with (libraries / '.vcpkg/backend.lock').open('a+') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another package operation is active. Wait for it to finish.') from None
        binary = libraries / '.tools/vcpkg' / ('vcpkg.exe' if os.name == 'nt' else 'vcpkg')
        if records and not binary.is_file():
            raise RuntimeError('The package manager is missing; restore vcpkg before uninstalling its packages.')
        for triplet in sorted({record.stem.rsplit('_', 1)[-1] for record in records}):
            run([binary, 'remove', 'mv-' + name + ':' + triplet, '--classic',
                 '--x-install-root=' + str(installed),
                 '--overlay-triplets=' + str(libraries / '.vcpkg/triplets')])
            staging = binary.parent / 'packages' / ('mv-' + name + '_' + triplet)
            if staging.is_symlink():
                staging.unlink()
            elif staging.is_dir():
                shutil.rmtree(staging)
        if metadata.is_file():
            from installer_runtime.common.database import _write_json
            manifest = json.loads(metadata.read_text())
            manifest['dependencies'] = [value for value in manifest.get('dependencies', [])
                if (value if isinstance(value, str) else value.get('name')) != 'mv-' + name]
            _write_json(metadata, manifest)
    return bool(records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name')
    parser.add_argument('--names', help='Space or comma separated registered libraries to prepare in one vcpkg invocation')
    parser.add_argument('--force', action='store_true', help='Rebuild instead of restoring a cached package')
    parser.add_argument('--manifest', type=Path, default=ROOT / 'installer_database/dependencies.json')
    parser.add_argument('--qt-version', default=os.environ.get('QT_VERSION', '6.10.3'))
    args = parser.parse_args()
    names = (args.names or args.name or '').replace(',', ' ').split()
    if not names:
        parser.error('provide --name or --names')
    if len(set(names)) != len(names):
        raise ValueError('Dependency names must be unique in a batch.')
    libraries = Path(os.environ.get('LIBRARIES_ROOT', ROOT / 'libraries')).resolve()
    (libraries / '.vcpkg').mkdir(parents=True, exist_ok=True)
    lock = (libraries / '.vcpkg/backend.lock').open('a+')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError('Another dependency preparation is running; wait for it to finish and retry.')
    entries = manifest_data(args.manifest)['dependencies']
    if set(names) & EXTERNAL:
        raise ValueError('HDILib continues to use its existing build script')
    unknown = set(names) - {entry['name'] for entry in entries}
    if unknown:
        raise ValueError('Unknown dependency: ' + ', '.join(sorted(unknown)))
    qt_entry = next((entry for entry in entries if entry['name'] == 'qt'), None)
    if qt_entry:
        args.qt_version = qt_entry['version']
    selected = list(dict.fromkeys(name for requested_name in names for name in dependency_order(requested_name, entries)))
    qt_system = inspect_system_install(qt_entry, 'macos', ['x86_64', 'arm64']) if qt_entry else {'compatible': False}
    if qt_system['compatible']:
        selected = [name for name in selected if name != 'qt']
    overlay = prepare_ports(ROOT, libraries, entries, args.qt_version)
    binary = bootstrap(libraries)
    architecture = 'arm64' if os.uname().machine == 'arm64' else 'x64'
    triplet = 'mv-universal-' + architecture + '-osx'
    triplets = libraries / '.vcpkg/triplets'
    triplets.mkdir(parents=True, exist_ok=True)
    (triplets / (triplet + '.cmake')).write_text(
        'set(VCPKG_TARGET_ARCHITECTURE ' + architecture + ')\n'
        'set(VCPKG_CMAKE_SYSTEM_NAME Darwin)\n'
        'set(VCPKG_CRT_LINKAGE dynamic)\n'
        'set(VCPKG_LIBRARY_LINKAGE dynamic)\n'
        'set(VCPKG_BUILD_TYPE release)\n'
        '# Recipes already set relocatable install names; retain Qt frameworks.\n'
        'set(VCPKG_FIXUP_MACHO_RPATH OFF)\n')
    installed = libraries / '.vcpkg/installed'
    manifest_root = libraries / '.vcpkg/manifest'
    manifest_root.mkdir(parents=True, exist_ok=True)
    manifest_file = manifest_root / 'vcpkg.json'
    requested = set(json.loads(manifest_file.read_text()).get('dependencies', [])) if manifest_file.exists() else set()
    available = {'mv-' + entry['name'] for entry in entries if entry['name'] not in EXTERNAL}
    requested = (requested & available) | {'mv-' + name for name in names}
    if qt_system['compatible']:
        requested.discard('mv-qt')
    manifest_file.write_text(json.dumps({'name': 'manivault-dependencies', 'version-string': '1',
                                        'dependencies': sorted(requested)}, indent=2) + '\n')
    cache = libraries / '.vcpkg/binary-cache'
    cache.mkdir(parents=True, exist_ok=True)
    total_jobs = int(os.environ.get('BUILD_JOBS') or os.environ.get('CMAKE_BUILD_PARALLEL_LEVEL') or automatic_jobs())
    requested_port_jobs = int(os.environ.get('VCPKG_PORT_JOBS') or 0)
    port_jobs, compiler_jobs = vcpkg_parallelism(total_jobs, requested_port_jobs)
    env = dict(os.environ, VCPKG_DISABLE_METRICS='1', VCPKG_MAX_CONCURRENCY=str(port_jobs),
               BUILD_JOBS=str(compiler_jobs), CMAKE_BUILD_PARALLEL_LEVEL=str(compiler_jobs))
    env = macos_compiler_environment(env)
    env.pop('VCPKG_FEATURE_FLAGS', None)
    if args.force:
        env['MANIVAULT_VCPKG_FORCE'] = '1'
    else:
        env.pop('MANIVAULT_VCPKG_FORCE', None)
    env.setdefault('VCPKG_BINARY_SOURCES', f'clear;files,{cache},readwrite')
    if args.force:
        for name in names:
            run([binary, 'remove', f'mv-{name}:{triplet}', '--classic', '--recurse',
                 '--x-install-root=' + str(installed), '--overlay-triplets=' + str(triplets)], env=env)
    try:
        run([binary, 'install', *(['--no-binarycaching'] if args.force else []), '--triplet=' + triplet, '--x-manifest-root=' + str(manifest_root),
             '--overlay-ports=' + str(overlay), '--overlay-triplets=' + str(triplets),
             '--x-install-root=' + str(installed)], env=env)
    except subprocess.CalledProcessError:
        # Surface compiler-probe and recipe logs; without these vcpkg's final
        # error hides the CMake line that actually explains the platform failure.
        buildtrees = binary.parent / 'buildtrees'
        candidates = list((buildtrees / 'detect_compiler').rglob('*.log'))
        candidates += list((buildtrees / 'detect_compiler').rglob('CMakeConfigureLog.yaml'))
        candidates += list(buildtrees.glob('mv-*/**/CMakeConfigureLog.yaml'))
        candidates += list(buildtrees.glob('mv-*/**/config-*-CMakeConfigureLog.yaml.log'))
        candidates += list(buildtrees.glob('mv-*/universal-build-out.log'))
        candidates += list(buildtrees.glob('mv-*/universal-build-err.log'))
        for log in sorted(set(candidates), key=lambda path: path.stat().st_mtime)[-6:]:
            if log.is_file():
                print('\n' + str(log) + ':', file=sys.stderr)
                print('\n'.join(log.read_text(errors='replace').splitlines()[-100:]), file=sys.stderr)
        raise
    publish(installed / triplet, libraries, selected, overlay)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f'vcpkg dependency preparation failed: {exc}', file=sys.stderr)
        raise SystemExit(1)
