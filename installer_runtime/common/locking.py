"""Small flock-compatible exclusive lock for Windows and POSIX hosts."""
from __future__ import annotations
import os
import errno
import time

LOCK_EX, LOCK_NB, LOCK_UN = 2, 4, 8


def flock(descriptor, operation: int) -> None:
    descriptor = descriptor.fileno() if hasattr(descriptor, "fileno") else descriptor
    if os.name != 'nt':
        import fcntl
        fcntl.flock(descriptor, operation)
        return
    import msvcrt
    position = os.lseek(descriptor, 0, os.SEEK_CUR)
    try:
        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b'\0')
        os.lseek(descriptor, 0, os.SEEK_SET)
        if operation & LOCK_UN:
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            return
        while True:
            try:
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                return
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if operation & LOCK_NB:
                    raise BlockingIOError('Another operation owns this lock') from exc
                time.sleep(.05)
    finally:
        os.lseek(descriptor, position, os.SEEK_SET)
