import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from installer_runtime.common.platform import host, architecture, stop_command, target_architecture
from scripts.common import native_backend as native
from scripts.common.dependencies import qt_binary
from scripts.common.packaging import publish_installer
from scripts.platforms.windows import toolchain
from installer_runtime.common import locking

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.manivault-root').is_file())


class NativePlatformTests(unittest.TestCase):
    def context(self):
        return {'profile': 'example', 'project': {'Profile ID': 'example', 'App version': '1.2.3',
            'Display name': 'Example App', 'Build type': 'Release'}, 'repositories': []}

    def test_staged_executable_rename_preserves_binary_and_case_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            original = stage / 'ManiVault Studio.exe'
            original.write_bytes(b'app payload')
            renamed = native.rename_staged_executable(original, stage / 'Cytosplore Viewer.exe')
            self.assertEqual(renamed.read_bytes(), b'app payload')
            self.assertFalse(original.exists())
            case_changed = native.rename_staged_executable(renamed, stage / 'cytosplore viewer.exe')
            self.assertEqual(case_changed.name, 'cytosplore viewer.exe')
            self.assertEqual(case_changed.read_bytes(), b'app payload')

    def test_host_and_commands_are_not_inferred_from_browser(self):
        self.assertEqual([host(x) for x in ['Darwin', 'Windows', 'Linux']], ['macos', 'windows', 'linux'])
        self.assertEqual(stop_command(42, 'Windows'), 'taskkill /PID 42 /T /F')
        self.assertEqual(stop_command(42, 'Linux'), 'kill 42')
        with self.assertRaises(ValueError): host('Unknown')
        for invalid in [0, -1, '42 & stop']:
            with self.assertRaises(ValueError): stop_command(invalid, 'Windows')
        self.assertEqual(architecture('AMD64'), 'x64')
        self.assertEqual(architecture('aarch64'), 'arm64')
        self.assertEqual(target_architecture('windows'), 'x64')

    def test_windows_arm64_uses_the_native_qt_repository_with_webengine(self):
        self.assertEqual(qt_binary.qt_architecture('windows', 'arm64'), 'win64_msvc2022_arm64')
        self.assertEqual(qt_binary.qt_install_folder('windows', 'arm64'), 'msvc2022_arm64')
        with tempfile.TemporaryDirectory() as directory:
            libraries = Path(directory)
            python = libraries / '.tools/aqtinstall/Scripts/python.exe'
            python.parent.mkdir(parents=True)
            python.touch()
            commands = []

            def run(command, **kwargs):
                commands.append(command)
                if 'install-qt' in command:
                    kit = qt_binary.kit_path(libraries, 'windows', 'arm64', '6.10.3')
                    for component in qt_binary.MODULE_CONFIGS.values():
                        folder = kit / 'lib/cmake' / component
                        folder.mkdir(parents=True, exist_ok=True)
                        (folder / (component + 'Config.cmake')).touch()
                    qt = kit / 'lib/cmake/Qt6'
                    qt.mkdir(parents=True, exist_ok=True)
                    (qt / 'Qt6Config.cmake').touch()
                    (kit / 'bin').mkdir(parents=True, exist_ok=True)
                    for name in ('assistant.exe', 'designer.exe', 'linguist.exe'):
                        (kit / 'bin' / name).touch()
                return type('Result', (), {'returncode': 0, 'stdout': '3.3.0', 'stderr': ''})()

            def check_output(command, **kwargs):
                if '--modules' in command:
                    return ' '.join(qt_binary.DEFAULT_MODULES)
                return ''

            with patch.object(qt_binary.subprocess, 'run', side_effect=run), \
                 patch.object(qt_binary.subprocess, 'check_output', side_effect=check_output):
                qt_binary.install_qt(libraries, 'windows', 'arm64', '6.10.3')

            install = next(command for command in commands if 'install-qt' in command)
            aqt_upgrade = next(command for command in commands if qt_binary.AQT_SOURCE in command)
            self.assertIn(qt_binary.AQT_SOURCE, aqt_upgrade)
            self.assertIn('windows_arm64', install)
            self.assertIn('win64_msvc2022_arm64', install)
            self.assertIn('qtwebengine', install)
            self.assertNotIn('win64_msvc2022_arm64_cross_compiled', install)
            self.assertTrue(qt_binary.kit_is_ready(libraries, 'windows', 'arm64', '6.10.3'))

    def test_linux_ci_baseline_matches_the_native_glibc_version(self):
        context = self.context()
        with patch.object(native.shutil, 'which', return_value='/tool'), \
             patch.object(native.os, 'confstr', return_value='glibc 2.39', create=True):
            with self.assertRaisesRegex(RuntimeError, 'Ubuntu 22.04'):
                native.Backend(context, system='linux').check()
            context['project']['Minimum Linux x64'] = 'ubuntu-24.04'
            self.assertEqual(native.Backend(context, system='linux').check(), 0)

    def test_relative_paths_follow_copied_workspaces_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix='Workspace With Spaces ') as directory, patch.object(native, 'ROOT', Path(directory)):
            windows = native.Backend(self.context(), system='windows', dry_run=True)
            linux = native.Backend(self.context(), system='linux', dry_run=True)
            self.assertTrue(windows.build.is_relative_to(Path(directory)))
            self.assertNotEqual(windows.build, linux.build)
            self.assertEqual(windows.triplet, 'mv-native-x64-windows')
            self.assertNotIn('CMAKE_OSX_ARCHITECTURES', ' '.join(windows.cmake_options(windows.install)))
            self.assertNotIn('/Users/', json.dumps(self.context()))

    def test_dependency_graph_includes_every_prerequisite_and_hdilib_once(self):
        entries = native.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        selected = native.selected_entries(entries, 'hdilib-vulkan')
        names = [e['name'] for e in selected]
        self.assertEqual(len(names), len(set(names)))
        self.assertLess(names.index('lz4'), names.index('flann'))
        self.assertLess(names.index('fmt'), names.index('kompute'))
        self.assertEqual(names[-1], 'hdilib-vulkan')
        manifest = native.native_manifest(selected, 'windows', '6.10.3', 'a' * 40)
        ports = [p['name'] if isinstance(p, dict) else p for p in manifest['dependencies']]
        self.assertNotIn('hdilib-vulkan', ports)
        self.assertNotIn('cups', ports)
        self.assertIn('kompute', ports)
        self.assertFalse(set(ports) & set(native.QT_PORTS))
        self.assertEqual(next(o for o in manifest['overrides'] if o['name'] == 'hdf5')['version'], '1.14.6')

    def test_native_custom_git_ports_use_exact_commit_and_fetch_tag(self):
        entries = native.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        selected = [entry for entry in entries if entry['name'] in {'fmt', 'qads', 'cups'}]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.manivault-root').touch()
            helper = root / 'scripts/common/dependencies/patch_qt6_private_target.py'
            helper.parent.mkdir(parents=True)
            helper.touch()
            (root / 'libraries/native/linux-x64').mkdir(parents=True)
            with patch.object(native, 'ROOT', root):
                backend = native.Backend(self.context(), system='linux')
                overlay = backend.prepare_overlays(root / 'vcpkg', selected)
            port_paths = {'fmt': 'fmt', 'qads': 'qt-advanced-docking-system', 'cups': 'cups'}
            by_name = {entry['name']: entry for entry in selected}
            for name, port in port_paths.items():
                contents = (overlay / port / 'portfile.cmake').read_text()
                commit = native.pinned_source_commit(by_name[name])
                ref = native.pinned_source_ref(by_name[name])
                self.assertIn(f'REF {commit} FETCH_REF {ref}', contents)
            cups_port = (overlay / 'cups/portfile.cmake').read_text()
            self.assertIn('vcpkg_configure_make(SOURCE_PATH "${SOURCE_PATH}" COPY_SOURCE', cups_port)

    def test_unknown_dependency_requires_an_explicit_native_mapping(self):
        with self.assertRaisesRegex(ValueError, 'native vcpkg port mapping'):
            native.native_manifest([{'name': 'custom', 'version': '1'}], 'linux', '6.10.3', 'a' * 40)

    def test_preview_never_creates_or_deletes_outputs(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            backend = native.Backend(self.context(), system='windows', dry_run=True)
            with patch.object(native.subprocess, 'run', side_effect=AssertionError('preview executed a process')), contextlib.redirect_stdout(io.StringIO()):
                backend.build_project(clean=True)
                backend.package()
            self.assertFalse(backend.build.exists())
            self.assertFalse(backend.install.exists())

    def test_clean_cannot_remove_a_directory_outside_workspace(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside, patch.object(native, 'ROOT', Path(directory)):
            context = self.context(); context['project']['Build root'] = outside
            backend = native.Backend(context, system='linux')
            backend.build.mkdir(parents=True)
            with patch.object(backend, 'check'), self.assertRaisesRegex(ValueError, 'inside this checkout'):
                backend.build_project(clean=True)
            self.assertTrue(backend.build.exists())

    def test_plugin_builds_follow_core_and_install_before_next_repository(self):
        context = self.context()
        context['repositories'] = [{'Repository': 'plugin', 'Group': 'plugin'}, {'Repository': 'core', 'Group': 'core'}]
        backend = native.Backend(context, system='linux', dry_run=True)
        with patch.object(backend, 'configure_build') as build:
            backend.build_project()
        self.assertEqual([call.args[0].name for call in build.call_args_list], ['core', 'plugin'])
        self.assertTrue(any('ManiVault_DIR=' in arg for arg in build.call_args_list[1].args[3]))

    def test_failed_packaging_preserves_previous_installer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); old = root / 'release.exe'; old.write_bytes(b'previous')
            empty = root / 'empty'; empty.touch()
            with self.assertRaises(RuntimeError): publish_installer(empty, old)
            self.assertEqual(old.read_bytes(), b'previous')
            empty.write_bytes(b'new'); publish_installer(empty, old)
            self.assertEqual(old.read_bytes(), b'new')
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['empty', 'release.exe'])

    def test_windows_generator_uses_installed_visual_studio_version(self):
        with patch.object(toolchain, 'ninja', return_value='C:/Ninja/ninja.exe'):
            self.assertEqual(toolchain.generator(), ['-G', 'Ninja', '-DCMAKE_MAKE_PROGRAM=C:/Ninja/ninja.exe'])

    def test_windows_generator_explains_missing_cpp_workload(self):
        with patch.object(toolchain, 'vswhere', return_value='vswhere'), patch.object(
                toolchain.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout='')):
            with self.assertRaisesRegex(RuntimeError, 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64'):
                toolchain.require_target_compiler('x64')

    def test_windows_arm64_preflight_names_the_missing_visual_studio_component(self):
        with patch.object(toolchain, 'vswhere', return_value='vswhere'), patch.object(
                toolchain.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout='')) as run:
            with self.assertRaisesRegex(RuntimeError, 'Microsoft.VisualStudio.Component.VC.Tools.ARM64'):
                toolchain.require_target_compiler('arm64')
        self.assertIn('Microsoft.VisualStudio.Component.VC.Tools.ARM64', run.call_args.args[0])

    def test_real_lock_is_exclusive_and_released_on_close(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'operation.lock'
            with path.open('a+') as first, path.open('a+') as second:
                locking.flock(first.fileno(), locking.LOCK_EX | locking.LOCK_NB)
                with self.assertRaises(BlockingIOError): locking.flock(second.fileno(), locking.LOCK_EX | locking.LOCK_NB)
            with path.open('a+') as third: locking.flock(third.fileno(), locking.LOCK_EX | locking.LOCK_NB)

    @unittest.skipUnless(__import__('shutil').which('cmake') and (os.name == 'nt' or __import__('shutil').which('ninja')), 'requires native CMake/Ninja')
    def test_real_cmake_build_install_in_a_path_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix='Native Build With Spaces ') as directory, patch.object(native, 'ROOT', Path(directory)):
            root = Path(directory); source = root / 'source'; source.mkdir()
            (source / 'main.c').write_text('#include <stdio.h>\nint main(void) { puts("native-smoke-ok"); return 0; }\n')
            (source / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.22)\nproject(smoke C)\nadd_executable(smoke main.c)\ninstall(TARGETS smoke RUNTIME DESTINATION .)\n')
            backend = native.Backend(self.context(), system='windows' if os.name == 'nt' else 'linux')
            with patch.object(backend, 'cmake_options', return_value=['-DCMAKE_INSTALL_PREFIX=' + str(root / 'installed')]), contextlib.redirect_stdout(io.StringIO()):
                backend.configure_build(source, root / 'build', root / 'installed')
            result = subprocess.check_output([str(root / ('installed/smoke.exe' if os.name == 'nt' else 'installed/smoke'))], text=True)
            self.assertIn('native-smoke-ok', result)

    def test_windows_packager_uses_cpack_and_publishes_expected_exe(self):
        with tempfile.TemporaryDirectory(prefix='Package With Spaces ') as directory, patch.object(native, 'ROOT', Path(directory)):
            backend = native.Backend(self.context(), system='windows')
            stage = backend.build / 'stage'; stage.mkdir(parents=True)
            (stage / 'Example App.exe').write_bytes(b'executable')
            def run(command, **kwargs):
                self.assertEqual(command[0], 'cpack')
                target = backend.build / 'package-output/example_v1.2.3_windows_x64.exe'
                target.write_bytes(b'installer')
            artwork = (Path(directory) / 'icon.ico', Path(directory) / 'sidebar.bmp', Path(directory) / 'header.bmp')
            with patch.object(backend, 'run', side_effect=run), patch.object(backend, 'prepare_windows_artwork', return_value=artwork), patch('scripts.platforms.windows.toolchain.nsis', return_value='makensis.exe'):
                backend.windows_package(stage, 'Example App.exe')
            self.assertEqual((backend.output / 'example_v1.2.3_windows_x64.exe').read_bytes(), b'installer')
            config = (backend.build / 'CPackConfig.cmake').read_text()
            self.assertIn('CPACK_NSIS_DISPLAY_NAME', config)
            self.assertIn('[==[Example App]==]', config)

    def test_windows_package_preflights_all_requested_architectures(self):
        with tempfile.TemporaryDirectory(prefix='Universal Package Preflight ') as directory, patch.object(native, 'ROOT', Path(directory)):
            root = Path(directory)
            project = self.context()['project']
            project.update({
                'Windows architectures': 'x64;arm64',
                'Build root': 'build',
                'Install directory': 'install',
                'DMG output directory': 'application',
                'Executable name': 'Example App',
                'App bundle': 'ManiVault Studio.app',
            })
            context = {'profile': 'example', 'project': project, 'repositories': []}
            x64 = native.Backend(context, system='windows', architecture_name='x64')
            runtime = x64.install / x64.configuration
            runtime.mkdir(parents=True)
            (runtime / 'ManiVault Studio.exe').touch()
            sentinel = x64.build / 'installer-stage' / 'previous-payload.txt'
            sentinel.parent.mkdir(parents=True)
            sentinel.write_text('leave intact until all architectures are ready')
            with self.assertRaisesRegex(RuntimeError, 'for arm64'):
                x64.package()
            self.assertTrue(sentinel.is_file())
            self.assertFalse((root / 'build' / 'windows-arm64' / 'installer-stage').exists())

    def test_linux_packager_bundles_helper_resources_and_relative_launcher(self):
        with tempfile.TemporaryDirectory(prefix='Linux Package With Spaces ') as directory, patch.object(native, 'ROOT', Path(directory)):
            backend = native.Backend(self.context(), system='linux')
            stage = backend.build / 'stage'; stage.mkdir(parents=True)
            (stage / 'Example App').write_bytes(b'executable')
            plugins = backend.qt_prefix / 'plugins/platforms'; plugins.mkdir(parents=True)
            (plugins / 'libqminimal.so').write_bytes(b'fixture-plugin')
            resources = backend.qt_prefix / 'tools/Qt6/resources'; resources.mkdir(parents=True)
            (resources / 'qtwebengine_resources.pak').write_bytes(b'fixture-resources')
            helper = backend.qt_prefix / 'tools/Qt6/libexec'; helper.mkdir()
            (helper / 'QtWebEngineProcess').write_bytes(b'fixture-helper')
            def run(command, **kwargs):
                Path(command[-1]).write_bytes(b'fixture-AppImage')
            with patch.object(backend, 'runtime_dependencies'), patch.object(backend, 'run', side_effect=run), patch('scripts.platforms.linux.packaging.shutil.which', return_value='appimagetool'):
                backend.linux_package(stage, 'Example App')
            appdir = backend.build / 'AppDir'
            launcher = (appdir / 'AppRun').read_text()
            self.assertNotIn(directory, launcher)
            self.assertIn('QTWEBENGINEPROCESS_PATH', launcher)
            self.assertTrue((appdir / 'usr/bin/resources/qtwebengine_resources.pak').is_file())
            self.assertEqual(len(list(backend.output.glob('*.AppImage'))), 1)

    def test_windows_short_build_paths_use_real_same_drive_directory(self):
        from scripts.platforms.windows.workspace import short_build_paths
        from scripts.common.filesystem import remove_tree
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / '.manivault-root').touch()
            state = root / 'libraries/native/windows-x64'; state.mkdir(parents=True)
            work = None
            with self.assertRaisesRegex(RuntimeError, 'fixture failure'):
                with short_build_paths(state) as flags:
                    buildtrees = Path(flags[0].split('=', 1)[1])
                    packages = Path(flags[1].split('=', 1)[1])
                    work = buildtrees
                    self.assertEqual(work.parent, Path(root.anchor) / '.mv')
                    self.assertEqual(packages, work / 'p')
                    self.assertEqual(buildtrees.drive, state.drive)
                    self.assertTrue(work.is_dir())
                    self.assertFalse(work.is_symlink())
                    self.assertTrue((work / '.manivault-workspace').is_file())
                    raise RuntimeError('fixture failure')
            if work and work.is_dir():
                remove_tree(work)

    def test_configured_version_pins_do_not_silently_upgrade(self):
        entries = native.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        plan = native.native_manifest(entries, 'linux', '6.10.3', 'a' * 40)
        overrides = {item['name']: item['version'] for item in plan['overrides']}
        self.assertFalse(set(overrides) & set(native.QT_PORTS))
        self.assertIn('qtwebengine', qt_binary.DEFAULT_MODULES)
        self.assertEqual(overrides['lz4'], '1.9.4')
        self.assertEqual(overrides['zlib'], '1.3.1')
        self.assertNotIn('md4c', overrides)  # It is no longer an independently pinned native dependency.
        self.assertNotIn('fmt', overrides)  # Exact fmt release is provided by its custom port.

    def test_native_readiness_rechecks_actual_vcpkg_package_records(self):
        from installer_runtime.common.dependency_config import identity
        entry = {'name': 'lz4', 'version': '1.9.4', 'requires': [], 'artifacts': [], 'linkage': 'shared'}
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            backend = native.Backend(self.context(), system='windows')
            (backend.prefix / 'share/Qt6').mkdir(parents=True)
            (backend.prefix / 'share/Qt6/Qt6Config.cmake').touch()
            (backend.state / 'prepared.json').write_text(json.dumps({'lz4': {
                'identity': identity(entry, [entry]), 'library_build_type': 'Release'}}))
            self.assertFalse(native.installed_entry(entry, [entry], Path(directory), 'windows'))
            info = backend.state / 'installed/vcpkg/info'; info.mkdir(parents=True)
            record = info / ('lz4_1.9.4_' + backend.triplet + '.list'); record.touch()
            self.assertTrue(native.installed_entry(entry, [entry], Path(directory), 'windows'))
            record.unlink()
            self.assertFalse(native.installed_entry(entry, [entry], Path(directory), 'windows'))

    def test_projects_materials_use_the_saved_minimum_core_version(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            root = Path(directory); projects = root / 'projects.json'
            projects.write_text(json.dumps({'projects': [{'title': 'Example', 'coreVersion': {}}]}))
            context = self.context(); context['project']['Minimum core version'] = '1.5.1-beta'
            context['assets'] = {'Projects JSON': str(projects)}
            stage = root / 'stage'; stage.mkdir()
            native.Backend(context, system='windows').customization(stage)
            saved = json.loads((stage / 'Customization/projects.json').read_text())
            self.assertEqual(saved['projects'][0]['coreVersion'], {'major': 1, 'minor': 5, 'patch': 1, 'suffix': '-beta'})

    def test_existing_requested_packages_survive_single_package_preparation(self):
        from scripts.common.dependencies.vcpkg_backend import BASELINE
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            root = Path(directory); backend = native.Backend(self.context(), system='linux')
            backend.state.mkdir(parents=True)
            (backend.state / 'requests.json').write_text('["fmt"]')
            entries = [{'name': 'fmt', 'version': '11.1.4', 'requires': [], 'linkage': 'static', 'artifacts': []},
                       {'name': 'glfw', 'version': '3.4', 'requires': [], 'linkage': 'static', 'artifacts': []}]
            manifest = root / 'dependencies.json'; manifest.write_text(json.dumps({'dependencies': entries}))
            tool = root / 'vcpkg'; tool.touch()
            with patch.object(backend, 'check'), patch.object(native, 'bootstrap', return_value=tool), patch.object(native.subprocess, 'check_output', return_value='false'), patch.object(backend, 'prepare_overlays', return_value=root / 'ports'), patch.object(backend, 'run'):
                backend.dependencies(manifest, 'if-missing', 'glfw')
            self.assertEqual(json.loads((backend.state / 'requests.json').read_text()), ['fmt', 'glfw'])
            triplet = (backend.state / 'triplets' / (backend.triplet + '.cmake')).read_text()
            self.assertIn('PORT STREQUAL "fmt"', triplet)
            self.assertIn('VCPKG_BUILD_TYPE release', triplet)
