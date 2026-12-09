import os
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())
spec = importlib.util.spec_from_file_location('vcpkg_backend_test', ROOT / 'scripts/common/dependencies/vcpkg_backend.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
qt_spec = importlib.util.spec_from_file_location('qt_binary_test', ROOT / 'scripts/common/dependencies/qt_binary.py')
qt_backend = importlib.util.module_from_spec(qt_spec)
qt_spec.loader.exec_module(qt_backend)
native_spec = importlib.util.spec_from_file_location('native_backend_test', ROOT / 'scripts/common/native_backend.py')
native_backend = importlib.util.module_from_spec(native_spec)
native_spec.loader.exec_module(native_backend)


class VcpkgBackendTests(unittest.TestCase):
    def test_macos_vcpkg_pins_the_active_apple_compiler_and_clears_foreign_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            developer = root / 'Developer'; developer.mkdir()
            compiler = root / 'clang'; compiler.touch()
            compilerxx = root / 'clang++'; compilerxx.touch()
            linker = root / 'ld'; linker.touch()
            sdk = root / 'MacOSX.sdk'; sdk.mkdir()
            environment = {'CC': 'brew-clang', 'CXX': 'brew-clang++',
                           'CFLAGS': '-arch x86_64', 'CXXFLAGS': '-arch x86_64',
                           'CPPFLAGS': '-isysroot /stale/sdk', 'LDFLAGS': '-L/stale',
                           'KEEP_ME': 'preserved'}
            discovered_tools = [str(path) + '\n' for path in (developer, compiler, compilerxx, linker, sdk)]
            with patch.object(backend.sys, 'platform', 'darwin'), \
                 patch.object(backend.subprocess, 'check_output', side_effect=discovered_tools), \
                 patch.object(backend.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
                result = backend.macos_compiler_environment(environment)
            self.assertEqual(result['DEVELOPER_DIR'], str(developer))
            self.assertEqual(result['CC'], str(compiler))
            self.assertEqual(result['CXX'], str(compilerxx))
            self.assertEqual(result['LD'], str(linker))
            self.assertEqual(result['SDKROOT'], str(sdk))
            self.assertEqual(result['CMAKE_OSX_SYSROOT'], str(sdk))
            self.assertEqual(result['KEEP_ME'], 'preserved')
            for variable in ('CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS'):
                self.assertNotIn(variable, result)

    def test_macos_vcpkg_rejects_an_unusable_active_compiler(self):
        with patch.object(backend.sys, 'platform', 'darwin'), \
             patch.object(backend.subprocess, 'check_output', side_effect=FileNotFoundError('xcrun')):
            with self.assertRaisesRegex(RuntimeError, 'Install or select Xcode Command Line Tools'):
                backend.macos_compiler_environment({})

    def test_macos_compiler_falls_back_to_an_installed_link_compatible_xcode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            broken = root / 'CommandLineTools'; broken.mkdir()
            working = root / 'Xcode.app/Contents/Developer'; working.mkdir(parents=True)
            paths = []
            for label in ('clang', 'clang++', 'ld', 'MacOSX.sdk'):
                path = root / label
                if label.endswith('.sdk'):
                    path.mkdir()
                else:
                    path.touch()
                paths.append(str(path) + '\n')

            def probe(command, **kwargs):
                if kwargs['env']['DEVELOPER_DIR'] == str(broken):
                    raise subprocess.CalledProcessError(1, command, stderr='unknown SDK architecture')
                return subprocess.CompletedProcess(command, 0)

            with patch.object(backend.sys, 'platform', 'darwin'), \
                 patch.object(backend.Path, 'glob', return_value=[working]), \
                 patch.object(backend.subprocess, 'check_output',
                              side_effect=[str(working) + '\n', *paths, *paths]), \
                 patch.object(backend.subprocess, 'run', side_effect=probe):
                result = backend.macos_compiler_environment({'DEVELOPER_DIR': str(broken)})
            self.assertEqual(result['DEVELOPER_DIR'], str(working))

    def test_arm64_qt_host_tools_use_the_small_pinned_x64_base_kit(self):
        with tempfile.TemporaryDirectory() as directory:
            libraries = Path(directory)
            target_kit = qt_backend.kit_path(libraries, 'windows', 'x64', '6.10.3')
            target_kit.mkdir(parents=True)
            target_marker = target_kit / 'full-target-kit.marker'
            target_marker.write_text('preserve the complete x64 target kit')
            python = qt_backend._python(libraries / '.tools/aqtinstall')
            python.parent.mkdir(parents=True)
            python.touch()
            commands = []

            def run(command, **kwargs):
                commands.append(command)
                if '-c' in command:
                    return subprocess.CompletedProcess(command, 0, qt_backend.AQT_VERSION, '')
                kit = qt_backend.qt_host_tools_path(libraries, '6.10.3')
                (kit / 'lib/cmake/Qt6').mkdir(parents=True, exist_ok=True)
                (kit / 'lib/cmake/Qt6/Qt6Config.cmake').touch()
                core_tools = kit / 'lib/cmake/Qt6CoreTools'
                core_tools.mkdir(parents=True, exist_ok=True)
                (core_tools / 'Qt6CoreToolsConfig.cmake').touch()
                (kit / 'bin').mkdir(parents=True, exist_ok=True)
                for tool in ('moc', 'rcc', 'uic', 'windeployqt', 'qtpaths'):
                    (kit / 'bin' / (tool + '.exe')).touch()
                return subprocess.CompletedProcess(command, 0, '', '')

            with patch.object(qt_backend.subprocess, 'run', side_effect=run):
                kit = qt_backend.install_qt_host_tools(libraries, '6.10.3')
                again = qt_backend.install_qt_host_tools(libraries, '6.10.3')

            self.assertEqual(kit, again)
            self.assertTrue(qt_backend.qt_host_tools_ready(libraries, '6.10.3'))
            install = next(command for command in commands if 'install-qt' in command)
            self.assertIn('win64_msvc2022_64', install)
            self.assertEqual(install[install.index('--archives') + 1], 'qtbase')
            self.assertNotIn('--modules', install)
            self.assertNotIn('qtwebengine', install)
            self.assertEqual(target_marker.read_text(), 'preserve the complete x64 target kit')

    def test_windows_spirv_tools_overlay_runs_compatibility_script(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            vcpkg = root / 'vcpkg'
            port = vcpkg / 'ports/spirv-tools'
            port.mkdir(parents=True)
            portfile = port / 'portfile.cmake'
            portfile.write_text(
                'vcpkg_find_acquire_program(PYTHON3)\n'
                'vcpkg_cmake_configure(SOURCE_PATH "${SOURCE_PATH}")\n'
            )
            builder = native_backend.Backend.__new__(native_backend.Backend)
            builder.state = root / 'state'
            builder.state.mkdir()
            builder.system = 'windows'
            builder.arch = 'x64'

            overlay = builder.prepare_overlays(vcpkg, [])
            overlay_port = overlay / 'spirv-tools'
            updated_portfile = (overlay_port / 'portfile.cmake').read_text()

            self.assertIn(
                '"${CMAKE_CURRENT_LIST_DIR}/patch_spirv_tools_werror.py"',
                updated_portfile,
            )
            self.assertLess(
                updated_portfile.index('vcpkg_find_acquire_program(PYTHON3)'),
                updated_portfile.index('patch_spirv_tools_werror.py'),
            )
            self.assertLess(
                updated_portfile.index('patch_spirv_tools_werror.py'),
                updated_portfile.index('vcpkg_cmake_configure'),
            )
            self.assertTrue((overlay_port / 'patch_spirv_tools_werror.py').is_file())
            self.assertNotIn('spirv-tools-msvc-respect-werror.patch', updated_portfile)

    def test_windows_spirv_tools_patch_respects_source_indentation(self):
        patch_script = ROOT / 'scripts/platforms/windows/patches/patch_spirv_tools_werror.py'
        source_template = """\
elseif(MSVC)
{indent}set(SPIRV_WARNINGS -D_CRT_SECURE_NO_WARNINGS -D_SCL_SECURE_NO_WARNINGS /wd4800 /wd4819 /wd4251 /wd4848 /W2 /WX)

{indent}if(${{SPIRV_WERROR}})
"""
        with tempfile.TemporaryDirectory() as directory:
            source_file = Path(directory) / 'CMakeLists.txt'
            for indentation in ('  ', '    ', '      '):
                source_file.write_text(source_template.format(indent=indentation))
                result = subprocess.run(
                    [sys.executable, str(patch_script), str(source_file)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                patched = source_file.read_text()
                self.assertIn(f'{indentation}set(SPIRV_WARNINGS -D_CRT_SECURE_NO_WARNINGS -D_SCL_SECURE_NO_WARNINGS /wd4800 /wd4819 /wd4251 /wd4848 /W2)', patched)
                self.assertIn(f'{indentation}if(${{SPIRV_WERROR}})', patched)

    def test_ports_preserve_versions_dependencies_and_external_hdilib(self):
        entries = backend.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        with tempfile.TemporaryDirectory() as directory:
            overlay = backend.prepare_ports(ROOT, Path(directory), entries, '6.10.3')
            self.assertFalse((overlay / 'mv-hdilib-vulkan').exists())
            for entry in entries:
                if entry['name'] == 'hdilib-vulkan':
                    continue
                manifest = json.loads((overlay / ('mv-' + entry['name']) / 'vcpkg.json').read_text())
                self.assertEqual(manifest['version-string'], entry['version'])
                self.assertTrue(all('mv-' + name in manifest['dependencies'] for name in entry['requires']))
            self.assertIn('mv-qt', json.loads((overlay / 'mv-qads/vcpkg.json').read_text())['dependencies'])
            plan = json.loads((overlay / 'mv-qt/recipe/plan.json').read_text())
            self.assertEqual([Path(value).as_posix() for value in plan['outputs']], ['qt/6.10.3/macos'])
            aqt_config = overlay / 'mv-qt/recipe/scripts/common/dependencies/aqt.ini'
            self.assertTrue(aqt_config.is_file())
            self.assertIn('https://mirrors.20i.com', aqt_config.read_text(encoding='utf-8'))
            contents = (overlay / 'mv-lz4/portfile.cmake').read_text()
            self.assertNotIn(str(ROOT), contents)

    @unittest.skipIf(os.name == "nt", "Mac package symlink layout")
    def test_publish_replaces_symlinks_and_preserves_previous_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            libraries = Path(directory) / 'libraries'
            installed = Path(directory) / 'installed'
            overlay = Path(directory) / 'ports'
            relative = Path('lz4-1.9.4/build_universal')
            source = installed / 'share/manivault' / relative
            (source / 'lib').mkdir(parents=True)
            (source / 'lib/liblz4.1.dylib').write_text('new')
            (source / 'lib/liblz4.dylib').symlink_to('liblz4.1.dylib')
            old = libraries / relative / 'lib'
            old.mkdir(parents=True)
            (old / 'liblz4.1.dylib').write_text('old')
            (old / 'liblz4.dylib').symlink_to('liblz4.1.dylib')
            (overlay / 'mv-lz4/recipe').mkdir(parents=True)
            (overlay / 'mv-lz4/recipe/plan.json').write_text(json.dumps({'outputs': [str(relative)]}))
            backend.publish(installed, libraries, ['lz4'], overlay)
            self.assertEqual((old / 'liblz4.dylib').read_text(), 'new')
            self.assertTrue((old / 'liblz4.dylib').is_symlink())
            backups = list((libraries / '.vcpkg/previous').rglob('liblz4.1.dylib'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(), 'old')
            backend.publish(installed, libraries, ['lz4'], overlay)
            self.assertEqual(len(list((libraries / '.vcpkg/previous').rglob('liblz4.1.dylib'))), 1)

    def test_nested_prerequisites_are_published_before_selected_library(self):
        entries = [{'name': 'leaf', 'requires': ['middle']},
                   {'name': 'middle', 'requires': ['base']}, {'name': 'base', 'requires': []}]
        self.assertEqual(backend.dependency_order('leaf', entries), ['base', 'middle', 'leaf'])
        self.assertEqual(backend.dependency_order('qads', [
            {'name': 'qt', 'requires': []}, {'name': 'qads', 'requires': ['qt']}]), ['qt', 'qads'])

    def test_missing_prerequisites_and_cycles_are_explicit(self):
        with self.assertRaisesRegex(ValueError, 'Unknown prerequisite: absent'):
            backend.dependency_order('test', [{'name': 'test', 'requires': ['absent']}])
        with self.assertRaisesRegex(ValueError, 'cycle'):
            backend.dependency_order('a', [{'name': 'a', 'requires': ['b']}, {'name': 'b', 'requires': ['a']}])

    def test_hdilib_prerequisites_stay_managed_but_hdilib_stays_external(self):
        entries = backend.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        ordered = backend.dependency_order('hdilib-vulkan', entries)
        self.assertNotIn('hdilib-vulkan', ordered)
        self.assertLess(ordered.index('lz4'), ordered.index('flann'))
        self.assertLess(ordered.index('qt'), ordered.index('qads'))
        self.assertLess(ordered.index('fmt'), ordered.index('kompute'))

    @unittest.skipIf(os.name == "nt", "Unix recipe fixture")
    def test_recipe_refreshes_stale_prerequisite_links_and_preserves_versions(self):
        from unittest.mock import patch
        import subprocess
        spec = importlib.util.spec_from_file_location('vcpkg_recipe_test', ROOT / 'scripts/common/dependencies/vcpkg_recipe.py')
        recipe_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(recipe_module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / 'recipe'
            (recipe / 'scripts/common/dependencies').mkdir(parents=True)
            (recipe / 'scripts/common/dependencies/build_test.sh').write_text('''#!/bin/bash
set -eu
[ "$DEPENDENCY_VERSION" = 1.2.3 ]
[ -d "$LIBRARIES_ROOT/base/install" ]
mkdir -p "$LIBRARIES_ROOT/sample/install/lib"
printf binary > "$LIBRARIES_ROOT/sample/install/lib/libsample.dylib"
''')
            (recipe / 'plan.json').write_text(json.dumps({'name': 'sample', 'version': '1.2.3', 'linkage': 'shared',
                'script': 'build_test.sh', 'versions': {}, 'qt_version': None, 'outputs': ['sample/install']}))
            buildtrees, installed, package = root / 'buildtrees', root / 'installed', root / 'package'
            (installed / 'share/manivault/base/install').mkdir(parents=True)
            libraries = buildtrees / 'universal/libraries'
            libraries.mkdir(parents=True)
            (libraries / 'base').symlink_to(root / 'missing-old-triplet', target_is_directory=True)
            actual_run = subprocess.run
            lipo_commands = []
            def run(command, **kwargs):
                if command[0] == 'lipo':
                    lipo_commands.append(command)
                    return subprocess.CompletedProcess(command, 0)
                return actual_run(command, **kwargs)
            with patch.object(recipe_module.subprocess, 'run', side_effect=run):
                recipe_module.build(recipe, buildtrees, package, installed)
            self.assertEqual((package / 'share/manivault/sample/install/lib/libsample.dylib').read_text(), 'binary')
            self.assertEqual((libraries / 'base').resolve(), (installed / 'share/manivault/base').resolve())
            self.assertEqual([command[2:] for command in lipo_commands],
                             [['-verify_arch', 'x86_64'], ['-verify_arch', 'arm64']])

    def test_runtime_outputs_are_included_and_nested_prefixes_are_deduplicated(self):
        roots = backend.output_roots({'name': 'custom', 'artifacts': ['libraries/custom/install/lib/libcustom.a'],
            'runtimeArtifacts': ['libraries/custom/runtime/libcustom.dylib', 'libraries/custom/install/plugins']})
        self.assertEqual(roots, [Path('custom/install'), Path('custom/runtime')])

    @unittest.skipIf(os.name == "nt", "Mac package symlink layout")
    def test_fmt_keeps_the_prefix_expected_by_unmodified_hdilib(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installed, libraries, overlay = root / 'installed', root / 'libraries', root / 'ports'
            relative = Path('fmt-11.1.4/build_universal')
            (installed / 'share/manivault' / relative).mkdir(parents=True)
            (overlay / 'mv-fmt/recipe').mkdir(parents=True)
            (overlay / 'mv-fmt/recipe/plan.json').write_text(json.dumps({'outputs': [str(relative)]}))
            backend.publish(installed, libraries, ['fmt'], overlay)
            self.assertEqual((libraries / 'fmt/install_universal').resolve(), (libraries / relative).resolve())

    def test_explicit_and_implicit_default_settings_have_the_same_cache_inputs(self):
        from unittest.mock import patch
        entries = backend.manifest_data(ROOT / 'installer_database/dependencies.json')['dependencies']
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(backend.os.environ, {}, clear=True):
                first = backend.prepare_ports(ROOT, Path(directory) / 'implicit', entries, '6.10.3')
            with patch.dict(backend.os.environ, {'DEPENDENCY_BUILD_TYPE': 'Release',
                    'DEPENDENCY_ARCHS': 'x86_64;arm64', 'DEPENDENCY_MIN_MACOS_VERSION': '12.0'}, clear=True):
                second = backend.prepare_ports(ROOT, Path(directory) / 'explicit', entries, '6.10.3')
            for plan in first.glob('*/recipe/plan.json'):
                self.assertEqual(plan.read_bytes(), (second / plan.relative_to(first)).read_bytes())
