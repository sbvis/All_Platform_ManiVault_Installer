#!/usr/bin/env python3
"""Native Windows/Linux dependency, CMake, and packaging backend."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts/common/dependencies'))
from installer_runtime.common.platform import host, architecture, target_architecture  # noqa: E402
from installer_runtime.common.performance import automatic_jobs, vcpkg_parallelism  # noqa: E402
from installer_runtime.common.dependency_config import manifest_data, identity  # noqa: E402
from vcpkg_backend import bootstrap, dependency_order  # noqa: E402
from scripts.common.filesystem import remove_tree  # noqa: E402
from installer_runtime.common.system_install import inspect_system_install  # noqa: E402
from scripts.common.operation_lock import dependency_operation  # noqa: E402
from scripts.platforms.windows.packaging import WindowsPackaging  # noqa: E402
from scripts.platforms.linux.packaging import LinuxPackaging  # noqa: E402

PORTS = {'openssl': ['openssl'], 'lz4': ['lz4'], 'flann': ['flann'], 'hdf5-zlib': ['hdf5', 'zlib'],
         'fmt': ['fmt'], 'glfw': ['glfw3'], 'qads': ['qt-advanced-docking-system'],
         'kompute': ['kompute'], 'cups': ['cups'], 'libpng': ['libpng'], 'imagemagick': ['imagemagick'],
         'qt': ['qtbase', 'qt5compat', 'qtdeclarative', 'qtmultimedia', 'qtpositioning',
                'qtserialport', 'qtsvg', 'qttools', 'qtwebchannel', 'qtwebengine']}
# Kept as a compatibility alias for scripts that inspect the original constant.
QT_PORTS = PORTS['qt']
QT_EXTRA_MODULES_ENV = 'QT_EXTRA_MODULES'


def resolve(value: str, default: Path) -> Path:
    path = Path(value).expanduser() if value else default
    return path if path.is_absolute() else ROOT / path


def cmake_path(value: str | Path) -> str:
    """Use CMake-safe separators for paths embedded in cache strings/scripts."""
    return str(value).replace('\\', '/')


def rename_staged_executable(source: Path, target: Path) -> Path:
    """Rename one staged app binary, including case-only changes on Windows."""
    if source.name == target.name:
        return target
    if source.name.casefold() == target.name.casefold():
        temporary = source.with_name(source.name + ".rename-tmp")
        if temporary.exists():
            raise RuntimeError(f"Cannot rename the executable; temporary path already exists: {temporary.name}")
        source.rename(temporary)
        temporary.rename(target)
    else:
        if target.exists():
            raise RuntimeError(f"Cannot rename the executable; target already exists: {target.name}")
        source.rename(target)
    return target


def stage_jupyter_python_runtime(stage: Path, python_root: Path | None = None) -> list[Path]:
    """Bundle the matching CPython DLL required to load Windows Jupyter plugins."""
    versions = sorted({
        match.group(1)
        for plugin in stage.rglob("JupyterPlugin*.dll")
        if (match := re.fullmatch(r"JupyterPlugin(\d{2,3})(?:[_-].*)?\.dll", plugin.name, re.IGNORECASE))
    })
    if not versions:
        return []

    runtime_root = Path(python_root or sys.base_prefix)
    staged = []
    for digits in versions:
        dll_name = f"python{digits}.dll"
        source = runtime_root / dll_name
        if not source.is_file():
            raise RuntimeError(
                f"The packaged JupyterPlugin{digits} requires {dll_name}, but it was not found beside the "
                f"build Python runtime ({source}). Build and package with the same Python {digits[0]}.{digits[1:]} runtime."
            )
        destination = stage / dll_name
        if source.resolve() != destination.resolve():
            shutil.copy2(source, destination)

        license_source = runtime_root / "LICENSE.txt"
        if not license_source.is_file():
            raise RuntimeError(f"Cannot package {dll_name}: its Python runtime license is missing at {license_source}.")
        version = f"{digits[0]}.{digits[1:]}"
        license_destination = stage / "licenses" / f"Python-{version}" / "LICENSE.txt"
        license_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(license_source, license_destination)
        staged.append(destination)
    return staged


def removable_packages(installed: Path, triplet: str, ports: list[str]):
    """Keep secondary packages still required by unrelated installed packages."""
    from email.parser import Parser
    status = installed / 'vcpkg/status'
    graph = {}
    if status.is_file():
        for paragraph in status.read_text().split('\n\n'):
            row = Parser().parsestr(paragraph)
            if row.get('Architecture') != triplet or row.get('Status') != 'install ok installed':
                continue
            dependencies = {part.strip().split()[0].split(':')[0] for part in row.get('Depends', '').split(',') if part.strip()}
            graph[row.get('Package', '')] = dependencies
    selected, keep = set(ports), set()
    while True:
        needed = set().union(*(dependencies for package, dependencies in graph.items() if package not in selected or package in keep)) if graph else set()
        updated = keep | selected.intersection(needed)
        if updated == keep:
            break
        keep = updated
    users = {port: sorted(package for package, dependencies in graph.items() if port in dependencies and (package not in selected or package in keep)) for port in keep}
    return [port for port in ports if port not in keep], users


def installed_ports(installed: Path, triplet: str, ports: list[str]) -> list[str]:
    from email.parser import Parser
    status = installed / 'vcpkg/status'
    if not status.is_file():
        return []
    result = []
    for paragraph in status.read_text().split('\n\n'):
        row = Parser().parsestr(paragraph)
        name = row.get('Package', '')
        if (name in ports and row.get('Architecture') == triplet
                and row.get('Status') == 'install ok installed'):
            result.append(name)
    return result


def selected_entries(entries: list[dict], selected: str = '', system: str | None = None) -> list[dict]:
    platform = system or host()
    entries = [entry for entry in entries if not entry.get('platforms') or platform in entry['platforms']]
    names = selected.replace(',', ' ').split() if selected else [e['name'] for e in entries if e.get('enabled', True)]
    ordered = []
    by_name = {entry['name']: entry for entry in entries}
    for name in names:
        for prerequisite in dependency_order(name, entries):
            if prerequisite not in ordered:
                ordered.append(prerequisite)
        if name == 'hdilib-vulkan' and name not in ordered:
            ordered.append(name)
    return [by_name[name] for name in ordered]


def pinned_source_commit(entry: dict) -> str:
    source = (entry.get('recipe') or {}).get('source') or {}
    commit = str(source.get('commit', ''))
    if not re.fullmatch(r'[a-fA-F0-9]{40}', commit):
        raise ValueError(f"{entry['name']} needs its exact 40-character source commit in Recipe JSON.")
    return commit.lower()


def pinned_source_ref(entry: dict) -> str:
    source = (entry.get('recipe') or {}).get('source') or {}
    ref = str(source.get('ref', ''))
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]*', ref):
        raise ValueError(f"{entry['name']} needs its release tag in Recipe JSON.")
    return ref


def native_manifest(entries: list[dict], system: str, qt_version: str, baseline: str,
                    architecture_name: str | None = None) -> dict:
    entries = [entry for entry in entries if not entry.get('platforms') or system in entry['platforms']]
    target_arch = architecture_name or target_architecture(system)
    system_installs = {entry['name']: inspect_system_install(entry, system, [target_arch])
                       for entry in entries if (entry.get('recipe') or {}).get('system', {}).get('enabled')}
    mapped = {name for name, result in system_installs.items() if result['compatible']}
    # Qt is installed from prebuilt archives on native Windows/Linux, like the
    # existing macOS path; it does not enter the vcpkg source-build graph.
    qt_entry = next((entry for entry in entries if entry['name'] == 'qt'), {})
    extras = str((qt_entry.get('recipe') or {}).get('extra_modules') or os.environ.get(QT_EXTRA_MODULES_ENV, ''))
    extra_modules = extras.replace(',', ' ').split()
    if any(not re.fullmatch(r'qt[a-z0-9]+', name) for name in extra_modules):
        raise ValueError('QT_EXTRA_MODULES must contain Qt module names such as qtcharts or qtgraphs.')
    qt_ports = []
    dependencies = []
    host_specs = []
    for entry in entries:
        name = entry['name']
        if name in {'openmp', 'hdilib-vulkan'} or (name == 'cups' and system == 'windows'):
            continue
        if name not in PORTS:
            raise ValueError(f'{name} needs a native vcpkg port mapping before it can build on {system}.')
        if name in mapped:
            continue
        dependencies.extend(qt_ports if name == 'qt' else PORTS[name])
    # HDILib compiles its Vulkan shaders while it is being configured. The
    # validator must run on the build host (especially for Windows ARM64
    # cross-builds), so install glslang's executable for the host triplet too.
    if any(entry['name'] == 'hdilib-vulkan' for entry in entries):
        host_specs.append({'name': 'glslang', 'host': True, 'features': ['tools']})
    specs = []
    for name in sorted(set(dependencies)):
        if name == 'hdf5':
            specs.append({'name': name, 'default-features': False, 'features': ['cpp', 'zlib']})
        else:
            specs.append(name)
    overrides = []
    for entry in entries:
        pin = entry['version'].split()[0].lstrip('v')
        names = {'openssl': 'openssl', 'lz4': 'lz4', 'glfw': 'glfw3', 'libpng': 'libpng', 'imagemagick': 'imagemagick'}
        if entry['name'] in names:
            overrides.append({'name': names[entry['name']], 'version': pin})
        if entry['name'] == 'hdf5-zlib':
            match = re.fullmatch(r'HDF5 (\S+) / zlib (\S+)', entry['version'])
            if not match:
                raise ValueError('HDF5/zlib versions must be explicitly pinned.')
            overrides += [{'name': 'hdf5', 'version': match[1]}, {'name': 'zlib', 'version': match[2]}]
    return {'name': 'manivault-native', 'version-string': '1', 'builtin-baseline': baseline,
            'dependencies': specs + host_specs, 'overrides': overrides}


def native_triplet(system: str, architecture_name: str | None = None) -> str:
    return 'mv-native-' + (architecture_name or target_architecture(system)) + '-' + system


def native_host_triplet(system: str, architecture_name: str | None = None) -> str:
    return 'mv-host-' + (architecture_name or target_architecture(system)) + '-' + system


class Backend(WindowsPackaging, LinuxPackaging):
    def __init__(self, context: dict, system: str | None = None, dry_run: bool = False,
                 architecture_name: str | None = None, allow_unselected_architecture: bool = False):
        self.root = ROOT
        self.context, self.system, self.dry_run = context, system or host(), dry_run
        self.project = context['project']
        self.profile = context.get('profile') or self.project.get('Profile ID', 'workspace')
        self.configuration = self.project.get('Build type') or 'Release'
        architecture_field = {'windows': 'Windows architectures', 'linux': 'Linux architectures'}.get(self.system)
        default_architectures = 'x64' if self.system == 'windows' else 'x64;arm64'
        selected_architectures = [value.strip() for value in (self.project.get(architecture_field) or default_architectures).split(';') if value.strip()] if architecture_field else []
        native_arch = target_architecture(self.system)
        self.arch = architecture_name or (selected_architectures[0] if self.system == 'windows' and len(selected_architectures) == 1 else native_arch)
        if architecture_field and self.arch not in selected_architectures and not allow_unselected_architecture:
            raise ValueError(f'Include this computer\'s {native_arch} architecture in {architecture_field} to build on it.')
        if self.system == 'linux' and self.arch != native_arch:
            raise ValueError('Linux targets must be built on a matching native architecture. Use a matching x64 or ARM64 Linux computer.')
        self.tag = self.system + '-' + self.arch
        self.build = resolve(self.project.get('Build root', ''), ROOT / 'builds' / self.profile) / self.tag
        self.install = resolve(self.project.get('Install directory', ''), ROOT / 'builds' / self.profile / 'install') / self.tag
        self.source = resolve(self.project.get('Source root', ''), ROOT / 'sources' / self.profile)
        self.output = resolve(self.project.get('DMG output directory', ''), ROOT / 'application')
        self.state = ROOT / 'libraries/native' / self.tag
        self.triplet = native_triplet(self.system, self.arch)
        self.host_arch = architecture()
        self.host_triplet = native_host_triplet(self.system, self.host_arch)
        self.prefix = self.state / 'installed' / self.triplet
        self.host_prefix = self.state / 'installed' / self.host_triplet
        self.system_prefixes = {str(name): Path(value) for name, value in context.get('system_prefixes', {}).items()}
        if not self.system_prefixes:
            try: self.system_prefixes = {str(name): Path(value) for name, value in json.loads(os.environ.get('MANIVAULT_SYSTEM_PREFIXES', '{}')).items()}
            except (TypeError, ValueError): self.system_prefixes = {}
        self.qt_version = str(self.project.get('Qt version', '6.10.3'))
        from scripts.common.dependencies.qt_binary import kit_path
        self.qt_prefix = self.system_prefixes.get('qt', kit_path(ROOT / 'libraries', self.system, self.arch, self.qt_version))
        self.hdi = self.state / 'hdilib'
        self.env = os.environ.copy()
        parallel_jobs = self.env.get('BUILD_JOBS') or self.env.get('CMAKE_BUILD_PARALLEL_LEVEL') or str(automatic_jobs())
        self.env['BUILD_JOBS'] = parallel_jobs
        self.env['CMAKE_BUILD_PARALLEL_LEVEL'] = parallel_jobs
        port_jobs, compiler_jobs = vcpkg_parallelism(
            int(parallel_jobs), int(self.env.get('VCPKG_PORT_JOBS') or 0))
        self.vcpkg_port_jobs = port_jobs
        self.vcpkg_compiler_jobs = compiler_jobs
        self.env['VCPKG_MAX_CONCURRENCY'] = str(port_jobs)
        self.env['Qt6_DIR'] = cmake_path(self.qt_prefix / 'lib/cmake/Qt6')
        self.env['CMAKE_PREFIX_PATH'] = os.pathsep.join([cmake_path(self.qt_prefix), self.env.get('CMAKE_PREFIX_PATH', '')]).rstrip(os.pathsep)
        shader_tool_paths = [self.host_prefix / 'tools/glslang', self.prefix / 'tools/glslang']
        vulkan_sdk = Path(self.env['VULKAN_SDK']) / 'Bin' if self.env.get('VULKAN_SDK') else None
        path_entries = [self.qt_prefix / 'bin', self.prefix / 'bin', self.prefix / 'tools/Qt6/bin',
                        *(path for path in shader_tool_paths if path.is_dir())]
        if vulkan_sdk and vulkan_sdk.is_dir(): path_entries.insert(0, vulkan_sdk)
        self.env['PATH'] = os.pathsep.join([*(str(path) for path in path_entries), self.env.get('PATH', '')])

    def vcpkg_environment(self) -> dict:
        environment = self.env.copy()
        environment['VCPKG_MAX_CONCURRENCY'] = str(self.vcpkg_port_jobs)
        environment['BUILD_JOBS'] = str(self.vcpkg_compiler_jobs)
        environment['CMAKE_BUILD_PARALLEL_LEVEL'] = str(self.vcpkg_compiler_jobs)
        return environment

    def resolve(self, value, default):
        path = Path(value).expanduser() if value else default
        return path if path.is_absolute() else self.root / path

    def run(self, command: list, cwd: Path | None = None, env: dict | None = None):
        print(('Would run: ' if self.dry_run else 'Running: ') + subprocess.list2cmdline([str(x) for x in command]), flush=True)
        if not self.dry_run:
            subprocess.run([str(x) for x in command], cwd=cwd or ROOT, env=env or self.env, check=True)

    def check(self) -> int:
        missing = [name for name in ['git', 'cmake'] if not shutil.which(name)]
        if self.system != 'windows' and not shutil.which('ninja'):
            missing.append('ninja')
        if self.system == 'windows':
            from scripts.platforms.windows.toolchain import generator, nsis
            try:
                from scripts.platforms.windows.toolchain import require_target_compiler
                require_target_compiler(self.arch)
                generator(self.arch, force_visual_studio=self.arch != architecture(), environment=self.env)
                nsis()
            except RuntimeError as exc:
                missing.append(str(exc))
        elif self.system == 'linux':
            if not shutil.which('c++'):
                missing.append('C++ compiler (GCC or Clang)')
            baseline_field = 'Minimum Linux ARM64' if self.arch == 'arm64' else 'Minimum Linux x64'
            default_baseline = 'ubuntu-24.04' if self.arch == 'arm64' else 'ubuntu-22.04'
            target_baseline = self.project.get(baseline_field) or self.project.get('Minimum Linux') or default_baseline
            target_glibc = {'ubuntu-22.04': (2, 35), 'ubuntu-24.04': (2, 39)}[target_baseline]
            try:
                libc = os.confstr('CS_GNU_LIBC_VERSION').split()[1]
                current_glibc = tuple(int(part) for part in libc.split('.')[:2])
                if current_glibc > target_glibc:
                    missing.append(f'build on Ubuntu {target_baseline.removeprefix("ubuntu-")} or select a newer Linux baseline (host glibc is {libc})')
            except (AttributeError, OSError, IndexError, ValueError):
                missing.append('a glibc-based Linux host is required for the selected AppImage targets')
        elif not shutil.which('c++'):
            missing.append('C++ compiler (GCC or Clang)')
        if missing:
            raise RuntimeError('Install the native build tools, then retry: ' + ', '.join(missing))
        print(f'Native {self.system} build tools are ready.', flush=True)
        return 0

    def entries(self, manifest: Path, selected: str = ''):
        return selected_entries(manifest_data(manifest)['dependencies'], selected, self.system)

    @dependency_operation
    def dependencies(self, manifest: Path, mode: str, selected: str = '', resolve_only: bool = False):
        from vcpkg_backend import BASELINE
        all_entries = manifest_data(manifest)['dependencies']
        requested_file = self.state / 'requests.json'
        previous = json.loads(requested_file.read_text()) if requested_file.exists() else []
        available = {entry['name'] for entry in all_entries}
        requested = sorted(({e['name'] for e in self.entries(manifest, selected)} | set(previous)) & available)
        entries = selected_entries(all_entries, ' '.join(requested), self.system)
        qt = next((entry for entry in entries if entry['name'] == 'qt'), None)
        if qt:
            self.qt_version = str(qt['version'])
            from scripts.common.dependencies.qt_binary import kit_path, install_qt
            if 'qt' in self.system_prefixes:
                self.qt_prefix = self.system_prefixes['qt']
            else:
                self.qt_prefix = kit_path(ROOT / 'libraries', self.system, self.arch, self.qt_version)
        wanted = native_manifest(entries, self.system, qt['version'] if qt else self.project.get('Qt version', '6.10.3'), BASELINE, self.arch)
        if self.dry_run:
            print(json.dumps(wanted, indent=2))
            for entry in entries: print(f'Prepare {entry["name"]} {entry["version"]}')
            return
        if mode == 'skip':
            missing = [e['name'] for e in entries if not installed_entry(e, manifest_data(manifest)['dependencies'], ROOT, self.system, self.arch)]
            if (self.system == 'windows' and self.arch == 'arm64'
                    and any(entry['name'] in {'qt', 'qads'} for entry in entries)):
                from scripts.common.dependencies.qt_binary import qt_host_tools_ready
                if not qt_host_tools_ready(ROOT / 'libraries', self.qt_version):
                    missing.append('Qt x64 host tools required for ARM64 dependency builds and packaging')
            if missing: raise RuntimeError('Prepare dependencies first: ' + ', '.join(missing))
            return
        self.check()
        if qt and 'qt' not in self.system_prefixes:
            qt_extra = ((qt.get('recipe') or {}).get('extra_modules') or self.env.get(QT_EXTRA_MODULES_ENV, ''))
            self.qt_prefix = install_qt(ROOT / 'libraries', self.system, self.arch, self.qt_version, qt_extra, mode)
            self.env['Qt6_DIR'] = cmake_path(self.qt_prefix / 'lib/cmake/Qt6')
            self.env['CMAKE_PREFIX_PATH'] = os.pathsep.join([cmake_path(self.qt_prefix), self.env.get('CMAKE_PREFIX_PATH', '')]).rstrip(os.pathsep)
            self.env['PATH'] = os.pathsep.join([str(self.qt_prefix / 'bin'), self.env.get('PATH', '')])
        if (self.system == 'windows' and self.arch == 'arm64'
                and any(entry['name'] in {'qt', 'qads'} for entry in entries)):
            from scripts.common.dependencies.qt_binary import install_qt_host_tools
            host_qt = install_qt_host_tools(ROOT / 'libraries', self.qt_version)
            self.env['QT_HOST_PATH'] = cmake_path(host_qt)
        binary = bootstrap(ROOT / 'libraries')
        if self.system == 'windows': binary = binary.with_suffix('.exe')
        shallow = subprocess.check_output(['git', '-C', str(binary.parent), 'rev-parse', '--is-shallow-repository'], text=True).strip()
        if shallow == 'true': self.run(['git', '-C', binary.parent, 'fetch', '--unshallow', 'origin'])
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / 'vcpkg.json').write_text(json.dumps(wanted, indent=2) + '\n')
        # Select the latest packaging revision of each explicitly pinned release.
        for override in wanted['overrides']:
            history = binary.parent / 'versions' / (override['name'][0] + '-') / (override['name'] + '.json')
            if history.is_file():
                revisions = [record.get('port-version', 0) for record in json.loads(history.read_text())['versions']
                    if override['version'] in [record.get(key) for key in ('version', 'version-semver', 'version-string', 'version-date')]]
                if not revisions: raise ValueError('Pinned version unavailable in vcpkg: ' + override['name'] + ' ' + override['version'])
                override['port-version'] = max(revisions)
        (self.state / 'vcpkg.json').write_text(json.dumps(wanted, indent=2) + '\n')
        overlays = self.prepare_overlays(binary.parent, entries)
        self.env.setdefault('VCPKG_BINARY_SOURCES', 'clear;files,' + str(self.state / 'binary-cache') + ',readwrite')
        (self.state / 'binary-cache').mkdir(exist_ok=True)
        triplets = self.state / 'triplets'
        triplets.mkdir(exist_ok=True)
        static = sorted({port for entry in entries if entry.get('linkage') == 'static' for port in PORTS.get(entry['name'], [])})
        triplet_text = ('set(VCPKG_TARGET_ARCHITECTURE ' + self.arch + ')\n'
            'set(VCPKG_CRT_LINKAGE dynamic)\n'
            'set(VCPKG_LIBRARY_LINKAGE dynamic)\n'
            'set(VCPKG_CMAKE_CONFIGURE_OPTIONS -DCMAKE_POSITION_INDEPENDENT_CODE=ON)\n'
            'set(VCPKG_BUILD_TYPE release)\n'
            '# Make the chosen compiler budget visible inside ports without including it in package ABI hashes.\n'
            'set(VCPKG_ENV_PASSTHROUGH_UNTRACKED BUILD_JOBS)\n')
        if self.system == 'linux': triplet_text += 'set(VCPKG_CMAKE_SYSTEM_NAME Linux)\n'
        if static:
            triplet_text += 'if(' + ' OR '.join('PORT STREQUAL "' + port + '"' for port in static) + ')\n set(VCPKG_LIBRARY_LINKAGE static)\nendif()\n'
        (triplets / (self.triplet + '.cmake')).write_text(triplet_text)
        host_triplet_text = ('set(VCPKG_TARGET_ARCHITECTURE ' + self.host_arch + ')\n'
            'set(VCPKG_CRT_LINKAGE dynamic)\n'
            'set(VCPKG_LIBRARY_LINKAGE dynamic)\n'
            'set(VCPKG_CMAKE_CONFIGURE_OPTIONS -DCMAKE_POSITION_INDEPENDENT_CODE=ON)\n'
            'set(VCPKG_BUILD_TYPE release)\n'
            '# Host tools use the same explicit compiler budget as target libraries.\n'
            'set(VCPKG_ENV_PASSTHROUGH_UNTRACKED BUILD_JOBS)\n')
        if self.system == 'linux': host_triplet_text += 'set(VCPKG_CMAKE_SYSTEM_NAME Linux)\n'
        (triplets / (self.host_triplet + '.cmake')).write_text(host_triplet_text)
        command = [binary, 'install', '--triplet=' + self.triplet, '--x-manifest-root=' + str(self.state),
                   '--host-triplet=' + self.host_triplet, '--x-install-root=' + str(self.state / 'installed'),
                   '--overlay-ports=' + str(overlays), '--overlay-triplets=' + str(triplets)]
        if resolve_only:
            self.run([*command, '--dry-run'])
            return
        if mode == 'always':
            self.run([binary, 'remove', '--classic', '--recurse', '--x-install-root=' + str(self.state / 'installed'), '--overlay-triplets=' + str(self.state / 'triplets'),
                      *[str(x['name'] if isinstance(x, dict) else x) + ':' + triplet
                        for triplet in {self.triplet, self.host_triplet} for x in wanted['dependencies']]])
            command.append('--no-binarycaching')
        if self.system == 'windows':
            from scripts.platforms.windows.workspace import short_build_paths
            with short_build_paths(self.state) as paths:
                self.run([*command, *paths], env=self.vcpkg_environment())
        else:
            manifest_hash = hashlib.sha256((self.state / 'vcpkg.json').read_bytes()).hexdigest()[:16]
            buildtrees = self.state / 'buildtrees' / manifest_hash
            buildtrees.mkdir(parents=True, exist_ok=True)
            self.run([*command, '--x-buildtrees-root=' + str(buildtrees)], env=self.vcpkg_environment())
        if any(e['name'] == 'hdilib-vulkan' and (mode == 'always' or not installed_entry(e, all_entries, ROOT, self.system, self.arch)) for e in entries):
            self.build_hdilib(entries)
        # Save checkout-relative verification locations; copies of this repo never inherit readiness.
        all_entries = manifest_data(manifest)['dependencies']
        receipt_file = self.state / 'prepared.json'
        saved = json.loads(receipt_file.read_text()) if receipt_file.exists() else {}
        for entry in entries:
            saved[entry['name']] = {'identity': identity(entry, all_entries), 'version': entry['version'],
                                    'qt_version': self.project.get('Qt version', '6.10.3'),
                                    'library_build_type': 'Release'}
        from installer_runtime.common.database import _write_json
        _write_json(receipt_file, saved)
        _write_json(requested_file, requested)

    def prepare_overlays(self, vcpkg: Path, entries: list[dict]) -> Path:
        overlays = self.state / 'ports'
        overlays.mkdir(parents=True, exist_ok=True)
        by_name = {e['name']: e for e in entries}
        # Vulkan Loader's optional MSVC ARM64 MASM path fails while emitting
        # asm_offset.asm. Use its upstream-supported C fallback for this target.
        if self.system == 'windows' and self.arch == 'arm64':
            from scripts.platforms.windows.patches.prepare_vulkan_loader_overlay import prepare_overlay
            prepare_overlay(vcpkg / 'ports/vulkan-loader', overlays / 'vulkan-loader')
        # The pinned SPIRV-Tools port disables warnings-as-errors, but its
        # MSVC CMake branch unconditionally adds /WX. Honor the port option.
        if self.system == 'windows' and (vcpkg / 'ports/spirv-tools').is_dir():
            destination = overlays / 'spirv-tools'
            shutil.copytree(vcpkg / 'ports/spirv-tools', destination, dirs_exist_ok=True)
            patch_script = ROOT / 'scripts/platforms/windows/patches/patch_spirv_tools_werror.py'
            shutil.copy2(patch_script, destination / patch_script.name)
            portfile = destination / 'portfile.cmake'
            text = portfile.read_text()
            needle = 'vcpkg_find_acquire_program(PYTHON3)\n'
            if needle not in text:
                raise RuntimeError('The pinned SPIRV-Tools port no longer has the expected Python setup.')
            command = '''vcpkg_execute_required_process(
    COMMAND "${PYTHON3}" "${CMAKE_CURRENT_LIST_DIR}/patch_spirv_tools_werror.py" "${SOURCE_PATH}/CMakeLists.txt"
    WORKING_DIRECTORY "${CURRENT_BUILDTREES_DIR}"
    LOGNAME patch-spirv-tools-werror
)
'''
            portfile.write_text(text.replace(needle, needle + command, 1))
        if 'flann' in by_name:
            destination = overlays / 'flann'
            shutil.copytree(vcpkg / 'ports/flann', destination, dirs_exist_ok=True)
            text = (destination / 'portfile.cmake').read_text()
            match = re.search(r'\(([0-9a-f]{40})\)', by_name['flann']['version'])
            if not match: raise ValueError('FLANN requires its exact source commit.')
            text = re.sub(r'vcpkg_from_github\(.*?\n\)',
                'vcpkg_from_git(OUT_SOURCE_PATH SOURCE_PATH\n URL https://github.com/flann-lib/flann.git\n REF ' + match[1] + '\n PATCHES fix-dependency-hdf5.patch fix-dep-lz4.patch\n)', text, count=1, flags=re.S)
            metadata = json.loads((destination / 'vcpkg.json').read_text())
            metadata.pop('version-date', None)
            metadata['version'] = by_name['flann']['version'].split()[0]
            (destination / 'vcpkg.json').write_text(json.dumps(metadata))
            (destination / 'portfile.cmake').write_text(text)
            # The pinned 1.9.2 source predates the registry patch's export-target hunk.
            patch_file = destination / 'fix-dep-lz4.patch'
            sections = patch_file.read_text().split('diff --git ')
            patch_file.write_text(''.join('diff --git ' + section for section in sections[1:3]))
        if 'fmt' in by_name:
            destination = overlays / 'fmt'; destination.mkdir(exist_ok=True)
            (destination / 'vcpkg.json').write_text(json.dumps({'name': 'fmt', 'version': by_name['fmt']['version'].split()[0],
                'dependencies': [{'name': 'vcpkg-cmake', 'host': True}, {'name': 'vcpkg-cmake-config', 'host': True}]}))
            commit = pinned_source_commit(by_name['fmt'])
            ref = pinned_source_ref(by_name['fmt'])
            (destination / 'portfile.cmake').write_text(f'vcpkg_from_git(OUT_SOURCE_PATH SOURCE_PATH URL https://github.com/fmtlib/fmt.git REF {commit} FETCH_REF {ref})\nvcpkg_cmake_configure(SOURCE_PATH "${{SOURCE_PATH}}" OPTIONS -DFMT_CMAKE_DIR=share/fmt -DFMT_TEST=OFF -DFMT_DOC=OFF)\nvcpkg_cmake_install()\nvcpkg_cmake_config_fixup()\nvcpkg_fixup_pkgconfig()\nfile(REMOVE_RECURSE "${{CURRENT_PACKAGES_DIR}}/debug/include" "${{CURRENT_PACKAGES_DIR}}/debug/share")\nvcpkg_install_copyright(FILE_LIST "${{SOURCE_PATH}}/LICENSE")\n')
        if 'qads' in by_name:
            destination = overlays / 'qt-advanced-docking-system'; destination.mkdir(exist_ok=True)
            qads_dependencies = [{'name': 'vcpkg-cmake', 'host': True}, {'name': 'vcpkg-cmake-config', 'host': True}]
            qads_version = str(by_name['qads']['version']) + '-qt' + self.qt_version
            (destination / 'vcpkg.json').write_text(json.dumps({'name': destination.name, 'version-string': qads_version,
                'dependencies': qads_dependencies}))
            shutil.copy2(ROOT / 'scripts/common/dependencies/patch_qt6_private_target.py', destination)
            commit = pinned_source_commit(by_name['qads'])
            ref = pinned_source_ref(by_name['qads'])
            qt_cmake_dir = (self.qt_prefix / 'lib/cmake/Qt6').as_posix()
            qt_prefix = self.qt_prefix.as_posix()
            qt_host_option = ''
            if self.system == 'windows' and self.arch == 'arm64':
                from scripts.common.dependencies.qt_binary import qt_host_tools_path
                qt_host_prefix = Path(self.env.get('QT_HOST_PATH') or
                    qt_host_tools_path(ROOT / 'libraries', self.qt_version))
                qt_host_cmake = (qt_host_prefix / 'lib/cmake').as_posix()
                qt_host_core_tools = (qt_host_prefix / 'lib/cmake/Qt6CoreTools').as_posix()
                qt_host_option = (f' -DQT_HOST_PATH="{qt_host_prefix.as_posix()}"'
                    f' -DQT_HOST_PATH_CMAKE_DIR="{qt_host_cmake}"'
                    f' -DQt6CoreTools_DIR="{qt_host_core_tools}"')
            (destination / 'portfile.cmake').write_text(f'''vcpkg_from_git(OUT_SOURCE_PATH SOURCE_PATH
 URL https://github.com/githubuser0xFFFF/Qt-Advanced-Docking-System.git
 REF {commit} FETCH_REF {ref})
vcpkg_find_acquire_program(PYTHON3)
vcpkg_execute_required_process(COMMAND "${{PYTHON3}}" "${{CMAKE_CURRENT_LIST_DIR}}/patch_qt6_private_target.py" "${{SOURCE_PATH}}/src/CMakeLists.txt"
 WORKING_DIRECTORY "${{SOURCE_PATH}}" LOGNAME qt-private-compatibility)
vcpkg_cmake_configure(SOURCE_PATH "${{SOURCE_PATH}}" OPTIONS -DBUILD_EXAMPLES=OFF -DQT_VERSION_MAJOR=6 -DBUILD_STATIC=OFF -DQt6_DIR="{qt_cmake_dir}" -DCMAKE_PREFIX_PATH="{qt_prefix}"{qt_host_option})
vcpkg_cmake_install()
vcpkg_cmake_config_fixup(PACKAGE_NAME qtadvanceddocking-qt6 CONFIG_PATH lib/cmake/qtadvanceddocking-qt6)
file(REMOVE_RECURSE "${{CURRENT_PACKAGES_DIR}}/debug/include")
vcpkg_install_copyright(FILE_LIST "${{SOURCE_PATH}}/LICENSE")
''')
        if 'kompute' in by_name:
            source = self.hdi_source(by_name.get('hdilib-vulkan', {'version': '2.0.1'}))
            shutil.copytree(source / 'vcpkg-overlays/kompute', overlays / 'kompute', dirs_exist_ok=True)
        if self.system == 'linux' and 'cups' in by_name:
            destination = overlays / 'cups'; destination.mkdir(exist_ok=True)
            (destination / 'vcpkg.json').write_text(json.dumps({'name': 'cups', 'version-string': by_name['cups']['version'], 'supports': 'linux'}))
            commit = pinned_source_commit(by_name['cups'])
            ref = pinned_source_ref(by_name['cups'])
            (destination / 'portfile.cmake').write_text(f'''vcpkg_from_git(OUT_SOURCE_PATH SOURCE_PATH URL https://github.com/OpenPrinting/cups.git REF {commit} FETCH_REF {ref})
vcpkg_configure_make(SOURCE_PATH "${{SOURCE_PATH}}" COPY_SOURCE OPTIONS --disable-launchd --disable-gssapi --without-tls --enable-shared --disable-static)
vcpkg_install_make()
vcpkg_fixup_pkgconfig()
file(REMOVE_RECURSE "${{CURRENT_PACKAGES_DIR}}/debug/include")
vcpkg_install_copyright(FILE_LIST "${{SOURCE_PATH}}/LICENSE")
''')
        return overlays

    def hdi_source(self, entry: dict) -> Path:
        source = ROOT / 'libraries/HDILibLatestVulkan'
        ref = entry['version'].split()[0]
        ref = 'v' + ref if ref[0].isdigit() else ref
        if not source.exists():
            self.run(['git', 'clone', '--branch', ref, '--depth=1', '--recurse-submodules',
                      'https://github.com/biovault/HDILib.git', source])
        else:
            expected = subprocess.check_output(['git', '-C', str(source), 'rev-parse', ref + '^{commit}'], text=True).strip()
            actual = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
            if expected != actual: raise RuntimeError('HDILib source is at another version; preserve edits and select a matching checkout.')
        return source

    @dependency_operation
    def uninstall(self, name: str, manifest: Path):
        entries = manifest_data(manifest)['dependencies']
        entry = next((e for e in entries if e['name'] == name), None)
        if entry is None: raise ValueError('Library is no longer registered.')
        users = [e['name'] for e in entries if name in e.get('requires', []) and installed_entry(e, entries, ROOT, self.system, self.arch)]
        if users: raise ValueError('Uninstall these dependent libraries first: ' + ', '.join(users))
        receipt = self.state / 'prepared.json'
        saved = json.loads(receipt.read_text()) if receipt.exists() else {}
        if name not in saved: raise ValueError('This dependency is already uninstalled.')
        binary = ROOT / 'libraries/.tools/vcpkg' / ('vcpkg.exe' if self.system == 'windows' else 'vcpkg')
        ports = PORTS.get(name, []) if not (name == 'cups' and self.system == 'windows') else []
        if name == 'qt':
            ports = installed_ports(self.state / 'installed', self.triplet, ports)
        if ports:
            removable, shared = removable_packages(self.state / 'installed', self.triplet, ports)
            if ports[0] in shared:
                raise ValueError('Uninstall ' + ', '.join(shared[ports[0]]) + ' first; they still require ' + ports[0] + '.')
            if removable:
                self.run([binary, 'remove', '--classic', '--x-install-root=' + str(self.state / 'installed'), '--overlay-triplets=' + str(self.state / 'triplets'),
                          *[port + ':' + self.triplet for port in removable]])
            for port, users in shared.items():
                print('Keeping shared package ' + port + ': required by ' + ', '.join(users))
        if name == 'hdilib-vulkan' and self.hdi.exists():
            remove_tree(self.hdi)
            for previous in self.state.glob('hdilib-uninstalled-*'):
                if previous.is_dir() and not previous.is_symlink():
                    remove_tree(previous)
        if name == 'qt' and 'qt' not in self.system_prefixes:
            from scripts.common.dependencies.qt_binary import kit_path
            kit = kit_path(ROOT / 'libraries', self.system, self.arch, entry['version'])
            qt_root = (ROOT / 'libraries/qt').resolve()
            if kit.exists() and kit.resolve().is_relative_to(qt_root):
                remove_tree(kit)
        saved.pop(name)
        from installer_runtime.common.database import _write_json
        _write_json(receipt, saved)
        requests = self.state / 'requests.json'
        if requests.exists(): _write_json(requests, [n for n in json.loads(requests.read_text()) if n != name])
        manifest_file = self.state / 'vcpkg.json'
        if manifest_file.is_file():
            data = json.loads(manifest_file.read_text())
            data['dependencies'] = [spec for spec in data.get('dependencies', []) if (spec if isinstance(spec, str) else spec.get('name')) not in ports]
            _write_json(manifest_file, data)
        print('Uninstalled ' + name + ': installed package files deleted; download and build caches retained.')

    def cmake_options(self, prefix: Path, build_type: str | None = None,
                      fetchcontent_dir: Path | None = None) -> list:
        vcpkg = ROOT / 'libraries/.tools/vcpkg/scripts/buildsystems/vcpkg.cmake'
        options = [f'-DCMAKE_TOOLCHAIN_FILE={cmake_path(vcpkg)}', '-DVCPKG_MANIFEST_MODE=OFF',
            f'-DVCPKG_INSTALLED_DIR={cmake_path(self.state / "installed")}', f'-DVCPKG_TARGET_TRIPLET={self.triplet}',
            f'-DCMAKE_INSTALL_PREFIX={cmake_path(prefix)}', f'-DCMAKE_BUILD_TYPE={build_type or self.configuration}',
            f'-DCMAKE_PREFIX_PATH={";".join([*(cmake_path(path) for path in self.system_prefixes.values()), cmake_path(self.prefix), cmake_path(self.hdi), cmake_path(self.install)])}',
            '-DCMAKE_DISABLE_PRECOMPILE_HEADERS=ON', '-DMV_WARNINGS_AS_ERRORS=OFF',
            '-DVCPKG_HOST_TRIPLET=' + self.host_triplet]
        if fetchcontent_dir is not None:
            options.append('-DFETCHCONTENT_BASE_DIR=' + cmake_path(fetchcontent_dir))
        sdk = os.environ.get('VULKAN_SDK')
        if sdk: options.append('-DVulkan_ROOT=' + cmake_path(sdk))
        if self.system == 'windows':
            options.append('-DCMAKE_SYSTEM_VERSION=' + (self.project.get('Minimum Windows') or '10.0.17763'))
            # Keep all project configurations ABI-compatible with Release-only
            # vcpkg libraries while retaining Debug symbols and optimization settings.
            options.append('-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreadedDLL')
            if self.arch == 'arm64':
                # Qt's native ARM64 kit contains target libraries, but its
                # bundled moc is an ARM64 executable and cannot run while
                # configuring from an x64 Windows host. Point Qt's host-tool
                # packages at the matching x64 kit for every project, not
                # only ports that happen to build Qt add-ons.
                from scripts.common.dependencies.qt_binary import qt_host_tools_path
                qt_host_prefix = qt_host_tools_path(ROOT / 'libraries', self.qt_version)
                qt_host_cmake = qt_host_prefix / 'lib/cmake'
                options.extend([
                    '-DQT_HOST_PATH=' + cmake_path(qt_host_prefix),
                    '-DQT_HOST_PATH_CMAKE_DIR=' + cmake_path(qt_host_cmake),
                    '-DQt6CoreTools_DIR=' + cmake_path(qt_host_cmake / 'Qt6CoreTools'),
                ])
        pins = ROOT / 'installer_database/source_pins.json'
        if pins.is_file():
            for entry in json.loads(pins.read_text())['dependencies']:
                source = ROOT / 'libraries' / entry['source']
                if source.is_dir():
                    variable = entry.get('cmake_variable') or 'FETCHCONTENT_SOURCE_DIR_' + re.sub(r'[^A-Z0-9]', '_', entry['name'].upper())
                    options.append('-D' + variable + '=' + cmake_path(source))
        return options

    def configure_build(self, source: Path, build: Path, prefix: Path, extra: list | None = None,
                        build_type: str | None = None, clean: bool = False):
        if self.system == 'windows':
            if not self.dry_run:
                from scripts.platforms.windows.toolchain import initialize_ninja_msvc
                initialize_ninja_msvc(self.env, self.arch)
            from scripts.platforms.windows.toolchain import generator as windows_generator
            generator = windows_generator(self.arch, environment=self.env)
            from scripts.platforms.windows.workspace import cmake_build_identity, short_cmake_build_path, short_fetchcontent_path
            build = short_cmake_build_path(ROOT, self.profile, self.arch, source.name)
            identity = cmake_build_identity(ROOT, self.profile, self.arch, source.name)
            fetchcontent_dir = short_fetchcontent_path(ROOT, self.profile, self.arch, source.name)
            if not self.dry_run:
                fetchcontent_dir.mkdir(parents=True, exist_ok=True)
                marker = build / '.manivault-cmake-build'
                configured = build / '.manivault-cmake-configured'
                if build.exists():
                    if not marker.is_file() or marker.read_text(encoding='utf-8').strip() != identity:
                        raise RuntimeError(f'Refusing to reuse an unmanaged short CMake build directory: {build}')
                    if clean or not configured.is_file() or configured.read_text(encoding='utf-8').strip() != identity:
                        remove_tree(build)
                if not build.exists():
                    build.mkdir(parents=True, exist_ok=True)
                    marker.write_text(identity, encoding='utf-8')
        else:
            generator = ['-G', 'Ninja']
            fetchcontent_dir = None
        configuration = build_type or self.configuration
        self.run(['cmake', '-S', source, '-B', build, *generator,
                  *self.cmake_options(prefix, configuration, fetchcontent_dir), *(extra or [])])
        if self.system == 'windows' and not self.dry_run:
            (build / '.manivault-cmake-configured').write_text(identity, encoding='utf-8')
        build_command = ['cmake', '--build', build, '--config', configuration,
                         '--parallel', self.env['CMAKE_BUILD_PARALLEL_LEVEL']]
        if self.env.get('BUILD_VERBOSE') == '1':
            build_command.append('--verbose')
        self.run(build_command)
        self.run(['cmake', '--install', build, '--config', configuration])

    def release_runtime_for_plugins(self):
        helper = self.install / 'cmake/mv/mv_project_defaults.cmake'
        if not helper.is_file():
            raise RuntimeError('The installed ManiVault CMake defaults are missing; plugin runtime compatibility cannot be ensured.')
        text = helper.read_text(encoding='utf-8')
        debug_runtime = 'set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL" CACHE STRING "" FORCE)'
        release_runtime = 'set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreadedDLL" CACHE STRING "" FORCE)'
        if debug_runtime in text:
            helper.write_text(text.replace(debug_runtime, release_runtime), encoding='utf-8')
        elif release_runtime not in text:
            raise RuntimeError('The installed ManiVault MSVC runtime rule changed; update the Release-only dependency compatibility patch.')

    def build_hdilib(self, entries: list[dict]):
        entry = next(e for e in entries if e['name'] == 'hdilib-vulkan')
        source = self.hdi_source(entry)
        self.configure_build(source, self.state / 'build-hdilib', self.hdi,
            ['-DUSE_VULKAN_KOMPUTE=ON', '-DSUPPORT_LIBS_INSTALL=OFF', '-DHDILib_BUILD_TESTS=OFF',
             '-DENABLE_TESTS=OFF', '-DHDILib_ENABLE_PID=ON', '-DVCPKG_OVERLAY_PORTS=' + cmake_path(self.state / 'ports')],
            build_type='Release')

    def build_project(self, clean: bool = False):
        if not self.dry_run:
            self.check()
            if clean and self.build.exists():
                if not self.build.resolve().is_relative_to(ROOT.resolve()):
                    raise ValueError('Clean builds must remain inside this checkout.')
                remove_tree(self.build)
        if not self.dry_run:
            self.run([sys.executable, ROOT / 'scripts/common/dependencies/fetchcontent_overrides.py', ROOT / 'libraries', '--prepare-only'])
        rows = sorted(self.context.get('repositories', []), key=lambda r: {'core': 0, 'data_plugin': 1, 'plugin': 2}.get(r.get('Group'), 3))
        for repo in rows:
            if str(repo.get('Enabled', True)).lower() not in {'true', '1', 'yes'}: continue
            name = repo['Repository']
            source = resolve(self.project.get('Core source directory', ''), self.source / name) if repo.get('Group') == 'core' else self.source / name
            if not self.dry_run and not (source / 'CMakeLists.txt').is_file():
                raise RuntimeError(f'Missing CMake project: {name}. Clone repositories first.')
            if name == 'UMAP-Plugin' and not self.dry_run:
                declarations = source / 'cmake/GetExternalDependencies.cmake'
                if declarations.is_file():
                    self.run([sys.executable, ROOT / 'scripts/common/dependencies/prepare_umap_cmake_declarations.py',
                              declarations, '--manifest', ROOT / 'installer_database/source_pins.json',
                              '--requirements', ROOT / 'installer_database/project_dependencies.json',
                              '--libraries', ROOT / 'libraries', '--project', self.profile])
            if not self.dry_run and repo.get('Group') == 'core':
                from scripts.common.dependencies.core_sources import seed_core_sources
                seed_core_sources(source, ROOT / 'libraries', ROOT / 'installer_database/source_pins.json')
                if self.system == 'windows':
                    from scripts.platforms.windows.patches.patch_core_windows_header_scope import patch_core_source
                    patch_core_source(source)
                    # The upstream core target embeds res/icons/AppIcon.ico in
                    # the application EXE. Apply the profile's OS icon before
                    # CMake configures its Windows resource compiler.
                    self.prepare_windows_artwork(core_source=source)
            build_directory = self.build / name
            if name == 'JupyterPlugin' and not self.dry_run:
                from scripts.common.dependencies.patch_jupyter_runtime import patch
                from scripts.common.lib.source_timestamps import begin, finish
                overlay = self.build / '_source_overrides' / name
                timestamp_state = self.build / '.source-times-JupyterPlugin.json'
                begin(overlay, timestamp_state)
                if overlay.exists():
                    remove_tree(overlay)
                shutil.copytree(source, overlay, ignore=shutil.ignore_patterns('.git'))
                patch(overlay, self.system)
                finish(overlay, timestamp_state)
                source = overlay
                build_directory = self.build / (name + '-overlay')
            plugin_options = ['-DMV_INSTALL_DIR=' + cmake_path(self.install),
                 # Data plugins link their import libraries from the ManiVault
                 # install tree before find_package(ManiVault) runs. Set these
                 # roots at configure time so clean Windows builds do not form
                 # invalid paths such as /Release/lib/<plugin>.lib.
                 '-DManiVault_INSTALL_DIR=' + cmake_path(self.install),
                 '-DMV_CSCTD_INSTALL_DIR=' + cmake_path(self.install),
                 '-DMV_CSCTMD_INSTALL_DIR=' + cmake_path(self.install),
                 '-DManiVault_DIR=' + cmake_path(self.install / 'cmake/mv'),
                 '-DQt6_DIR=' + cmake_path(self.qt_prefix / ('lib/cmake/Qt6' if self.qt_prefix != self.prefix else 'share/Qt6')),
                 '-DHDILib_DIR=' + cmake_path(self.hdi / 'lib/cmake/HDILib')]
            if name == 't-SNE-Analysis':
                # Upstream defaults to fetching compiler-specific HDILib and
                # FLANN packages from LKEB Artifactory. Besides being
                # unavailable to many builders, those packages can disagree
                # with this workflow's pinned vcpkg-built libraries. Always
                # use the dependency set already prepared in this checkout.
                plugin_options.extend([
                    '-DMV_SNE_USE_ARTIFACTORY_LIBS=OFF',
                    '-DHDILIB_ROOT=' + cmake_path(self.hdi / 'lib/cmake/HDILib'),
                ])
            if name == 'HDF5Loader':
                # HDF5Loader defaults to private Artifactory archives. The
                # shared native dependency workflow already provides HDF5 and
                # zlib through vcpkg, matching the macOS plugin build path.
                plugin_options.append('-DMV_H5_USE_VCPKG=ON')
            self.configure_build(source, build_directory, self.install,
                plugin_options, clean=clean)
            if self.system == 'windows' and repo.get('Group') == 'core' and not self.dry_run:
                self.release_runtime_for_plugins()

    def runtime(self) -> tuple[Path, Path]:
        runtime = self.install / self.configuration
        name = self.project.get('App bundle', 'ManiVault Studio.app').removesuffix('.app')
        executable = runtime / (name + ('.exe' if self.system == 'windows' else ''))
        if not executable.is_file():
            architecture_label = f' for {self.arch}' if self.system == 'windows' else ''
            raise RuntimeError(
                f'Build the application{architecture_label} before packaging: '
                f'{executable} is missing.'
            )
        return runtime, executable

    def package(self):
        if self.dry_run:
            if self.system == 'windows':
                targets = [value.strip() for value in (self.project.get('Windows architectures') or 'x64').split(';') if value.strip()]
                print(f'Would deploy {", ".join(targets)} and package {self.profile} as one universal Windows setup EXE')
            else:
                print(f'Would deploy Qt and package {self.profile} as a {self.arch} Linux AppImage')
            return
        self.output.mkdir(parents=True, exist_ok=True)
        if self.system == 'windows':
            targets = [value.strip() for value in (self.project.get('Windows architectures') or 'x64').split(';') if value.strip()]
            payloads = {}
            executable_name = str(self.project.get('Executable name') or self.project.get('Display name') or self.profile).strip()
            # Validate every requested architecture before deploying any of
            # them. A missing ARM64 build must not leave a partially refreshed
            # x64 package stage behind.
            ready = {}
            for arch in targets:
                backend = Backend(self.context, system='windows', architecture_name=arch)
                runtime, executable = backend.runtime()
                ready[arch] = (backend, runtime, executable)
            for arch, (backend, runtime, executable) in ready.items():
                stage = backend.build / 'installer-stage'
                if stage.exists(): remove_tree(stage)
                shutil.copytree(runtime, stage, ignore=shutil.ignore_patterns('include', '*.a', '*.lib', '*.pdb'))
                backend.customization(stage)
                staged_executable = stage / executable.name
                renamed_executable = stage / (executable_name + '.exe')
                rename_staged_executable(staged_executable, renamed_executable)
                tool_dir = None
                if arch == 'arm64':
                    # The ARM64 kit's deployment tools are ARM64 executables,
                    # which cannot run on the usual x64 Windows build host.
                    # Run the x64 host tools while resolving target paths from
                    # the ARM64 Qt kit through qt.conf.
                    from scripts.platforms.windows.qt_deploy import arm64_deployment_tools
                    from scripts.common.dependencies.qt_binary import qt_host_tools_path
                    host_qt = qt_host_tools_path(ROOT / 'libraries', backend.qt_version)
                    deploy, qtpaths, tool_dir = arm64_deployment_tools(backend.build, backend.qt_prefix, host_qt)
                    deploy_args = [deploy, '--qtpaths', qtpaths, '--no-translations']
                else:
                    deploy = next(backend.qt_prefix.rglob('windeployqt.exe'), None)
                    if deploy is None: raise RuntimeError(f'Qt deployment tool is missing for {arch}; prepare its dependencies first.')
                    deploy_args = [deploy]
                try:
                    backend.run([*deploy_args, '--debug' if self.configuration == 'Debug' else '--release', '--compiler-runtime', '--dir', stage, renamed_executable])
                finally:
                    if tool_dir is not None and tool_dir.exists(): remove_tree(tool_dir)
                if arch == 'arm64':
                    from scripts.platforms.windows.qt_deploy import stage_arm64_translations
                    stage_arm64_translations(stage, backend.qt_prefix)
                backend.runtime_dependencies(stage, renamed_executable.name)
                if arch == 'arm64':
                    from scripts.platforms.windows.qt_deploy import finalize_arm64_deployment
                    finalize_arm64_deployment(stage, backend.qt_prefix, self.configuration == 'Debug')
                payloads[arch] = (stage, renamed_executable.name)
            self.windows_package(payloads)
        else:
            runtime, executable = self.runtime()
            stage = self.build / 'installer-stage'
            if stage.exists(): remove_tree(stage)
            shutil.copytree(runtime, stage, ignore=shutil.ignore_patterns('include', '*.a', '*.lib', '*.pdb'))
            self.customization(stage)
            executable_name = str(self.project.get('Executable name') or self.project.get('Display name') or self.profile).strip()
            staged_executable = stage / executable.name
            renamed_executable = stage / executable_name
            rename_staged_executable(staged_executable, renamed_executable)
            self.linux_package(stage, renamed_executable.name)

    def customization(self, stage: Path):
        assets = self.context.get('assets', {})
        if str(self.project.get('Customization folder', 'true')).lower() in {'false', '0', 'no'}: return
        customization = stage / 'Customization'; customization.mkdir(exist_ok=True)
        for key, name in [('App JSON', 'app.json'), ('Projects JSON', 'projects.json')]:
            if assets.get(key):
                source = resolve(assets[key], ROOT)
                if not source.is_file(): raise RuntimeError(f'Missing installer material: {assets[key]}')
                if name == 'projects.json':
                    data = json.loads(source.read_text(encoding='utf-8-sig'))
                    version = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(.*)', self.project.get('Minimum core version', '1.4.0'))
                    if not version: raise ValueError('Minimum core version must use semantic versioning.')
                    for project in data.get('projects', []):
                        project['coreVersion'] = dict(zip(['major', 'minor', 'patch', 'suffix'], [int(version[1]), int(version[2]), int(version[3]), version[4]]))
                    (customization / name).write_text(json.dumps(data, indent=2) + '\n')
                else:
                    shutil.copy2(source, customization / name)
        for key, destination in [('Assets directory', customization / 'assets'), ('License directory', stage / 'license')]:
            if assets.get(key):
                source = resolve(assets[key], ROOT)
                if not source.is_dir(): raise RuntimeError(f'Missing installer materials: {assets[key]}')
                shutil.copytree(source, destination, dirs_exist_ok=True)

    def runtime_dependencies(self, stage: Path, executable: str):
        if self.system == 'windows':
            stage_jupyter_python_runtime(stage)
        script = self.build / 'deploy-runtime.cmake'
        libraries = sorted(str(p).replace('\\', '/') for p in stage.rglob('*') if p.suffix.lower() in {'.dll', '.so'} or '.so.' in p.name)
        def quote(value): return '[==[' + str(value).replace('\\', '/') + ']==]'
        executables = [stage / executable]
        executables += [p for p in stage.rglob('*') if p.is_file() and p.name == 'QtWebEngineProcess' or p.is_file() and p.suffix.lower() == '.exe' and p != stage / executable]
        text = 'file(GET_RUNTIME_DEPENDENCIES\n RESOLVED_DEPENDENCIES_VAR resolved\n UNRESOLVED_DEPENDENCIES_VAR unresolved\n EXECUTABLES ' + ' '.join(quote(p) for p in executables)
        if libraries: text += '\n LIBRARIES ' + ' '.join(quote(p) for p in libraries)
        # Windows windeployqt stages most Qt DLLs. We exclude those names from
        # the second scan but keep the Qt kit available to resolve additional
        # Qt modules imported only by plugins (for example Qt6Concurrent.dll).
        mapped_runtime_prefixes = [path for name, path in self.system_prefixes.items()
                                   if self.system != 'windows' or name != 'qt']
        runtime_dirs = [stage, stage / 'lib', self.qt_prefix / 'bin', self.prefix / 'debug/bin', self.prefix / 'debug/lib',
                        self.prefix / 'bin', self.prefix / 'lib', *mapped_runtime_prefixes,
                        *(path / 'lib' for path in mapped_runtime_prefixes),
                        *(path / 'bin' for path in mapped_runtime_prefixes)]
        if self.system != 'windows':
            runtime_dirs.insert(3, self.qt_prefix / 'lib')
        else:
            # Windows plugins can depend on sibling DLLs in nested plugin
            # folders; GET_RUNTIME_DEPENDENCIES does not search those
            # recursively from the stage root.
            runtime_dirs.extend(path.parent for path in stage.rglob('*.dll'))
            runtime_dirs.extend([Path(sys.base_prefix), Path(sys.executable).parent])
        runtime_dirs = list(dict.fromkeys(Path(path) for path in runtime_dirs))
        policy = 'if(POLICY CMP0207)\n cmake_policy(SET CMP0207 NEW)\nendif()\n'
        text = policy + text
        text += '\n DIRECTORIES ' + ' '.join(quote(p) for p in runtime_dirs)
        pre_excludes = ['api-ms-.*', 'ext-ms-.*', '^libc\\\\.so.*', '^libm\\\\.so.*',
                        '^libpthread.*', '^libdl.*', '^librt.*', '^ld-linux.*']
        if self.system == 'windows':
            # CMake lowercases dependency DLL names before applying these
            # filters on Windows. Match that normalized spelling so already
            # deployed Qt DLLs do not conflict with their kit copies, while
            # missing modules can still resolve from the Qt kit.
            pre_excludes.extend('^' + path.name.lower().replace('.', '[.]') + '$'
                                for path in stage.glob('Qt6*.dll'))
        text += '\n PRE_EXCLUDE_REGEXES ' + ' '.join(quote(item) for item in pre_excludes)
        text += '\n POST_EXCLUDE_REGEXES ".*[Ss][Yy][Ss][Tt][Ee][Mm]32/.*"\n)\n'
        text += 'if(unresolved)\n message(FATAL_ERROR "Unresolved runtime dependencies: ${unresolved}")\nendif()\n'
        text += 'foreach(lib IN LISTS resolved)\n file(INSTALL "${lib}" DESTINATION ' + quote(stage if self.system == 'windows' else stage / 'lib') + ' FOLLOW_SYMLINK_CHAIN)\nendforeach()\n'
        script.write_text(text)
        self.run(['cmake', '-P', script])





def present_entry(entry: dict, root: Path = ROOT, system: str | None = None,
                  architecture_name: str | None = None) -> bool:
    tag = (system or host()) + '-' + (architecture_name or target_architecture(system or host()))
    state = root / 'libraries/native' / tag
    receipt = state / 'prepared.json'
    return receipt.is_file() and entry['name'] in json.loads(receipt.read_text())


def installed_entry(entry: dict, entries: list[dict], root: Path = ROOT, system: str | None = None,
                    architecture_name: str | None = None) -> bool:
    platform = system or host()
    arch = architecture_name or target_architecture(platform)
    mapping = inspect_system_install(entry, platform, [arch])
    if mapping['compatible']:
        return True
    if entry['name'] == 'qt' and platform in {'windows', 'linux'}:
        from scripts.common.dependencies.qt_binary import kit_is_ready
        extra_modules = (entry.get('recipe') or {}).get('extra_modules', '') or os.environ.get(QT_EXTRA_MODULES_ENV, '')
        return kit_is_ready(root / 'libraries', platform, arch, str(entry['version']), str(extra_modules))
    tag = (system or host()) + '-' + (architecture_name or target_architecture(system or host()))
    state = root / 'libraries/native' / tag
    receipt = state / 'prepared.json'
    if not receipt.is_file(): return False
    saved = json.loads(receipt.read_text()).get(entry['name'], {})
    if saved.get('library_build_type') != 'Release': return False
    triplet = native_triplet(system or host(), architecture_name)
    if entry['name'] == 'qt' and not (state / 'installed' / triplet / 'share/Qt6/Qt6Config.cmake').is_file(): return False
    if entry['name'] == 'hdilib-vulkan' and not (state / 'hdilib/lib/cmake/HDILib/HDILibConfig.cmake').is_file(): return False
    ports = PORTS.get(entry['name'], []) if not (entry['name'] == 'cups' and (system or host()) == 'windows') else []
    for port in ports:
        # vcpkg info filenames include the resolved port version between the
        # port and triplet (for example lz4_1.9.4_mv-native-x64-windows.list).
        # Match the installed record, rather than assuming a versionless name.
        if not any((state / 'installed/vcpkg/info').glob(f'{port}_*_{triplet}.list')): return False
    return saved.get('identity') == identity(entry, entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'dependencies', 'build', 'package'])
    parser.add_argument('--context', type=Path, required=True)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--mode', choices=['skip', 'if-missing', 'always'], default='if-missing')
    parser.add_argument('--selected', default='')
    parser.add_argument('--architecture', choices=['x64', 'arm64'])
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--clean', action='store_true')
    parser.add_argument('--resolve-only', action='store_true', help='Validate native vcpkg resolution without compiling packages')
    args = parser.parse_args()
    backend = Backend(
        json.loads(args.context.read_text()), dry_run=args.dry_run,
        architecture_name=args.architecture,
        allow_unselected_architecture=args.action == 'dependencies' and args.architecture is not None,
    )
    if backend.system == 'macos': raise ValueError('macOS continues to use the established universal backend.')
    if args.action == 'check': return backend.check()
    if args.action == 'dependencies':
        if args.manifest is None: parser.error('--manifest is required for dependency preparation')
        backend.dependencies(args.manifest, args.mode, args.selected, args.resolve_only)
    elif args.action == 'build': backend.build_project(args.clean)
    else: backend.package()
    return 0


if __name__ == '__main__':
    try: raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print('Native workflow failed: ' + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
