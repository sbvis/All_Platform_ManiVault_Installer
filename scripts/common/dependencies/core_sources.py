"""Prepare pinned source files Core expects inside its downloaded externals."""
from __future__ import annotations
import json
from pathlib import Path
import re
import shutil
from scripts.common.dependencies.install_source import verify_artifacts


def seed_core_sources(core: Path, libraries: Path, manifest: Path) -> None:
    layouts = [(core, core / 'cmake/DownloadDependencies.cmake'),
               (core / 'ManiVault', core / 'ManiVault/CMakeLists.txt')]
    for base, declaration in layouts:
        if not declaration.is_file():
            continue
        text = declaration.read_text()
        if not re.search(r'SOURCE_DIR\s+\$\{(?:MV_ROOT_DIR|CMAKE_CURRENT_SOURCE_DIR)\}/external/biovault/biovault_bfloat16', text):
            continue
        entries = json.loads(manifest.read_text())['dependencies']
        entry = next((item for item in entries if item['name'] == 'biovault_bfloat16'), None)
        if entry is None:
            raise ValueError('Register the required biovault_bfloat16 source before configuring Core.')
        source = (libraries / entry['source']).resolve()
        marker = source / entry.get('version_file', '.installer-version')
        if not marker.is_file() or marker.read_text().strip() != entry['version']:
            raise ValueError('Prepare biovault_bfloat16 dependencies before configuring Core.')
        verify_artifacts(source, entry)
        destination = base / 'external/biovault/biovault_bfloat16'
        destination.mkdir(parents=True, exist_ok=True)
        for relative in entry['artifacts']:
            output = destination / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, output)
        return
