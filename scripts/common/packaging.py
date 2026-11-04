"""Publish a verified installer without replacing a previous release on failure."""
from pathlib import Path
import os
import shutil
import uuid


def publish_installer(source: Path, target: Path):
    if not source.is_file() or source.stat().st_size == 0:
        raise RuntimeError('Packaging produced no usable installer.')
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name('.' + target.name + '.' + uuid.uuid4().hex[:8])
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
