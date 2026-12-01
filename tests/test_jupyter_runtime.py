"""Universal Jupyter must use managed crypto and load runtime Python globally."""
import os
from pathlib import Path
import tempfile
import unittest
from scripts.common.dependencies.patch_jupyter_runtime import patch


class JupyterRuntimeTests(unittest.TestCase):
    def fixture(self, root):
        (root / 'cmake').mkdir()
        (root / 'src/JupyterPlugin').mkdir(parents=True)
        (root / 'src/JupyterLauncher').mkdir()
        (root / 'cmake/dependencies.cmake').write_text('''# CPM dependencies
if (WIN32)
    if(USE_MANAGER)
        find_package(OpenSSL REQUIRED)
    else()
        if(NOT OPENSSL_FOUND)
            message(FATAL_ERROR "legacy private fallback")
        endif()
    endif()
endif()
message(STATUS "keep other dependencies")
''')
        (root / 'src/JupyterPlugin/CMakeLists.txt').write_text('target_link_libraries(${JUPYTERPLUGIN} PRIVATE Python::Python)\n')
        (root / 'src/JupyterLauncher/FileHandlingUtils.cpp').write_text('QLibrary lib(sharedLibFilePath);\nreturn lib.load();\n')

    def test_public_openssl_resolution_and_mac_runtime_python_are_idempotent(self):
        for system in ['macos', 'windows', 'linux']:
            with self.subTest(system=system), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.fixture(root)
                patch(root, system)
                first = {p.relative_to(root): p.read_text() for p in root.rglob('*') if p.is_file()}
                patch(root, system)
                self.assertEqual(first, {p.relative_to(root): p.read_text() for p in root.rglob('*') if p.is_file()})
                dependencies = (root / 'cmake/dependencies.cmake').read_text()
                self.assertNotIn('legacy private fallback', dependencies)
                self.assertEqual(dependencies.count('find_package(OpenSSL REQUIRED)'), 1)
                self.assertIn('keep other dependencies', dependencies)
                target = (root / 'src/JupyterPlugin/CMakeLists.txt').read_text()
                loader = (root / 'src/JupyterLauncher/FileHandlingUtils.cpp').read_text()
                if system == 'macos':
                    self.assertIn('Python::Module', target)
                    self.assertNotIn('Python::Python', target)
                    self.assertIn('dynamic_lookup', target)
                    self.assertIn('ExportExternalSymbolsHint', loader)
                else:
                    self.assertIn('Python::Python', target)
                    self.assertNotIn('ExportExternalSymbolsHint', loader)

    @unittest.skipIf(os.name == 'nt', 'This integration fixture verifies the macOS static archive configuration.')
    def test_managed_openssl_wins_over_machine_package_configuration(self):
        import re
        import shutil
        import subprocess
        if not shutil.which('cmake'):
            self.skipTest('CMake is required')
        source = (Path(__file__).resolve().parents[1] / 'scripts/platforms/macos/stages/build_plugins.sh').read_text()
        block = source[source.index('local openssl_root='):]
        preference = re.search(r'-DCMAKE_FIND_PACKAGE_PREFER_CONFIG=(\w+)', block).group(1)
        with tempfile.TemporaryDirectory(prefix='Managed OpenSSL ') as directory:
            root = Path(directory)
            managed = root / 'managed'
            (managed / 'include/openssl').mkdir(parents=True)
            (managed / 'lib').mkdir()
            (managed / 'include/openssl/ssl.h').write_text('/* fixture */\n')
            (managed / 'include/openssl/opensslv.h').write_text('#define OPENSSL_VERSION_NUMBER 0x30600050L\n')
            library_suffix = '.lib' if os.name == 'nt' else '.a'
            for name in ['crypto', 'ssl']:
                (managed / f'lib/lib{name}{library_suffix}').write_bytes(b'!<arch>\n')
            machine = root / 'machine/lib/cmake/OpenSSL'
            machine.mkdir(parents=True)
            (machine / 'OpenSSLConfig.cmake').write_text('message(FATAL_ERROR "Machine package was selected")\n')
            (root / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.22)
project(ManagedCrypto LANGUAGES NONE)
find_package(OpenSSL REQUIRED)
get_target_property(actual OpenSSL::Crypto IMPORTED_LOCATION)
if(NOT actual STREQUAL OPENSSL_CRYPTO_LIBRARY)
    message(FATAL_ERROR "Managed crypto was not selected")
endif()
''')
            result = subprocess.run(['cmake', '-S', str(root), '-B', str(root / 'build'),
                '-DCMAKE_FIND_PACKAGE_PREFER_CONFIG=' + preference,
                '-DCMAKE_PREFIX_PATH=' + str(root / 'machine'),
                '-DOPENSSL_USE_STATIC_LIBS=ON', '-DOPENSSL_INCLUDE_DIR=' + str(managed / 'include'),
                '-DOPENSSL_CRYPTO_LIBRARY=' + str(managed / f'lib/libcrypto{library_suffix}'),
                '-DOPENSSL_SSL_LIBRARY=' + str(managed / f'lib/libssl{library_suffix}')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
