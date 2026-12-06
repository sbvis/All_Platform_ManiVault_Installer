"""Keep Windows SDK declarations in the global namespace in ManiVault Core."""
from __future__ import annotations

from pathlib import Path
import sys


WINDOWS_INCLUDES = "#ifdef Q_OS_WIN\n\n#include <windows.h>\n#include <psapi.h>\n\n#endif"
NAMESPACED_INCLUDES = "#ifdef Q_OS_WIN\n\n#include <windows.h>\n#include <psapi.h>\n\n    MemoryStats getMemoryStats()"
PATCHED_WINDOWS_BLOCK = "#ifdef Q_OS_WIN\n\n    MemoryStats getMemoryStats()"


def patch_source(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    if WINDOWS_INCLUDES in text and PATCHED_WINDOWS_BLOCK in text:
        return False
    if NAMESPACED_INCLUDES not in text:
        raise ValueError(f"The expected Windows memory-statistics block changed in {path}")
    include_anchor = "#include <exception>"
    if include_anchor not in text:
        raise ValueError(f"The standard include block changed in {path}")
    text = text.replace(include_anchor, include_anchor + "\n\n" + WINDOWS_INCLUDES, 1)
    text = text.replace(NAMESPACED_INCLUDES, PATCHED_WINDOWS_BLOCK, 1)
    path.write_text(text, encoding="utf-8", newline="")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: patch_core_windows_header_scope.py Miscellaneous.cpp")
    patch_source(Path(sys.argv[1]))
