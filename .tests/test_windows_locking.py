"""Exercise the Windows lock adapter even on a POSIX development host."""
import errno
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from installer_runtime.common import locking


class WindowsLockTests(unittest.TestCase):
    def test_file_objects_and_descriptors_are_normalized_and_positions_preserved(self):
        adapter = SimpleNamespace(name='nt', lseek=os.lseek, SEEK_CUR=os.SEEK_CUR,
                                  SEEK_SET=os.SEEK_SET, fstat=os.fstat, write=os.write)
        native = SimpleNamespace(LK_UNLCK=0, LK_NBLCK=2, locking=MagicMock())
        with tempfile.TemporaryDirectory() as directory:
            with (Path(directory) / 'lock').open('w+b') as stream:
                with patch.object(locking, 'os', adapter), patch.dict('sys.modules', {'msvcrt': native}):
                    locking.flock(stream, locking.LOCK_EX | locking.LOCK_NB)
                    native.locking.assert_called_with(stream.fileno(), 2, 1)
                    self.assertEqual(os.fstat(stream.fileno()).st_size, 1)
                    self.assertEqual(os.lseek(stream.fileno(), 0, os.SEEK_CUR), 0)
                    locking.flock(stream.fileno(), locking.LOCK_UN)
                    native.locking.assert_called_with(stream.fileno(), 0, 1)
                    native.locking.side_effect = OSError(errno.EBADF, 'invalid descriptor')
                    with self.assertRaises(OSError) as invalid:
                        locking.flock(stream, locking.LOCK_EX)
                    self.assertEqual(invalid.exception.errno, errno.EBADF)
                    native.locking.side_effect = OSError(errno.EACCES, 'busy')
                    with self.assertRaises(BlockingIOError):
                        locking.flock(stream, locking.LOCK_EX | locking.LOCK_NB)
