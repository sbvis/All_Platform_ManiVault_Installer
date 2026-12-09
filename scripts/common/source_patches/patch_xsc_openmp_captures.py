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


def patch_source(plugin_root: Path) -> bool:
    changed = False
    for candidates, original, replacement in REPLACEMENTS:
        path = next((plugin_root / relative for relative in candidates
                     if (plugin_root / relative).is_file()), None)
        if path is None:
            expected = ' or '.join(str(plugin_root / relative) for relative in candidates)
            raise RuntimeError(f'XSC OpenMP compatibility patch cannot find {expected}.')
        content = path.read_text(encoding='utf-8')
        count = content.count(original)
        if count == 0:
            if replacement not in content:
                raise RuntimeError(
                    f'XSC OpenMP compatibility patch did not recognize {path}; '
                    'review the pinned source before updating this patch.'
                )
            continue
        path.write_text(content.replace(original, replacement), encoding='utf-8', newline='')
        changed = True
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plugin_root', type=Path)
    args = parser.parse_args()
    changed = patch_source(args.plugin_root)
    print('Applied XSC Apple Clang/OpenMP compatibility patch.' if changed
          else 'XSC Apple Clang/OpenMP compatibility patch is already present.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
