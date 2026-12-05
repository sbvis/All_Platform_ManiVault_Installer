"""Filesystem helpers for generated build and package trees."""
import os
from pathlib import Path
import shutil
import stat


def _retry_readonly_remove(function, path, error_info):
    error = error_info[1]
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    function(path)


def remove_tree(path: Path) -> None:
    """Remove a generated tree, including read-only files from fetched repos."""
    shutil.rmtree(path, onerror=_retry_readonly_remove)
