#!/usr/bin/env python3
"""Execute one unchanged universal recipe inside vcpkg's package workspace."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def build(recipe: Path, buildtrees: Path, package: Path, installed: Path) -> None:
    plan = json.loads((recipe / 'plan.json').read_text())
    workspace = buildtrees / 'universal'
    libraries = workspace / 'libraries'
    libraries.mkdir(parents=True, exist_ok=True)
    prerequisites = installed / 'share/manivault'
    if prerequisites.is_dir():
        for source in prerequisites.iterdir():
            destination = libraries / source.name
            # Own sources are always local, never written into a prerequisite.
            own = {Path(value).parts[0] for value in plan['outputs']}
            if source.name not in own:
                if destination.is_symlink():
                    destination.unlink()
                if not destination.exists():
                    destination.symlink_to(source, target_is_directory=True)
    qt_version = plan['qt_version'] or '6.10.3'
    env = dict(os.environ, **plan.get('environment', {}))
    env.update(plan['versions'])
    qt_prefix = plan.get('system_qt_prefix') or str(libraries / 'qt' / qt_version / 'macos')
    env.update(dict(LIBRARIES_ROOT=str(libraries),
               SCRIPTS_ROOT=str(recipe / 'scripts'), QT_VERSION=qt_version,
               QT_DIR=str(qt_prefix),
               MANIVAULT_VCPKG_RECIPE='1',
               DEPENDENCY_BUILD_MODE='always' if env.get('MANIVAULT_VCPKG_FORCE') == '1' else 'if-missing',
               DEPENDENCY_NAME=plan['name'], DEPENDENCY_VERSION=plan['version'],
               DEPENDENCY_LINKAGE=plan['linkage'],
               DEPENDENCY_RECIPE_JSON=json.dumps(plan.get('recipe', {}))))
    script = recipe / ('scripts/common/dependencies' if plan['script'].upper() == 'GENERIC' else 'scripts/platforms/macos/dependencies') / plan['script']
    if not script.is_file() and plan['script'].upper() != 'GENERIC':
        script = recipe / 'scripts/common/dependencies' / plan['script']
    if plan['script'].upper() == 'GENERIC':
        command = [sys.executable, str(script.with_name('dependency_recipe.py')),
                   '--name', plan['name'], '--version', plan['version'], '--linkage', plan['linkage'],
                   '--recipe', json.dumps(plan.get('recipe', {}))]
    else:
        command = ['bash', str(script)]
    subprocess.run(command, env=env, cwd=workspace, check=True)
    output = package / 'share/manivault'
    for relative in plan['outputs']:
        source = libraries / relative
        if not source.is_dir():
            raise RuntimeError(f'Recipe did not produce its installation prefix: {source}')
        shutil.copytree(source, output / relative, symlinks=True)
    # Absolute recipe-local symlinks must survive binary-cache relocation.
    for link in output.rglob('*'):
        if link.is_symlink():
            target = Path(os.readlink(link))
            for original in [libraries, prerequisites]:
                if target.is_absolute() and target.is_relative_to(original):
                    relocated = output / target.relative_to(original)
                    link.unlink()
                    link.symlink_to(os.path.relpath(relocated, link.parent))
                    break
    # pkg-config prefixes must remain valid after package-cache relocation.
    for path in output.rglob('*.pc'):
        text = path.read_text()
        for relative in plan['outputs']:
            prefix = str(libraries / relative)
            replacement = '${pcfiledir}/' + os.path.relpath(output / relative, path.parent)
            text = text.replace(prefix, replacement)
        path.write_text(text)
    # Refuse to cache architecture-incomplete libraries.
    checked = set()
    for pattern in ['*.a', '*.dylib']:
        for path in output.rglob(pattern):
            if 'include' in path.relative_to(output).parts:
                continue
            if path.resolve() in checked:
                continue
            checked.add(path.resolve())
            for arch in ['x86_64', 'arm64']:
                subprocess.run(['lipo', str(path), '-verify_arch', arch], check=True)
    metadata = package / 'share' / ('mv-' + plan['name'])
    metadata.mkdir(parents=True, exist_ok=True)
    licenses = []
    for own in {Path(value).parts[0] for value in plan['outputs']}:
        source = libraries / own
        for path in source.glob('*'):
            if path.is_file() and path.name.lower().startswith(('license', 'copying', 'notice')):
                licenses.append(path.read_text(errors='replace'))
    (metadata / 'copyright').write_text('\n\n'.join(licenses) if licenses else
        'Upstream license files are retained inside the bundled installation tree.\n')



if __name__ == '__main__':
    build(*(Path(value).resolve() for value in sys.argv[1:5]))
