import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from installer_runtime.common.platform import host, architecture, stop_command, target_architecture
from scripts.common import native_backend as native
from scripts.common.dependencies import qt_binary
from scripts.common.workflow import installer_engine
from scripts.common.packaging import publish_installer
from scripts.platforms.windows import toolchain
from scripts.platforms.windows import workspace as windows_workspace
from scripts.platforms.windows.qt_deploy import arm64_deployment_tools, finalize_arm64_deployment, stage_arm64_translations
from scripts.platforms.windows.patches.patch_core_windows_header_scope import (
    patch_core_source,
    patch_source as patch_core_windows_headers,
    resolve_miscellaneous_source,
)
from installer_runtime.common import locking

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.manivault-root').is_file())


class NativePlatformTests(unittest.TestCase):
    def context(self):
        return {'profile': 'example', 'project': {'Profile ID': 'example', 'App version': '1.2.3',
            'Display name': 'Example App', 'Build type': 'Release'}, 'repositories': []}

    def test_windows_dependency_validation_can_select_one_architecture(self):
        with patch.object(installer_engine, 'host', return_value='windows'):
            self.assertEqual(installer_engine.native_architectures({'Windows architectures': 'x64;arm64'}, 'arm64'), ['arm64'])
            self.assertEqual(installer_engine.native_architectures({'Windows architectures': 'x64'}, 'arm64'), ['arm64'])
            self.assertEqual(installer_engine.native_architectures({'Windows architectures': 'arm64'}, 'x64'), ['x64'])
            with self.assertRaisesRegex(ValueError, 'must be x64 or ARM64'):
                installer_engine.native_architectures({'Windows architectures': 'x64'}, 'x86')

    def test_windows_defaults_to_x64_and_keeps_arm64_opt_in(self):
        with patch.object(installer_engine, 'host', return_value='windows'):
            self.assertEqual(installer_engine.native_architectures({}), ['x64'])
        projects = json.loads((ROOT / 'installer_database/projects.json').read_text())['records']
        self.assertTrue(projects)
        for project in projects:
            architectures = set(str(project.get('Windows architectures') or 'x64').split(';'))
            self.assertIn('x64', architectures)
            self.assertLessEqual(architectures, {'x64', 'arm64'})
        project_form = (ROOT / 'ui/app.js').read_text(encoding='utf-8')
        self.assertIn('value: String(p["Windows architectures"] || "x64").split(";")', project_form)
        self.assertIn('["ARM 64-bit (ARM64)", "arm64"]', project_form)

    def test_project_and_executable_names_match_canonical_product_names(self):
        expected = {
            'cytosplore-viewer-2026': 'Cytosplore Viewer 2026',
            'cytosplore-viewer-master': 'Cytosplore Viewer Master',
            'cytosplore-patchseq-100': 'Cytosplore Patchseq Viewer',
            'cytosplore-patchseq-master': 'Cytosplore Patchseq Viewer Master',
            'cytosplore-viewer-500': 'Cytosplore Viewer 5.0',
            'manivault-151': 'ManiVault Studio 1.5.1',
            'manivault-master': 'ManiVault Studio Master',
            'cytosplore-evoviewer': 'Cytosplore EvoViewer',
        }
        projects = json.loads((ROOT / 'installer_database/projects.json').read_text())['records']
        configured = {project['Profile ID']: project for project in projects}
        self.assertEqual(set(configured), set(expected))
        for profile_id, product_name in expected.items():
            with self.subTest(profile=profile_id):
                self.assertEqual(configured[profile_id]['Display name'], product_name)
                self.assertEqual(configured[profile_id]['Executable name'], product_name)
        selector = (ROOT / 'ui/app.js').read_text(encoding='utf-8')
        self.assertNotIn('"Viewer 2026"', selector)
        self.assertNotIn('"Patchseq 1.0"', selector)
        self.assertIn('const displayName = project["Display name"] || id;', selector)

    def test_windows_fetchcontent_paths_are_short_and_architecture_isolated(self):
        root = Path('E:/a/long/checkout/path')
        x64 = windows_workspace.short_fetchcontent_path(root, 'cytosplore-evoviewer', 'x64', 'core')
        arm64 = windows_workspace.short_fetchcontent_path(root, 'cytosplore-evoviewer', 'arm64', 'core')
        x64_build = windows_workspace.short_cmake_build_path(root, 'cytosplore-evoviewer', 'x64', 'core')
        arm64_build = windows_workspace.short_cmake_build_path(root, 'cytosplore-evoviewer', 'arm64', 'core')
        self.assertLess(len(str(x64)), 24)
        self.assertLess(len(str(x64_build)), 24)
        self.assertNotEqual(x64, arm64)
        self.assertNotEqual(x64_build, arm64_build)

    def test_windows_arm64_projects_use_x64_qt_host_tools(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            context = self.context()
            context['project']['Windows architectures'] = 'x64;arm64'
            backend = native.Backend(context, system='windows', architecture_name='arm64', dry_run=True)
            options = backend.cmake_options(backend.install)
        host_kit = Path(directory) / 'libraries/qt-host/6.10.3/msvc2022_64'
        self.assertIn('-DQT_HOST_PATH=' + native.cmake_path(host_kit), options)
        self.assertIn('-DQT_HOST_PATH_CMAKE_DIR=' + native.cmake_path(host_kit / 'lib/cmake'), options)
        self.assertIn('-DQt6CoreTools_DIR=' + native.cmake_path(host_kit / 'lib/cmake/Qt6CoreTools'), options)

    def test_tsne_build_uses_managed_hdilib_instead_of_artifactory(self):
        context = self.context()
        context['repositories'] = [{'Repository': 't-SNE-Analysis', 'Group': 'plugin', 'Enabled': True}]
        backend = native.Backend(context, system='windows', dry_run=True)
        with patch.object(backend, 'configure_build') as configure:
            backend.build_project()
        options = configure.call_args.args[3]
        self.assertIn('-DMV_SNE_USE_ARTIFACTORY_LIBS=OFF', options)
        self.assertIn('-DHDILIB_ROOT=' + native.cmake_path(backend.hdi / 'lib/cmake/HDILib'), options)

    def test_hdf5_loader_uses_managed_native_dependencies(self):
        context = self.context()
        context['repositories'] = [{'Repository': 'HDF5Loader', 'Group': 'plugin', 'Enabled': True}]
        backend = native.Backend(context, system='windows', dry_run=True)
        with patch.object(backend, 'configure_build') as configure:
            backend.build_project()
        self.assertIn('-DMV_H5_USE_VCPKG=ON', configure.call_args.args[3])

    def test_vulkan_sdk_is_managed_on_macos_and_filtered_from_other_platforms(self):
        rows = json.loads((ROOT / 'installer_database/dependencies.json').read_text())['records']
        rows = [{**row, 'Enabled': row['Name'] == 'hdilib-vulkan'} for row in rows]
        with tempfile.TemporaryDirectory() as directory, patch.object(installer_engine, 'host', return_value='macos'):
            manifest = Path(directory) / 'dependencies.json'
            installer_engine.dependency_manifest(rows, manifest, {'Vulkan SDK version': '1.4.350.0'})
            items = json.loads(manifest.read_text())['dependencies']
        sdk = next(item for item in items if item['name'] == 'vulkan-sdk')
        self.assertTrue(sdk['enabled'])
        self.assertEqual(sdk['platforms'], ['macos'])
        self.assertEqual(sdk['artifacts'], [
            'libraries/vulkan/1.4.350.0/macOS/bin/glslc',
            'libraries/vulkan/1.4.350.0/macOS/include/vulkan/vulkan.h',
        ])
        self.assertFalse(native.selected_entries([sdk], system='windows'))
        self.assertEqual(native.selected_entries([sdk], system='macos'), [sdk])

    def test_vulkan_sdk_archive_download_has_stall_and_total_time_bounds(self):
        script = (ROOT / 'scripts/platforms/macos/dependencies/build_vulkan_sdk.sh').read_text(encoding='utf-8')
        for option in ('--connect-timeout 30', '--speed-limit 1024', '--speed-time 120', '--max-time 1800'):
            with self.subTest(option=option):
                self.assertIn(option, script)

    def test_macos_vulkan_consumers_use_cmake_findvulkan_from_sdk_environment(self):
        consumers = [
            ROOT / 'scripts/platforms/macos/dependencies/build_hdilibvulkan.sh',
            ROOT / 'scripts/platforms/macos/dependencies/build_kompute_universal.sh',
        ]
        for path in consumers:
            with self.subTest(script=path.name):
                content = path.read_text(encoding='utf-8')
                self.assertNotIn('Vulkan_DIR', content)
                self.assertIn('VULKAN_SDK', content)

    def test_custom_vulkan_sdk_path_remains_authoritative(self):
        rows = json.loads((ROOT / 'installer_database/dependencies.json').read_text())['records']
        rows = [{**row, 'Enabled': row['Name'] == 'hdilib-vulkan'} for row in rows]
        with tempfile.TemporaryDirectory() as directory, patch.object(installer_engine, 'host', return_value='macos'):
            manifest = Path(directory) / 'dependencies.json'
            installer_engine.dependency_manifest(rows, manifest, {
                'Vulkan SDK version': '1.4.350.0', 'Vulkan SDK directory': 'E:/custom/vulkan'
            })
            items = json.loads(manifest.read_text())['dependencies']
        self.assertNotIn('vulkan-sdk', {item['name'] for item in items})

    def test_macos_dependency_environment_uses_managed_vulkan_sdk(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(installer_engine, 'host', return_value='macos'), \
             patch.object(installer_engine, 'ROOT', Path(directory)), \
             patch.object(installer_engine, 'run_logged') as run:
            manifest = Path(directory) / 'dependencies.json'
            manifest.write_text(json.dumps({'dependencies': []}))
            installer_engine.install_dependencies(manifest, {'Profile ID': 'workspace'}, 'if-missing', [])
        env = run.call_args.kwargs['env']
        self.assertEqual(env['VULKAN_SDK_VERSION'], '1.4.350.0')
        self.assertEqual(env['VULKAN_SDK'], str((Path(directory) / 'libraries/vulkan/1.4.350.0/macOS').resolve()))

    def test_macos_project_build_receives_normalized_apple_toolchain(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(installer_engine, 'host', return_value='macos'), \
             patch('scripts.common.dependencies.vcpkg_backend.macos_compiler_environment',
                   return_value={**os.environ, 'SDKROOT': 'selected-sdk', 'CC': 'selected-clang'}) as normalize, \
             patch.object(installer_engine, 'run_logged') as run:
            env_file = Path(directory) / 'project.env'
            env_file.write_text('')
            installer_engine.build_project(env_file, True, [])
        normalize.assert_called_once()
        self.assertEqual(run.call_args.kwargs['env']['SDKROOT'], 'selected-sdk')
        self.assertEqual(run.call_args.kwargs['env']['CC'], 'selected-clang')

    def test_windows_backend_allows_unselected_architecture_for_dependencies_only(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            context = self.context()
            context['project']['Windows architectures'] = 'x64'
            with self.assertRaisesRegex(ValueError, 'Include this computer'):
                native.Backend(context, system='windows', architecture_name='arm64')
            backend = native.Backend(context, system='windows', architecture_name='arm64',
                                     allow_unselected_architecture=True)
            self.assertEqual(backend.arch, 'arm64')

    def test_windows_arm64_deployment_uses_x64_host_tools_and_target_qt_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target_qt = root / 'qt/6.10.3/msvc2022_arm64'
            host_qt = root / 'qt/6.10.3/msvc2022_64'
            (host_qt / 'bin').mkdir(parents=True)
            for name in ('windeployqt.exe', 'qtpaths.exe'):
                (host_qt / 'bin' / name).touch()
            (host_qt / 'bin' / 'lrelease.exe').touch()
            deploy, qtpaths, tool_dir = arm64_deployment_tools(root / 'build', target_qt, host_qt)
            self.assertEqual(deploy, host_qt / 'bin/windeployqt.exe')
            self.assertIn(f'Prefix={target_qt.resolve().as_posix()}', (tool_dir / 'arm64-qt.conf').read_text())
            config = (tool_dir / 'arm64-qt.conf').read_text()
            self.assertIn(f'Binaries={(target_qt / "bin").resolve().as_posix()}', config)
            self.assertIn(f'LibraryExecutables={(target_qt / "bin").resolve().as_posix()}', config)
            self.assertIn(f'--qtconf "{tool_dir / "arm64-qt.conf"}" %*', qtpaths.read_text())

    def test_windows_arm64_deployment_uses_prebuilt_target_translations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            translations = root / 'qt/translations'
            (translations / 'qtwebengine_locales').mkdir(parents=True)
            for name in ('qt_ar.qm', 'qt_zh_CN.qm', 'qt_help_ar.qm', 'qtbase_ar.qm'):
                (translations / name).write_bytes(name.encode())
            locale = translations / 'qtwebengine_locales/en-US.pak'
            locale.write_bytes(b'locale')
            stage = root / 'stage'

            stage_arm64_translations(stage, root / 'qt')

            deployed = stage / 'translations'
            self.assertEqual((deployed / 'qt_ar.qm').read_bytes(), b'qt_ar.qm')
            self.assertEqual((deployed / 'qt_zh_CN.qm').read_bytes(), b'qt_zh_CN.qm')
            self.assertFalse((deployed / 'qt_help_ar.qm').exists())
            self.assertFalse((deployed / 'qtbase_ar.qm').exists())
            self.assertEqual((deployed / 'qtwebengine_locales/en-US.pak').read_bytes(), b'locale')

    def test_windows_arm64_deployment_restores_target_webengine_process(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target_bin = root / 'qt/bin'
            stage = root / 'stage'
            target_bin.mkdir(parents=True)
            stage.mkdir()
            process = target_bin / 'QtWebEngineProcess.exe'
            process.write_bytes(b'ARM64 QtWebEngine process')
            (stage / process.name).write_bytes(b'x64 host QtWebEngine process')
            (stage / 'icuuc.dll').write_bytes(b'x64 host ICU')
            finalize_arm64_deployment(stage, root / 'qt')
            self.assertEqual((stage / process.name).read_bytes(), process.read_bytes())
            self.assertFalse((stage / 'icuuc.dll').exists())

    def test_windows_core_patch_keeps_sdk_headers_outside_namespaces(self):
        source_text = '''#include <exception>\n\nnamespace mv::util\n{\n#ifdef Q_OS_WIN\n\n#include <windows.h>\n#include <psapi.h>\n\n    MemoryStats getMemoryStats()\n    {\n        return {};\n    }\n#endif\n}\n'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'Miscellaneous.cpp'
            source.write_text(source_text, encoding='utf-8')
            self.assertTrue(patch_core_windows_headers(source))
            patched = source.read_text(encoding='utf-8')
            self.assertLess(patched.index('#include <windows.h>'), patched.index('namespace mv::util'))
            self.assertNotIn('namespace mv::util\n{\n#ifdef Q_OS_WIN\n\n#include <windows.h>', patched)
            self.assertFalse(patch_core_windows_headers(source))

    def test_windows_core_patch_resolves_supported_source_layouts(self):
        source_text = '''#include <exception>\n\nnamespace mv::util\n{\n#ifdef Q_OS_WIN\n\n#include <windows.h>\n#include <psapi.h>\n\n    MemoryStats getMemoryStats()\n    {\n        return {};\n    }\n#endif\n}\n'''
        layouts = (
            Path('src/lib/util/Miscellaneous.cpp'),
            Path('ManiVault/src/util/Miscellaneous.cpp'),
        )
        for layout in layouts:
            with self.subTest(layout=layout.as_posix()), tempfile.TemporaryDirectory() as directory:
                core_root = Path(directory)
                source = core_root / layout
                source.parent.mkdir(parents=True)
                source.write_text(source_text, encoding='utf-8')
                self.assertEqual(resolve_miscellaneous_source(core_root), source)
                self.assertTrue(patch_core_source(core_root))
                self.assertFalse(patch_core_source(core_root))

    def test_windows_core_patch_reports_unknown_source_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(FileNotFoundError, 'Supported source layouts'):
                resolve_miscellaneous_source(Path(directory))

    def test_emit_does_not_abort_on_legacy_console_encoding(self):
        class LegacyConsole:
            encoding = 'cp1252'
            def __init__(self): self.text = ''
            def write(self, text):
                text.encode(self.encoding)
                self.text += text
            def flush(self): pass

        console = LegacyConsole()
        with patch.object(installer_engine.sys, 'stdout', console):
            installer_engine.emit('🌐 installer status')
        self.assertIn('? installer status', console.text)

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
        self.assertEqual(target_architecture('windows'), architecture())

    def test_windows_arm64_uses_the_native_qt_repository_with_webengine(self):
        self.assertEqual(qt_binary.qt_architecture('windows', 'arm64'), 'win64_msvc2022_arm64')
        self.assertEqual(qt_binary.qt_install_folder('windows', 'arm64'), 'msvc2022_arm64')
        with tempfile.TemporaryDirectory() as directory:
            libraries = Path(directory)
            python = libraries / '.tools/aqtinstall/Scripts/python.exe'
            python.parent.mkdir(parents=True)
            python.touch()
            commands = []
            environments = []

            def run(command, **kwargs):
                commands.append(command)
                environments.append(kwargs.get('env', {}))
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
            install_environment = environments[commands.index(install)]
            aqt_upgrade = next(command for command in commands if qt_binary.AQT_SOURCE in command)
            self.assertIn(qt_binary.AQT_SOURCE, aqt_upgrade)
            self.assertIn('windows_arm64', install)
            self.assertIn('win64_msvc2022_arm64', install)
            self.assertIn('qtwebengine', install)
            self.assertNotIn('win64_msvc2022_arm64_cross_compiled', install)
            self.assertEqual(install_environment['AQT_CONFIG'],
                             str(Path(qt_binary.__file__).with_name('aqt.ini')))
            aqt_config = Path(install_environment['AQT_CONFIG']).read_text(encoding='utf-8')
            self.assertIn('response_timeout: 45', aqt_config)
            self.assertIn('https://mirrors.20i.com', aqt_config)
            self.assertTrue(qt_binary.kit_is_ready(libraries, 'windows', 'arm64', '6.10.3'))

    def test_linux_ci_baseline_matches_the_native_glibc_version(self):
        context = self.context()
        with patch.object(native, 'target_architecture', return_value='x64'), \
             patch.object(native.shutil, 'which', return_value='/tool'), \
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

    def test_windows_project_prepares_centrally_patched_umap_declarations(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(native, 'ROOT', Path(directory)):
            root = Path(directory)
            declarations = root / 'sources/example/UMAP-Plugin/cmake/GetExternalDependencies.cmake'
            declarations.parent.mkdir(parents=True)
            declarations.write_text('')
            (declarations.parent.parent / 'CMakeLists.txt').write_text('')
            context = self.context()
            context['repositories'] = [{'Repository': 'UMAP-Plugin', 'Group': 'plugin'}]
            backend = native.Backend(context, system='windows', architecture_name='x64')
            commands = []
            with patch.object(backend, 'check'), patch.object(backend, 'run', side_effect=commands.append), \
                 patch.object(backend, 'configure_build'):
                backend.build_project()
            prepare = next(command for command in commands
                           if Path(str(command[1])).name == 'prepare_umap_cmake_declarations.py')
            self.assertEqual(Path(prepare[2]), declarations)
            self.assertIn('--project', prepare)
            self.assertEqual(prepare[prepare.index('--project') + 1], 'example')

    def test_windows_arm64_uses_supported_vulkan_loader_c_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.manivault-root').touch()
            (root / 'libraries/native/windows-arm64').mkdir(parents=True)
            vcpkg_port = root / 'vcpkg/ports/vulkan-loader'
            vcpkg_port.mkdir(parents=True)
            (vcpkg_port / 'portfile.cmake').write_text(
                'vcpkg_cmake_configure(\n OPTIONS\n'
                '   -DBUILD_TESTS:BOOL=OFF\n   ${FEATURE_OPTIONS}\n)\n', encoding='utf-8')
            (vcpkg_port / 'vcpkg.json').write_text('{"name":"vulkan-loader"}\n', encoding='utf-8')
            with patch.object(native, 'ROOT', root):
                context = self.context()
                context['project']['Windows architectures'] = 'x64;arm64'
                backend = native.Backend(context, system='windows', architecture_name='arm64')
                overlay = backend.prepare_overlays(root / 'vcpkg', [])
            self.assertIn('-DUSE_MASM:BOOL=OFF', (overlay / 'vulkan-loader/portfile.cmake').read_text())
            self.assertTrue((overlay / 'vulkan-loader/vcpkg.json').is_file())

    def test_windows_arm64_qt_addons_use_x64_host_tools(self):
        entries = native.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        qads = [entry for entry in entries if entry['name'] == 'qads']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.manivault-root').touch()
            (root / 'libraries/native/windows-arm64').mkdir(parents=True)
            vcpkg_port = root / 'vcpkg/ports/vulkan-loader'
            vcpkg_port.mkdir(parents=True)
            (vcpkg_port / 'portfile.cmake').write_text(
                'vcpkg_cmake_configure(\n OPTIONS\n'
                '   -DBUILD_TESTS:BOOL=OFF\n   ${FEATURE_OPTIONS}\n)\n', encoding='utf-8')
            (vcpkg_port / 'vcpkg.json').write_text('{"name":"vulkan-loader"}\n', encoding='utf-8')
            helper = root / 'scripts/common/dependencies'
            helper.mkdir(parents=True)
            shutil.copy2(ROOT / 'scripts/common/dependencies/patch_qt6_private_target.py', helper)
            with patch.object(native, 'ROOT', root):
                context = self.context()
                context['project']['Windows architectures'] = 'x64;arm64'
                backend = native.Backend(context, system='windows', architecture_name='arm64')
                overlay = backend.prepare_overlays(root / 'vcpkg', qads)
            portfile = (overlay / 'qt-advanced-docking-system/portfile.cmake').read_text()
            host_prefix = str(root / 'libraries/qt-host/6.10.3/msvc2022_64').replace('\\', '/')
            self.assertIn('-DQT_HOST_PATH="' + host_prefix + '"', portfile)
            self.assertIn('-DQt6CoreTools_DIR="' + host_prefix + '/lib/cmake/Qt6CoreTools"', portfile)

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

    def test_windows_core_preview_does_not_require_an_installed_core(self):
        context = self.context()
        context['repositories'] = [{'Repository': 'core', 'Group': 'core'}]
        backend = native.Backend(context, system='windows', dry_run=True)
        with patch.object(backend, 'configure_build') as configure, \
             patch.object(backend, 'release_runtime_for_plugins') as runtime_patch:
            backend.build_project()
        configure.assert_called_once()
        runtime_patch.assert_not_called()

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

    def test_qt_ads_private_gui_compatibility_patch_stays_unix_only(self):
        patch_script = ROOT / 'scripts/common/dependencies/patch_qt6_private_target.py'
        with tempfile.TemporaryDirectory() as directory:
            cmake = Path(directory) / 'CMakeLists.txt'
            cmake.write_text(
                'if(UNIX AND NOT APPLE\n'
                '   AND QT_VERSION_MAJOR STREQUAL "6"\n'
                '   AND QT_VERSION_MINOR GREATER_EQUAL 9)\n'
                '  list(APPEND ads_DEP_LIBS GuiPrivate)\n'
                'endif()\n'
                'if(UNIX AND NOT APPLE AND QT_VERSION_MAJOR STREQUAL "6")\n'
                '  target_link_libraries(ads PRIVATE Qt6::GuiPrivate)\n'
                'endif()\n', encoding='utf-8')
            command = [sys.executable, str(patch_script), str(cmake)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            patched = cmake.read_text(encoding='utf-8')
            self.assertIn('if(UNIX\n   AND QT_VERSION_MAJOR', patched)
            self.assertIn('if(UNIX AND QT_VERSION_MAJOR STREQUAL "6")', patched)
            self.assertNotIn('if(QT_VERSION_MAJOR STREQUAL "6")', patched)
            subprocess.run(command, check=True, capture_output=True, text=True)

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
                config = Path(command[command.index('--config') + 1]).read_text()
                cpack_directory = Path(config.split('set(CPACK_PACKAGE_DIRECTORY [==[', 1)[1].split(']==]', 1)[0])
                target = cpack_directory / 'example_v1.2.3_windows_x64.exe'
                target.write_bytes(b'installer')
            artwork = (Path(directory) / 'icon.ico', Path(directory) / 'sidebar.bmp', Path(directory) / 'header.bmp')
            with patch.object(backend, 'run', side_effect=run), patch.object(backend, 'prepare_windows_artwork', return_value=artwork), patch('scripts.platforms.windows.toolchain.nsis', return_value='makensis.exe'):
                backend.windows_package(stage, 'Example App.exe')
            self.assertEqual((backend.output / 'example_v1.2.3_windows_x64.exe').read_bytes(), b'installer')
            config = (backend.build / 'CPackConfig.cmake').read_text()
            cpack_directory = Path(config.split('set(CPACK_PACKAGE_DIRECTORY [==[', 1)[1].split(']==]', 1)[0])
            self.assertNotEqual(cpack_directory, backend.build / 'package-output')
            self.assertFalse(cpack_directory.exists(), 'temporary CPack staging directory should be cleaned after packaging')
            if os.name == 'nt':
                staged_asset = cpack_directory / '_CPack_Packages/NSIS/example_v1.2.3_windows_x64/Customization/assets/Brainscapes.png'
                self.assertLess(len(str(staged_asset)), 260, 'NSIS source path must stay below MAX_PATH')
            self.assertIn('CPACK_NSIS_DISPLAY_NAME', config)
            self.assertIn('[==[Example App]==]', config)
            self.assertIn('CPACK_NSIS_MUI_FINISHPAGE_RUN', config)
            self.assertIn('[==[Example App.exe]==]', config)
            self.assertIn('$DESKTOP/Example App.lnk', config)

    def test_jupyter_python_runtime_is_staged_with_its_license(self):
        with tempfile.TemporaryDirectory(prefix='Jupyter Python Runtime ') as directory:
            root = Path(directory)
            runtime = root / 'python'
            stage = root / 'stage'
            plugin = stage / 'PluginDependencies/JupyterLauncher/bin/JupyterPlugin312_p0.6.2_c1.5.0.dll'
            runtime.mkdir()
            plugin.parent.mkdir(parents=True)
            (runtime / 'python312.dll').write_bytes(b'python-runtime')
            (runtime / 'LICENSE.txt').write_text('Python Software Foundation License')
            plugin.write_bytes(b'plugin')

            staged = native.stage_jupyter_python_runtime(stage, runtime)

            self.assertEqual(staged, [stage / 'python312.dll'])
            self.assertEqual((stage / 'python312.dll').read_bytes(), b'python-runtime')
            self.assertEqual(
                (stage / 'licenses/Python-3.12/LICENSE.txt').read_text(),
                'Python Software Foundation License',
            )

    def test_windows_runtime_scan_searches_nested_plugin_folders(self):
        with tempfile.TemporaryDirectory(prefix='Windows Runtime Scan ') as directory, patch.object(native, 'ROOT', Path(directory)):
            backend = native.Backend(self.context(), system='windows')
            stage = backend.build / 'stage'
            plugin_dirs = [stage / 'Plugins', stage / 'PluginDependencies/JupyterLauncher/bin']
            for folder in plugin_dirs:
                folder.mkdir(parents=True)
                (folder / 'fixture.dll').write_bytes(b'fixture')

            with patch.object(backend, 'run') as run:
                backend.runtime_dependencies(stage, 'Example App.exe')

            script = (backend.build / 'deploy-runtime.cmake').read_text()
            self.assertIn('if(POLICY CMP0207)', script)
            self.assertIn('cmake_policy(SET CMP0207 NEW)', script)
            for folder in plugin_dirs:
                self.assertIn(folder.as_posix(), script)
            self.assertIn(Path(sys.base_prefix).as_posix(), script)
            run.assert_called_once()

    def test_windows_universal_installer_has_native_shortcuts_and_finish_launcher(self):
        with tempfile.TemporaryDirectory(prefix='Universal Package With Spaces ') as directory, patch.object(native, 'ROOT', Path(directory)):
            backend = native.Backend(self.context(), system='windows')
            stage = backend.build / 'stage'
            for architecture in ('x64', 'arm64'):
                payload = stage / architecture
                payload.mkdir(parents=True)
                (payload / 'Example App.exe').write_bytes(b'executable')

            observed = {}
            def run(command, **kwargs):
                config = Path(command[command.index('--config') + 1]).read_text()
                cpack_directory = Path(config.split('set(CPACK_PACKAGE_DIRECTORY [==[', 1)[1].split(']==]', 1)[0])
                target = cpack_directory / 'example_v1.2.3_windows_universal.exe'
                target.write_bytes(b'installer')
                launchers = list(backend.build.parent.glob('windows-package-stage-*/LaunchApplication.cmd'))
                self.assertEqual(len(launchers), 1)
                observed['launcher'] = launchers[0].read_text()

            artwork = (Path(directory) / 'icon.ico', Path(directory) / 'sidebar.bmp', Path(directory) / 'header.bmp')
            with patch.object(backend, 'run', side_effect=run), patch.object(backend, 'prepare_windows_artwork', return_value=artwork), patch('scripts.platforms.windows.toolchain.nsis', return_value='makensis.exe'):
                backend.windows_package({'x64': (stage / 'x64', 'Example App.exe'), 'arm64': (stage / 'arm64', 'Example App.exe')})

            config = (backend.build / 'CPackConfig.cmake').read_text()
            self.assertIn('[==[LaunchApplication.cmd]==]', config)
            self.assertIn('$DESKTOP/Example App.lnk', config)
            cpack_directory = Path(config.split('set(CPACK_PACKAGE_DIRECTORY [==[', 1)[1].split(']==]', 1)[0])
            if os.name == 'nt':
                staged_asset = cpack_directory / '_CPack_Packages/NSIS/example_v1.2.3_windows_universal/x64/Customization/assets/Brainscapes.png'
                self.assertLess(len(str(staged_asset)), 260, 'universal NSIS source path must stay below MAX_PATH')
            launcher = observed['launcher']
            self.assertIn('PROCESSOR_ARCHITEW6432', launcher)
            self.assertIn('arm64\\Example App.exe', launcher)
            self.assertIn('x64\\Example App.exe', launcher)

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

    @unittest.skipUnless(os.name == 'nt', 'Windows-only short vcpkg workspace')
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
            self.assertFalse(native.installed_entry(entry, [entry], Path(directory), 'windows', 'x64'))
            info = backend.state / 'installed/vcpkg/info'; info.mkdir(parents=True)
            record = info / ('lz4_1.9.4_' + backend.triplet + '.list'); record.touch()
            self.assertTrue(native.installed_entry(entry, [entry], Path(directory), 'windows', 'x64'))
            record.unlink()
            self.assertFalse(native.installed_entry(entry, [entry], Path(directory), 'windows', 'x64'))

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
