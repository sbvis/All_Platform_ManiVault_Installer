#!/usr/bin/env python3
"""Prepare an isolated Jupyter build with public dependencies and runtime Python."""
from pathlib import Path
import re
import sys


def patch(root: Path, system: str) -> None:
    dependencies = root / 'cmake/dependencies.cmake'
    text = dependencies.read_text()
    # Remove the legacy platform download fallback, including embedded credentials.
    # Resolve OpenSSL exclusively from the installer's public managed SDK instead.
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if re.match(r'\s*if\s*\(\s*WIN32\s*\)', line, re.I)), None)
    if start is not None:
        depth = 0
        for end in range(start, len(lines)):
            if re.match(r'\s*if\s*\(', lines[end], re.I):
                depth += 1
            elif re.match(r'\s*endif\s*\(', lines[end], re.I):
                depth -= 1
                if depth == 0:
                    if 'openssl' not in ''.join(lines[start:end+1]).lower():
                        raise ValueError('Jupyter platform dependency block changed; review the overlay')
                    lines[start:end+1] = ['find_package(OpenSSL REQUIRED)\n']
                    break
        else:
            raise ValueError('Unbalanced Jupyter dependency fallback')
        dependencies.write_text(''.join(lines))
    if system != 'macos':
        return
    cmake = root / 'src/JupyterPlugin/CMakeLists.txt'
    text = cmake.read_text()
    original = 'target_link_libraries(${JUPYTERPLUGIN} PRIVATE Python::Python)'
    replacement = '# Python is loaded by JupyterLauncher from the runtime selected by the user.\n' + 'target_link_libraries(${JUPYTERPLUGIN} PRIVATE Python::Module)\n' + 'target_link_options(${JUPYTERPLUGIN} PRIVATE "LINKER:-undefined,dynamic_lookup")'
    if original not in text and replacement not in text:
        raise ValueError('Jupyter Python link declaration changed; review the runtime overlay')
    cmake.write_text(text.replace(original, replacement))
    launcher = root / 'src/JupyterLauncher/FileHandlingUtils.cpp'
    text = launcher.read_text()
    original = 'QLibrary lib(sharedLibFilePath);'
    replacement = original + '\n    lib.setLoadHints(QLibrary::ExportExternalSymbolsHint | QLibrary::PreventUnloadHint);'
    if replacement not in text:
        if original not in text:
            raise ValueError('Jupyter Python loader changed; review the runtime overlay')
        launcher.write_text(text.replace(original, replacement))


if __name__ == '__main__':
    patch(Path(sys.argv[1]), sys.argv[2])
