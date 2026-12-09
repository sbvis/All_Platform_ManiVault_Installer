#!/usr/bin/env python3
"""Make XSCGeneDetectPlugin compile with Apple's OpenMP-enabled Clang."""
from __future__ import annotations

import argparse
from pathlib import Path


REPLACEMENTS = (
    ((Path('src/StreamedPointData.h'), Path('src/SortedPointData.h')),
        'const auto [begin, end] = jobs[job];',
        'const auto jobRange = jobs[job];\n'
        '                const auto begin = jobRange.first;\n'
        '                const auto end = jobRange.second;'),
    ((Path('src/TraitExploration.inl'),),
        'for (const auto& [name, column] : matrix.geneIndex) {',
        'for (const auto& geneEntry : matrix.geneIndex) {\n'
        '            const auto& name = geneEntry.first;\n'
        '            const auto column = geneEntry.second;'),
)

SOURCE_SUFFIXES = {'.c', '.cc', '.cpp', '.cxx', '.h', '.hh', '.hpp', '.hxx', '.inl', '.mm'}


def find_pattern_files(plugin_root: Path, pattern: str) -> list[Path]:
    """Find source files containing a target when upstream renames/moves it."""
    matches = []
    for path in plugin_root.rglob('*'):
        if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if '.git' in path.parts:
            continue
        try:
            if pattern in path.read_text(encoding='utf-8'):
                matches.append(path)
        except (OSError, UnicodeDecodeError):
            continue
    return sorted(matches)


def patch_source(plugin_root: Path) -> bool:
    if not plugin_root.is_dir():
        raise RuntimeError(f'XSC plugin source directory does not exist: {plugin_root}')
    changed = False
    for candidates, original, replacement in REPLACEMENTS:
        expected_paths = [plugin_root / relative for relative in candidates
                          if (plugin_root / relative).is_file()]
        # Search by code as well as by the historical path. Upstream has moved
        # these declarations between headers across pinned revisions.
        paths = find_pattern_files(plugin_root, original)
        if not paths:
            if any(replacement in path.read_text(encoding='utf-8')
                   for path in expected_paths):
                continue
            if expected_paths:
                raise RuntimeError(
                    f'XSC OpenMP compatibility patch did not recognize {expected_paths[0]}; '
                    'review the pinned source before updating this patch.'
                )
            # The pinned upstream revision may have removed the vulnerable
            # construct entirely, in which case this workaround is not needed.
            continue

        for path in paths:
            content = path.read_text(encoding='utf-8')
            path.write_text(content.replace(original, replacement), encoding='utf-8', newline='')
            changed = True
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plugin_root', type=Path)
    args = parser.parse_args()
    changed = patch_source(args.plugin_root)
    if changed:
        print('Applied XSC Apple Clang/OpenMP compatibility patch.')
    else:
        print('XSC Apple Clang/OpenMP compatibility patch is already present or not needed for this source revision.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
