"""Uninstall must remove the entire installed SDK and leave sources alone."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from installer_runtime.common.dependency_actions import uninstall
from scripts.common.dependencies import vcpkg_backend


class DependencyUninstallTests(unittest.TestCase):
    def test_removes_headers_configs_libraries_aliases_and_old_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / 'libraries/fmt-1/build_universal'
            for name in ['lib/libfmt.a', 'include/fmt/core.h', 'lib/cmake/fmt/fmt-config.cmake']:
                file = prefix / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text('installed')
            source = root / 'libraries/fmt-1/source.cpp'
            source.write_text('keep source')
            alias = root / 'libraries/fmt/install_universal'
            alias.parent.mkdir()
            if os.name != 'nt': alias.symlink_to(prefix, target_is_directory=True)
            receipt = root / 'libraries/.installed-versions.json'
            receipt.write_text(json.dumps({'fmt': {'version': '1'}, 'other': {'version': '2'}}))
            old = root / '.installer_runtime/uninstalled/old'
            old.mkdir(parents=True)
            (old / 'restore.json').write_text(json.dumps({'name': 'fmt', 'kind': 'recipe'}))
            (old / '0').write_text('old installed binary')
            entry = {'name': 'fmt', 'artifacts': ['libraries/fmt-1/build_universal/lib/libfmt.a']}
            with contextlib.redirect_stdout(io.StringIO()): uninstall(root, 'fmt', 'recipe', [entry], [])
            self.assertFalse(prefix.exists())
            self.assertFalse(alias.is_symlink())
            self.assertFalse(old.exists())
            self.assertEqual(source.read_text(), 'keep source')
            self.assertEqual(json.loads(receipt.read_text()), {'other': {'version': '2'}})

    def test_active_vcpkg_package_and_request_are_removed_without_network_bootstrap(self):
        with tempfile.TemporaryDirectory() as directory:
            libraries = Path(directory)
            triplet = 'mv-universal-arm64-osx'
            record = libraries / '.vcpkg/installed/vcpkg/info' / ('mv-demo_1_' + triplet + '.list')
            record.parent.mkdir(parents=True)
            record.touch()
            binary = libraries / '.tools/vcpkg' / ('vcpkg.exe' if os.name == 'nt' else 'vcpkg')
            binary.parent.mkdir(parents=True)
            binary.touch()
            staging = binary.parent / 'packages' / ('mv-demo_' + triplet)
            staging.mkdir(parents=True)
            (staging / 'library.a').touch()
            manifest = libraries / '.vcpkg/manifest/vcpkg.json'
            manifest.parent.mkdir()
            manifest.write_text(json.dumps({'dependencies': ['mv-demo', 'mv-other']}))
            with patch.object(vcpkg_backend, 'run') as run:
                self.assertTrue(vcpkg_backend.remove_installed(libraries, 'demo'))
            command = [str(value) for value in run.call_args.args[0]]
            self.assertIn('remove', command)
            self.assertIn('mv-demo:' + triplet, command)
            self.assertNotIn('--recurse', command)
            self.assertEqual(json.loads(manifest.read_text())['dependencies'], ['mv-other'])
            self.assertFalse(staging.exists())

    def test_shared_installation_prefix_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / 'libraries/shared/install'
            prefix.mkdir(parents=True)
            (prefix / 'one.a').touch()
            (prefix / 'two.a').touch()
            entries = [{'name': name, 'artifacts': ['libraries/shared/install/' + name + '.a']} for name in ['one', 'two']]
            with self.assertRaisesRegex(ValueError, 'another dependency'):
                uninstall(root, 'one', 'recipe', entries, [])
            self.assertTrue((prefix / 'two.a').exists())

    def test_native_shared_transitive_package_is_kept_for_qt(self):
        from scripts.common.native_backend import removable_packages
        with tempfile.TemporaryDirectory() as directory:
            installed = Path(directory)
            status = installed / 'vcpkg/status'
            status.parent.mkdir()
            status.write_text('Package: qtbase\nArchitecture: native-triplet\nStatus: install ok installed\nDepends: zlib\n\nPackage: hdf5\nArchitecture: native-triplet\nStatus: install ok installed\nDepends: zlib\n\nPackage: zlib\nArchitecture: native-triplet\nStatus: install ok installed\n')
            removable, shared = removable_packages(installed, 'native-triplet', ['hdf5', 'zlib'])
            self.assertEqual(removable, ['hdf5'])
            self.assertEqual(shared, {'zlib': ['qtbase']})
