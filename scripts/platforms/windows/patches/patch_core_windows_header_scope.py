"""Keep Windows SDK declarations in the global namespace in ManiVault Core."""
from __future__ import annotations

from pathlib import Path
import sys


WINDOWS_INCLUDES = "#ifdef Q_OS_WIN\n\n#include <windows.h>\n#include <psapi.h>\n\n#endif"
NAMESPACED_INCLUDES = "#ifdef Q_OS_WIN\n\n#include <windows.h>\n#include <psapi.h>\n\n    MemoryStats getMemoryStats()"
PATCHED_WINDOWS_BLOCK = "#ifdef Q_OS_WIN\n\n    MemoryStats getMemoryStats()"

# ManiVault Core moved Miscellaneous.cpp when its source tree was reorganized.
# Keep both supported layouts explicit so a checkout update cannot turn into a
# late, opaque FileNotFoundError during the project build.
MISCELLANEOUS_SOURCE_PATHS = (
    Path("src/lib/util/Miscellaneous.cpp"),
    Path("ManiVault/src/util/Miscellaneous.cpp"),
)


def resolve_miscellaneous_source(core_root: Path) -> Path:
    matches = [core_root / relative for relative in MISCELLANEOUS_SOURCE_PATHS
               if (core_root / relative).is_file()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        expected = ", ".join(path.as_posix() for path in MISCELLANEOUS_SOURCE_PATHS)
        raise FileNotFoundError(
            f"Could not locate ManiVault Core's Miscellaneous.cpp under {core_root}. "
            f"Supported source layouts: {expected}. Check that the core checkout "
            "is complete and update the Windows compatibility patch for new layouts."
        )
    found = ", ".join(str(path) for path in matches)
    raise RuntimeError(
        f"Multiple ManiVault Core Miscellaneous.cpp files found under {core_root}: {found}. "
        "Refusing to patch an ambiguous source tree."
    )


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


def patch_core_source(core_root: Path) -> bool:
    """Apply the Windows SDK header-scope fix to a supported Core checkout."""
    return patch_source(resolve_miscellaneous_source(core_root))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: patch_core_windows_header_scope.py Miscellaneous.cpp")
    patch_source(Path(sys.argv[1]))
