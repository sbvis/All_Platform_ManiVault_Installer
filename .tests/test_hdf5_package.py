"""Verify actual CMake consumer properties, including relocated legacy caches."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
class Hdf5PackageTests(unittest.TestCase):
    def test_adapter_and_new_exports_resolve_real_prefix_paths_and_zlib(self):
        recipe = (ROOT / 'scripts/platforms/macos/dependencies/build_combined_hdf5_zlib_universal.sh').read_text()
        generated = re.search(r"cat > install_universal_static/share/cmake/hdf5/hdf5-targets.cmake <<'EOL'\n(.*?)\nEOL", recipe, re.S).group(1)
        for mode in ['adapter', 'generated']:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix='HDF Package With Spaces ') as directory:
                root = Path(directory); prefix = root / 'hdf5'
                (prefix / 'include').mkdir(parents=True)
                (prefix / 'include/H5Cpp.h').write_text('fixture')
                (prefix / 'lib').mkdir()
                for name in ['hdf5','hdf5_cpp','hdf5_hl','hdf5_hl_cpp']:
                    (prefix / 'lib' / ('lib'+name+'.a')).write_bytes(b'archive fixture')
                package = prefix / 'share/cmake/hdf5'; package.mkdir(parents=True)
                (package / 'hdf5-targets.cmake').write_text(generated if mode == 'generated' else '# malformed legacy export deliberately unused\n')
                zlib = root / 'zlib'; zlib.mkdir()
                (zlib / 'ZLIBConfig.cmake').write_text('add_library(ZLIB::ZLIB INTERFACE IMPORTED)\n')
                project = root / 'project'; project.mkdir()
                loader = ('find_package(hdf5 CONFIG REQUIRED COMPONENTS CXX HL)' if mode == 'adapter' else
                          'include([==[' + (package / 'hdf5-targets.cmake').as_posix() + ']==])')
                (project / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(Consumer LANGUAGES NONE)\n'+loader+'''
foreach(component IN ITEMS hdf5 hdf5_cpp hdf5_hl hdf5_hl_cpp)
  get_target_property(location hdf5::${component}-static IMPORTED_LOCATION)
  get_target_property(includes hdf5::${component}-static INTERFACE_INCLUDE_DIRECTORIES)
  if(NOT EXISTS "${location}" OR NOT EXISTS "${includes}/H5Cpp.h")
    message(FATAL_ERROR "Imported package did not resolve its installation prefix")
  endif()
endforeach()
get_target_property(transitive hdf5::hdf5-static INTERFACE_LINK_LIBRARIES)
if(NOT "ZLIB::ZLIB" IN_LIST transitive)
  message(FATAL_ERROR "Static HDF5 must carry its ZLIB dependency")
endif()
''')
                env = dict(os.environ, HDF5_INSTALL_DIR=str(prefix), ZLIB_DIR=str(zlib), ZLIB_ROOT=str(zlib), HDF5_VERSION='1.14.6')
                result = subprocess.run(['cmake','-S',str(project),'-B',str(root/'build'),
                    '-Dhdf5_DIR=' + str(ROOT/'scripts/platforms/macos/cmake/hdf5'), '-DCMAKE_PREFIX_PATH='+str(zlib)],
                    env=env,capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
