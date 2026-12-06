"""Short, same-drive vcpkg build paths for large Windows builds."""
from contextlib import contextmanager
import hashlib
from pathlib import Path


@contextmanager
def short_build_paths(state: Path):
    root = next((parent for parent in (state, *state.parents) if (parent / '.manivault-root').is_file()), None)
    if root is None:
        raise RuntimeError('Could not locate the ManiVault checkout for short Windows build paths.')
    # Keep vcpkg on the checkout's real drive. A subst drive breaks Meson
    # relpath calls, while a junction is rejected by Qt's CMake. Qt WebEngine
    # requires its per-port buildtree path to be <=22 characters, so keep
    # manifest-isolated short workspaces together under one hidden directory.
    manifest = state / 'vcpkg.json'
    manifest_hash = hashlib.sha256(manifest.read_bytes()).hexdigest()[:16] if manifest.is_file() else 'unconfigured'
    # vcpkg buildtrees are not namespaced by port version. Key this short
    # workspace by the full manifest so changing versions can never make Ninja
    # treat objects from the previous dependency set as current.
    workspace_id = str(root.resolve()).casefold() + '|vcpkg:' + manifest_hash
    digest = hashlib.sha256(workspace_id.encode('utf-8')).hexdigest()
    alphabet = '0123456789abcdefghijklmnopqrstuvwxyz'
    first = int(digest[:8], 16) % (len(alphabet) ** 2)
    workspace_root = Path(root.anchor) / '.mv'
    workspace_root.mkdir(parents=True, exist_ok=True)
    try:
        import ctypes
        ctypes.windll.kernel32.SetFileAttributesW(str(workspace_root), 0x2)
    except (AttributeError, OSError):
        pass
    work = None
    for offset in range(len(alphabet) ** 2):
        suffix = (first + offset) % (len(alphabet) ** 2)
        name = 'b' + alphabet[suffix // len(alphabet)] + alphabet[suffix % len(alphabet)]
        candidate = workspace_root / name
        marker = candidate / '.manivault-workspace'
        # This fixed parent and child name keep the qtwebengine path at or
        # below its upstream 22-character limit.
        if len(str(candidate / 'qtwebengine')) > 22:
            break
        if candidate.exists():
            try:
                if marker.is_file() and marker.read_text(encoding='utf-8') == workspace_id:
                    work = candidate
                    break
            except OSError:
                pass
            continue
        try:
            candidate.mkdir()
            marker.write_text(workspace_id, encoding='utf-8')
            work = candidate
            break
        except (PermissionError, FileExistsError, NotADirectoryError, OSError):
            continue
    if work is None:
        raise RuntimeError('Qt WebEngine needs a same-drive writable vcpkg buildtree path no longer than 22 characters, but none is available.')
    if work.drive.casefold() != state.drive.casefold():
        raise RuntimeError('The short Windows vcpkg work path must remain on the checkout drive.')
    yield ['--x-buildtrees-root=' + str(work), '--x-packages-root=' + str(work / 'p')]


def short_fetchcontent_path(root: Path, profile: str, architecture: str, project: str) -> Path:
    """Return a stable, isolated short root for CMake FetchContent builds."""
    identity = '|'.join((str(root.resolve()).casefold(), profile, architecture, project))
    digest = hashlib.sha256(identity.encode('utf-8')).hexdigest()[:12]
    return Path(root.anchor) / '.mv' / ('f' + digest)


def short_cmake_build_path(root: Path, profile: str, architecture: str, project: str) -> Path:
    """Return a stable CMake binary directory short enough for Windows Ninja."""
    identity = '|'.join((str(root.resolve()).casefold(), profile, architecture, project))
    digest = hashlib.sha256(identity.encode('utf-8')).hexdigest()[:12]
    return Path(root.anchor) / '.mv' / ('c' + digest)


def cmake_build_identity(root: Path, profile: str, architecture: str, project: str) -> str:
    return '|'.join((str(root.resolve()).casefold(), profile, architecture, project))
