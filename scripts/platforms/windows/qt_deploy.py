"""Prepare host-runnable Qt deployment tools for a Windows ARM64 payload."""
from __future__ import annotations

from pathlib import Path
import shutil


def arm64_deployment_tools(build: Path, target_qt: Path, host_qt: Path) -> tuple[Path, Path, Path]:
    """Return x64 windeployqt, an x64 qtpaths wrapper, and its temporary directory."""
    host_deploy = host_qt / 'bin/windeployqt.exe'
    host_qtpaths = host_qt / 'bin/qtpaths.exe'
    if not host_deploy.is_file() or not host_qtpaths.is_file():
        raise RuntimeError(f'Qt x64 host deployment tools are missing from {host_qt / "bin"}.')

    tool_dir = build / 'qt-host-deploy-arm64'
    tool_dir.mkdir(parents=True, exist_ok=True)
    qt_conf = tool_dir / 'arm64-qt.conf'
    qt_conf.write_text(
        '[Paths]\n'
        f'Prefix={target_qt.resolve().as_posix()}\n'
        # Keep binary libraries on the target kit. Pointing this at the
        # minimal host kit makes windeployqt look for target modules such as
        # QtWebEngine in the x64 kit, where they are intentionally absent.
        f'Binaries={(target_qt / "bin").resolve().as_posix()}\n'
        f'LibraryExecutables={(target_qt / "bin").resolve().as_posix()}\n'
        'Libraries=lib\n'
        'Plugins=plugins\n'
        'QmlImports=qml\n'
        'Translations=translations\n'
        'Data=.\n'
        'ArchData=.\n',
        encoding='ascii',
    )
    qtpaths_wrapper = tool_dir / 'qtpaths-arm64.bat'
    qtpaths_wrapper.write_text(
        '@echo off\r\n'
        f'call "{host_qtpaths}" --qtconf "{qt_conf}" %*\r\n',
        encoding='ascii',
        newline='',
    )
    return host_deploy, qtpaths_wrapper, tool_dir


def stage_arm64_translations(stage: Path, target_qt: Path) -> None:
    """Stage precompiled target-kit translations without running ARM64 tools."""
    source = target_qt / 'translations'
    catalogs = [path for path in source.glob('qt_*.qm')
                if not path.name.startswith('qt_help_')]
    if not catalogs:
        raise RuntimeError(f'No precompiled Qt translation catalogs were found in {source}.')
    destination = stage / 'translations'
    destination.mkdir(parents=True, exist_ok=True)
    for catalog in catalogs:
        shutil.copy2(catalog, destination / catalog.name)

    # QtWebEngine uses Chromium locale packs rather than .qm catalogs.
    locale_source = source / 'qtwebengine_locales'
    if (target_qt / 'bin/Qt6WebEngineCore.dll').is_file() and not locale_source.is_dir():
        raise RuntimeError(f'The target Qt WebEngine locale packs are missing from {locale_source}.')
    if locale_source.is_dir():
        shutil.copytree(locale_source, destination / locale_source.name, dirs_exist_ok=True)


def finalize_arm64_deployment(stage: Path, target_qt: Path, debug: bool = False) -> None:
    """Restore target-only WebEngine/runtime files after host-tool deployment."""
    process_name = 'QtWebEngineProcessd.exe' if debug else 'QtWebEngineProcess.exe'
    process_source = target_qt / 'bin' / process_name
    if not process_source.is_file():
        raise RuntimeError(f'The ARM64 Qt WebEngine process is missing: {process_source}')
    shutil.copy2(process_source, stage / process_name)
    # Qt 6.10 windeployqt can copy the x64 ICU compatibility DLL while using
    # x64 host tools for an ARM64 target. Supported Windows versions provide
    # the system ICU implementation; shipping the x64 DLL breaks ARM64 loads.
    (stage / 'icuuc.dll').unlink(missing_ok=True)
