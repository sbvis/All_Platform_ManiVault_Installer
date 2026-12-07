import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())


@unittest.skipIf(os.name == "nt", "Unix launcher/recipe; native Windows tests cover the Windows workflow")
class QtSetupTests(unittest.TestCase):
    def test_download_retry_module_selection_and_reuse(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / '.tools/aqtinstall/bin'
            tools.mkdir(parents=True)
            python = tools / 'python'
            python.write_text('''#!/bin/bash
if [ "$1" = -c ]; then exit 0; fi
if [ "$3" = list-qt ]; then
    echo "qtwebengine qtwebchannel qtpositioning qtserialport qtsvg qtshadertools qtimageformats qtcharts qtgraphs qt3d"
    exit 0
fi
if [ "$3" = install-qt ]; then
    echo "$*" >> "$LIBRARIES_ROOT/attempts"
    if [ "${ALWAYS_FAIL:-}" = 1 ]; then exit 1; fi
    if [ ! -f "$LIBRARIES_ROOT/failed-once" ]; then touch "$LIBRARIES_ROOT/failed-once"; exit 1; fi
    mkdir -p "$QT_DIR/bin" "$QT_DIR/lib/cmake/Qt6"
    touch "$QT_DIR/bin/macdeployqt" "$QT_DIR/lib/cmake/Qt6/Qt6Config.cmake"
    chmod +x "$QT_DIR/bin/macdeployqt"
    for framework in QtCore QtGui QtWidgets QtConcurrent QtWebEngineCore QtWebEngineWidgets QtSerialPort; do
        mkdir -p "$QT_DIR/lib/$framework.framework/Versions/A"
        touch "$QT_DIR/lib/$framework.framework/Versions/A/$framework"
    done
    for component in Qt6Concurrent Qt6WebEngineCore Qt6WebEngineWidgets Qt6SerialPort; do
        mkdir -p "$QT_DIR/lib/cmake/$component"
        touch "$QT_DIR/lib/cmake/$component/${component}Config.cmake"
    done
    exit 0
fi
exit 99
''')
            python.chmod(0o755)
            lipo = tools / 'lipo'
            lipo.write_text('''#!/bin/bash
if [ "$1" = -archs ]; then
    echo "${LIPO_ARCHS:-x86_64 arm64}"
    exit 0
fi
if [ "$1" = -info ]; then exit 0; fi
exit 1
''')
            lipo.chmod(0o755)
            xcrun = tools / 'xcrun'
            xcrun.write_text('''#!/bin/bash
if [ "$1" = --find ] && [ "$2" = lipo ]; then
    echo "$FAKE_LIPO"
    exit 0
fi
exit 99
''')
            xcrun.chmod(0o755)
            for name, body in [('sleep', 'exit 0'), ('uname', 'echo Darwin')]:
                script = tools / name
                script.write_text('#!/bin/bash\n' + body + '\n')
                script.chmod(0o755)
            env = dict(os.environ, LIBRARIES_ROOT=str(root), QT_DIR=str(root / 'qt/6.10.3/macos'),
                       QT_VERSION='6.10.3', MANIVAULT_VCPKG_RECIPE='1', DEPENDENCY_BUILD_MODE='if-missing', PATH=str(tools) + ':' + os.environ['PATH'])
            env['FAKE_LIPO'] = str(lipo)
            command = ['bash', str(ROOT / 'scripts/platforms/macos/dependencies/build_qt_universal.sh')]
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            attempts = (root / 'attempts').read_text().splitlines()
            # aqt may retry more than once for the deliberately transient
            # failure. The recipe guarantees success within its 3-attempt
            # bound; exact attempt count is an implementation detail.
            self.assertGreaterEqual(len(attempts), 2)
            self.assertLessEqual(len(attempts), 3)
            self.assertIn('--archive-dest', attempts[-1])
            self.assertIn('qtwebengine', attempts[-1])
            self.assertIn('qtserialport', attempts[-1])
            self.assertNotIn('qtcharts', attempts[-1])
            self.assertNotIn('qt3d', attempts[-1])
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len((root / 'attempts').read_text().splitlines()), len(attempts))
            # A missing transitive Qt SerialPort binary must force repair despite metadata.
            (Path(env['QT_DIR']) / 'lib/QtSerialPort.framework/Versions/A/QtSerialPort').unlink()
            result = subprocess.run(command, env=dict(env, ALWAYS_FAIL='1'), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len((root / 'attempts').read_text().splitlines()), len(attempts) + 3)
            self.assertFalse((Path(env['QT_DIR']) / '.manivault-opensource-modules-6.10.3').exists())
            # Bash 3.2 must also handle an empty excluded-modules array.
            python.write_text(python.read_text().replace(' qtcharts qtgraphs qt3d', ''))
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            result = subprocess.run(command, env=dict(env, LIPO_ARCHS='arm64'), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Qt QtCore is missing the x86_64 architecture', result.stderr)



if __name__ == '__main__':
    unittest.main()
