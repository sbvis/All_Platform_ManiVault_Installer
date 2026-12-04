"""Linux AppDir assembly, Qt WebEngine deployment, and verified AppImage tool."""
from pathlib import Path
import os
import shutil
from installer_runtime.common.platform import architecture
from scripts.common.packaging import publish_installer
from scripts.common.downloads import download_verified

APPIMAGE = {
 'x64': ('https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage',
         'ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0'),
 'arm64': ('https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-aarch64.AppImage',
           'f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158')}


class LinuxPackaging:
    def linux_package(self, stage: Path, executable: str):
        qt_prefix = getattr(self, 'qt_prefix', self.prefix)
        appdir = self.build / 'AppDir'
        if appdir.exists(): shutil.rmtree(appdir)
        appbin = appdir / 'usr/bin'
        shutil.copytree(stage, appbin)
        plugins = next((p for p in [qt_prefix / 'Qt6/plugins', qt_prefix / 'plugins', qt_prefix / 'tools/Qt6/plugins'] if p.is_dir()), qt_prefix / 'plugins')
        if not plugins.is_dir() or not (plugins / 'platforms').is_dir():
            raise RuntimeError('Qt platform plugins are missing; prepare the Qt GUI dependencies first.')
        shutil.copytree(plugins, appbin / 'qtplugins')
        for folder in ['qml', 'translations']:
            source = next((p for p in [qt_prefix / ('translations/Qt6' if folder == 'translations' else 'Qt6/qml'), qt_prefix / folder, qt_prefix / 'tools/Qt6' / folder] if p.is_dir()), None)
            if source: shutil.copytree(source, appbin / folder, dirs_exist_ok=True)
        helper = next(qt_prefix.rglob('QtWebEngineProcess'), None)
        if helper is None: raise RuntimeError('QtWebEngineProcess is missing; prepare Qt WebEngine first.')
        (appbin / 'libexec').mkdir(exist_ok=True); shutil.copy2(helper, appbin / 'libexec/QtWebEngineProcess')
        resources = next(qt_prefix.rglob('qtwebengine_resources.pak'), None)
        if resources is None: raise RuntimeError('Qt WebEngine resources are missing.')
        shutil.copytree(resources.parent, appbin / 'resources', dirs_exist_ok=True)
        (appbin / 'qt.conf').write_text('[Paths]\nPrefix=.\nPlugins=qtplugins\nLibraries=lib\nLibraryExecutables=libexec\nData=.\nTranslations=translations\n')
        self.runtime_dependencies(appbin, executable)
        apprun = appdir / 'AppRun'
        import shlex
        apprun.write_text('#!/bin/sh\nset -eu\nAPPDIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\nexport LD_LIBRARY_PATH="$APPDIR/usr/bin/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\nexport QTWEBENGINEPROCESS_PATH="$APPDIR/usr/bin/libexec/QtWebEngineProcess"\nexec "$APPDIR/usr/bin/"' + shlex.quote(executable) + ' "$@"\n')
        apprun.chmod(0o755)
        (appdir / 'manivault.desktop').write_text('[Desktop Entry]\nType=Application\nName=' + self.project.get('Display name', self.profile).replace('\n', ' ') + '\nExec=AppRun\nIcon=manivault\nCategories=Science;\n')
        import base64
        # Default valid PNG; projects can supply their own cross-platform PNG icon.
        icon = self.resolve(self.context.get('assets', {}).get('Linux icon') or self.context.get('assets', {}).get('Main folder icon', ''), self.root / 'installer_materials/projects' / self.profile / 'main-folder-icon.png')
        if icon.is_file(): shutil.copy2(icon, appdir / ('manivault' + icon.suffix.lower()))
        else: (appdir / 'manivault.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Zl1sAAAAASUVORK5CYII='))
        tool = shutil.which('appimagetool')
        if not tool:
            url, digest = APPIMAGE[architecture()]
            destination = self.root / 'libraries/.tools/appimagetool-1.9.1' / architecture() / 'appimagetool.AppImage'
            download_verified(url, destination, digest)
            destination.chmod(0o755)
            # Extract the tool to avoid requiring FUSE during packaging.
            extracted = destination.parent / 'squashfs-root/AppRun'
            if not extracted.is_file(): self.run([destination, '--appimage-extract'], cwd=destination.parent)
            tool = extracted
        package_output = self.build / 'package-output'
        package_output.mkdir(parents=True, exist_ok=True)
        target = package_output / (self.profile + '_v' + self.project['App version'] + '_linux_' + architecture() + '.AppImage')
        self.env['ARCH'] = 'aarch64' if architecture() == 'arm64' else 'x86_64'
        target.unlink(missing_ok=True)
        self.run([tool, appdir, target])
        if not target.is_file(): raise RuntimeError('Linux packaging produced no AppImage.')
        publish_installer(target, self.output / target.name)
