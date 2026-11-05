"""Dependency lifecycle operations that remove complete managed installations."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any


def output_paths(root: Path, entry: dict[str, Any]) -> list[Path]:
    paths = []
    libraries = (root / 'libraries').resolve()
    for value in [*entry.get('artifacts', []), *entry.get('runtimeArtifacts', [])]:
        path = Path(str(value))
        if path.is_absolute() or '..' in path.parts:
            raise ValueError('Dependency output paths must be relative to libraries.')
        if path.parts and path.parts[0] in {'libraries', 'libs'}:
            path = Path(*path.parts[1:])
        path = (libraries / path).resolve()
        if not path.is_relative_to(libraries) or path == libraries:
            raise ValueError('Dependency outputs must remain inside their own library folder.')
        if path not in paths:
            paths.append(path)
    return paths


def _delete(path: Path) -> None:
    if path.is_symlink():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def uninstall(root: Path, name: str, kind: str, entries: list[dict], pins: list[dict]) -> list[Path]:
    """Delete managed installation prefixes, leaving source registrations intact."""
    if kind == 'recipe':
        entry = next((item for item in entries if item['name'] == name), None)
        if entry is None:
            raise ValueError('Library is no longer registered.')
        users = [item['name'] for item in entries if name in item.get('requires', [])
                 and any(path.exists() for path in output_paths(root, item))]
        if users:
            raise ValueError('Uninstall these dependent libraries first: ' + ', '.join(users))
        from scripts.common.dependencies.vcpkg_backend import output_roots
        targets = output_paths(root, {'artifacts': [str(path) for path in output_roots(entry)]})
    elif kind == 'pin':
        entry = next((item for item in pins if item['name'] == name), None)
        if entry is None:
            raise ValueError('Source is no longer registered.')
        targets = output_paths(root, {'artifacts': [entry['source']]})
    else:
        raise ValueError('Choose a registered library or source.')
    protected = []
    for other in entries:
        if kind != 'recipe' or other['name'] != name:
            protected.extend(output_paths(root, other))
    for other in pins:
        if kind != 'pin' or other['name'] != name:
            protected.extend(output_paths(root, {'artifacts': [other['source']]}))
    for target in targets:
        if any(target == path or target.is_relative_to(path) or path.is_relative_to(target) for path in protected):
            raise ValueError('This installation contains files owned by another dependency and cannot be removed separately.')
    targets = [path for path in targets if path.exists()]
    targets = [path for path in targets if not any(path != parent and path.is_relative_to(parent) for parent in targets)]
    package_removed = False
    if kind == 'recipe':
        from scripts.common.dependencies.vcpkg_backend import remove_installed
        package_removed = remove_installed(root / 'libraries', name)
    if not targets and not package_removed:
        raise ValueError('This dependency is already uninstalled.')
    alias = root / 'libraries/fmt/install_universal' if name == 'fmt' and kind == 'recipe' else None
    remove_alias = alias is not None and alias.is_symlink() and alias.resolve() in targets
    for target in targets:
        _delete(target)
    if remove_alias:
        alias.unlink()
    # Older versions moved uninstalled files into hidden recovery folders.
    # Remove only recovery batches explicitly belonging to this dependency.
    recovery_root = root / '.installer_runtime/uninstalled'
    for folder in recovery_root.iterdir() if recovery_root.is_dir() else []:
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            metadata = json.loads((folder / 'restore.json').read_text())
        except (OSError, ValueError):
            continue
        if metadata.get('name') == name and metadata.get('kind') == kind:
            shutil.rmtree(folder)
    receipt = root / 'libraries/.installed-versions.json'
    if kind == 'recipe' and receipt.is_file():
        from installer_runtime.common.database import _write_json
        saved = json.loads(receipt.read_text())
        saved.pop(name, None)
        _write_json(receipt, saved)
    print(f'Uninstalled {name}: installed libraries, headers and package files deleted. Download and build caches are retained.', flush=True)
    return targets


def dependency_order(entries: list[dict], name: str, installed: set[str], operation: str) -> list[str]:
    """Plan prerequisite-first installation or dependent-first removal."""
    by_name = {entry['name']: entry for entry in entries}
    if name not in by_name:
        raise ValueError('Dependency is no longer registered.')
    if operation not in {'install', 'uninstall'}:
        raise ValueError('Choose install or uninstall.')
    visiting, visited, ordered = set(), set(), []
    def visit(current):
        if current in visiting:
            raise ValueError('Dependency cycle involving ' + current)
        if current in visited:
            return
        if current not in by_name:
            raise ValueError('Register prerequisite ' + current + ' before installing ' + name + '.')
        visiting.add(current)
        next_names = (by_name[current].get('requires', []) if operation == 'install' else
                      sorted(entry['name'] for entry in entries if current in entry.get('requires', [])))
        for next_name in next_names:
            visit(next_name)
        visiting.remove(current)
        visited.add(current)
        if operation == 'install' and current not in installed or operation == 'uninstall' and current in installed:
            ordered.append(current)
    visit(name)
    return ordered
