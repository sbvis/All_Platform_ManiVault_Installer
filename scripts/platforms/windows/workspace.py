"""Short, same-drive vcpkg build paths for Chromium/Qt WebEngine on Windows."""
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def short_build_paths(state: Path):
    root = next((parent for parent in (state, *state.parents) if (parent / '.manivault-root').is_file()), None)
    if root is None:
        raise RuntimeError('Could not locate the ManiVault checkout for short Windows build paths.')
    # Keep the actual build tree short and on the checkout volume. A subst drive
    # breaks Meson relpath calls, while a junction is rejected by Qt's CMake.
    # Keep this at the checkout root: Qt's generated MSVC object paths can
    # exceed MAX_PATH when one more directory component is included.
    work = root / ('.vcpkg-work-short-' + state.name)
    if work.drive.casefold() != state.drive.casefold():
        raise RuntimeError('The short Windows vcpkg work path must remain on the checkout drive.')
    work.mkdir(parents=True, exist_ok=True)
    yield ['--x-buildtrees-root=' + str(work / 'b'), '--x-packages-root=' + str(work / 'p')]
