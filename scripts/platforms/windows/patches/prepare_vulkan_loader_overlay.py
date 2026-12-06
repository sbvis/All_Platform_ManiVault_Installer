"""Create the Windows ARM64 Vulkan Loader port overlay from pinned vcpkg."""
from __future__ import annotations

from pathlib import Path
import re
import shutil


def prepare_overlay(source: Path, destination: Path) -> Path:
    """Copy the pinned port and disable its unsupported ARM64 MASM path."""
    portfile_source = source / "portfile.cmake"
    if not portfile_source.is_file() or not (source / "vcpkg.json").is_file():
        raise RuntimeError(f"The pinned vcpkg Vulkan Loader port is missing: {source}")
    shutil.copytree(source, destination, dirs_exist_ok=True)
    portfile = destination / "portfile.cmake"
    text = portfile.read_text(encoding="utf-8")
    option = "-DUSE_MASM:BOOL=OFF"
    if option not in text:
        pattern = re.compile(r"(?m)^([ \t]*-DBUILD_TESTS:BOOL=OFF[ \t]*)$")
        match = pattern.search(text)
        if not match:
            raise RuntimeError(f"The pinned Vulkan Loader portfile changed unexpectedly: {portfile}")
        text = text[:match.end()] + "\n    " + option + text[match.end():]
        portfile.write_text(text, encoding="utf-8", newline="")
    return destination
