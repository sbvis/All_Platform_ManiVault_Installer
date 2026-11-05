"""Project-scoped installer material browsing and editing, with portable mappings."""
from __future__ import annotations
import base64
import json
import mimetypes
import os
import re
from pathlib import Path, PureWindowsPath
import shutil
import tempfile
from .database import load_database, save_database

COMMON = ['Projects JSON', 'App JSON', 'License directory', 'Assets directory', 'Main folder icon']
PLATFORM = {'macos': ['App icon', 'DMG background', 'Folder icons directory'],
            'windows': ['Windows icon'], 'linux': ['Linux icon']}
DIRECTORIES = {'License directory', 'Assets directory', 'Folder icons directory'}
TEXT_LIMIT = 2 * 1024 * 1024


def rows(sheet):
    data = list(sheet.iter_rows(values_only=True))
    return [dict(zip(data[0], row)) for row in data[1:]] if data else []


class ProjectMaterials:
    def __init__(self, root: Path, database: Path, profile: str, system: str):
        self.root, self.database, self.profile, self.system = root.resolve(), database, profile, system
        self.book = load_database(database, include_history=False)
        self.projects = rows(self.book['Projects'])
        self.project = next((row for row in self.projects if row['Profile ID'] == profile), None)
        self.asset_rows = rows(self.book['InstallerAssets'])
        self.assets = next((row for row in self.asset_rows if row['Profile ID'] == profile), None)
        if not self.project or self.assets is None:
            self.book.close()
            raise ValueError('Choose a registered project with installer materials.')
        base = str(self.assets.get('Installer materials root') or 'installer_materials/projects/' + profile)
        self.base = self._root(base)

    def __enter__(self): return self
    def __exit__(self, *_): self.book.close()

    def _root(self, value):
        path = (self.root / value).resolve()
        allowed = self.root / 'installer_materials/projects'
        if not path.is_relative_to(allowed) or path == allowed:
            raise ValueError('Project materials must remain inside installer_materials/projects.')
        return path

    def path(self, value: str, *, deleting=False):
        if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value) or '\\' in value or PureWindowsPath(value).drive:
            raise ValueError('Choose a relative file or folder inside this project.')
        relative = Path(value)
        for part in relative.parts:
            if any(character in part for character in '<>:"|?*') or part.endswith((' ', '.')) or re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', part, re.I):
                raise ValueError('Choose a portable file name that also works on Windows.')
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Materials cannot leave the project folder.')
        path = self.base / relative
        target = path.parent.resolve() if deleting and path.is_symlink() else path.resolve()
        if not target.is_relative_to(self.base.resolve()) or path == self.base:
            raise ValueError('Materials cannot leave the project folder.')
        return path

    def _set(self, table, key, value):
        sheet = self.book[table]
        headers = {str(sheet.cell(1, i).value): i for i in range(1, sheet.max_column + 1)}
        if key not in headers:
            headers[key] = sheet.max_column + 1
            sheet.cell(1, headers[key]).value = key
        row = next(i for i in range(2, sheet.max_row + 1) if str(sheet.cell(i, headers['Profile ID']).value) == self.profile)
        sheet.cell(row, headers[key]).value = value
        (self.assets if table == 'InstallerAssets' else self.project)[key] = value

    def isolate(self):
        others = [row for row in self.asset_rows if row['Profile ID'] != self.profile and row.get('Installer materials root')
                  and self._root(row['Installer materials root']) == self.base]
        if others:
            destination = self._root('installer_materials/projects/' + self.profile)
            if destination.exists():
                raise ValueError('An independent materials folder already exists for this project. Resolve that folder before editing shared materials.')
            for path in self.base.rglob('*'):
                if path.is_symlink() and not path.resolve().is_relative_to(self.base):
                    raise ValueError('Shared materials contain an external symbolic link. Remove that link before making an independent project copy.')
            shutil.copytree(self.base, destination, symlinks=False)
            old = self.base
            for key, value in list(self.assets.items()):
                if key == 'Profile ID' or not isinstance(value, str) or not value:
                    continue
                source = (self.root / value).resolve()
                if source.is_relative_to(old):
                    self._set('InstallerAssets', key, (destination / source.relative_to(old)).relative_to(self.root).as_posix())
            self.base = destination
            save_database(self.book, self.database)
        self.base.mkdir(parents=True, exist_ok=True)

    def info(self):
        files = []
        for path in sorted(self.base.rglob('*')) if self.base.is_dir() else []:
            if path.is_symlink() or not path.resolve().is_relative_to(self.base):
                continue
            files.append({'path': path.relative_to(self.base).as_posix(), 'directory': path.is_dir(),
                          'size': path.stat().st_size if path.is_file() else 0})
            if len(files) >= 10000:
                raise ValueError('This materials folder contains too many files to manage safely. Keep only installer materials here.')
        mappings = {}
        for key in COMMON + PLATFORM[self.system]:
            value = str(self.assets.get(key) or '')
            if not value and key == 'Main folder icon' and key not in self.assets and (self.base / 'main-folder-icon.png').exists():
                value = (self.base / 'main-folder-icon.png').relative_to(self.root).as_posix()
            path = (self.root / value).resolve() if value else None
            mappings[key] = path.relative_to(self.base).as_posix() if path and path.is_relative_to(self.base) else ''
        return {'profile': self.profile, 'root': self.base.relative_to(self.root).as_posix(), 'files': files, 'mappings': mappings,
                'customization': str(self.project.get('Customization folder', 'true')).lower() in {'true', '1', 'yes'},
                'applyFolderIcons': str(self.assets.get('Apply folder icons', 'false')).lower() in {'true', '1', 'yes'},
                'platform': self.system}

    def read(self, relative):
        path = self.path(relative)
        if not path.is_file(): raise ValueError('Choose a file to view.')
        mime = ('image/x-icns' if path.suffix.lower() == '.icns' else mimetypes.guess_type(path.name)[0]) or 'application/octet-stream'
        result = {'path': relative, 'size': path.stat().st_size, 'mime': mime, 'editable': False}
        if path.stat().st_size <= TEXT_LIMIT:
            try:
                content = path.read_text(encoding='utf-8')
                if '\0' not in content:
                    result.update(editable=True, content=content)
            except (UnicodeDecodeError, OSError): pass
        return result

    def mutate(self, payload):
        action = payload.get('action')
        self.isolate()
        if action == 'settings':
            mappings = payload.get('mappings', {})
            allowed = set(COMMON + PLATFORM[self.system])
            if not isinstance(mappings, dict) or set(mappings) - allowed:
                raise ValueError('Choose material roles for this operating system.')
            checked = {}
            for key, value in mappings.items():
                if not value:
                    checked[key] = ''
                    continue
                path = self.path(value)
                if key in DIRECTORIES and not path.is_dir() or key not in DIRECTORIES and not path.is_file():
                    raise ValueError(key + ' must point to an existing ' + ('folder.' if key in DIRECTORIES else 'file.'))
                if key.endswith('JSON'):
                    try:
                        if not isinstance(json.loads(path.read_text()), (dict, list)): raise ValueError()
                    except (ValueError, OSError): raise ValueError(key + ' must contain a JSON object or list.') from None
                if key == 'App icon' and path.suffix.lower() != '.icns': raise ValueError('macOS application icons must be ICNS files.')
                if key == 'Windows icon' and path.suffix.lower() != '.ico': raise ValueError('Windows installer icons must be ICO files.')
                if key in {'Linux icon', 'Main folder icon'} and path.suffix.lower() not in {'.png', '.svg'}: raise ValueError(key + ' must be PNG or SVG.')
                checked[key] = path.relative_to(self.root).as_posix()
            for key, value in checked.items(): self._set('InstallerAssets', key, value)
            self._set('Projects', 'Customization folder', 'true' if payload.get('customization') else 'false')
            if self.system == 'macos': self._set('InstallerAssets', 'Apply folder icons', 'true' if payload.get('applyFolderIcons') else 'false')
        else:
            path = self.path(payload.get('path', ''), deleting=action == 'delete')
            if action == 'delete':
                if not path.exists() and not path.is_symlink(): raise ValueError('This material has already been removed.')
                for key in COMMON + PLATFORM['macos'] + PLATFORM['windows'] + PLATFORM['linux']:
                    value = str(self.assets.get(key) or '')
                    if value:
                        mapped = (self.root / value).resolve()
                        if mapped == path.resolve() or path.is_dir() and mapped.is_relative_to(path.resolve()):
                            self._set('InstallerAssets', key, '')
                if path.is_dir() and not path.is_symlink(): shutil.rmtree(path)
                else: path.unlink()
            elif action == 'mkdir':
                path.mkdir(parents=True, exist_ok=False)
            elif action in {'upload', 'write'}:
                if path.is_symlink() or path.is_dir(): raise ValueError('Choose a regular file inside this project.')
                if action == 'upload':
                    try: data = base64.b64decode(payload.get('data', ''), validate=True)
                    except (ValueError, TypeError): raise ValueError('Choose a valid file to upload.') from None
                    if len(data) > 32 * 1024 * 1024: raise ValueError('Each material must be smaller than 32 MB.')
                else:
                    content = payload.get('content', '')
                    if not isinstance(content, str) or len(content.encode()) > TEXT_LIMIT: raise ValueError('Text materials must be smaller than 2 MB.')
                    data = content.encode()
                if path.suffix.lower() in {'.p12', '.pfx', '.p8', '.key', '.keystore'} or re.search(rb'-----BEGIN (?:[A-Z ]*PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----', data):
                    raise ValueError('Keep signing certificates and private keys in Application signing, not project materials that may be bundled or committed.')
                if path.suffix.lower() == '.json':
                    try: json.loads(data)
                    except (ValueError, UnicodeDecodeError): raise ValueError('This JSON is invalid. Correct it before saving.') from None
                path.parent.mkdir(parents=True, exist_ok=True)
                descriptor, temporary = tempfile.mkstemp(prefix='.material-', dir=path.parent)
                try:
                    with os.fdopen(descriptor, 'wb') as stream: stream.write(data)
                    Path(temporary).replace(path)
                finally: Path(temporary).unlink(missing_ok=True)
            else: raise ValueError('Choose upload, write, delete, mkdir, or settings.')
        save_database(self.book, self.database)
        return self.info()


def preview_bytes(path: Path):
    """Modern ICNS containers carry PNG images; expose one without OS tools."""
    data = path.read_bytes()
    if path.suffix.lower() != '.icns':
        return data, mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
    import struct
    if data[:4] == b'icns' and len(data) >= 8:
        offset, images = 8, []
        while offset + 8 <= len(data):
            length = struct.unpack('>I', data[offset+4:offset+8])[0]
            if length < 8 or offset + length > len(data): break
            image = data[offset+8:offset+length]
            if image.startswith(b'\x89PNG\r\n\x1a\n'): images.append(image)
            offset += length
        if images: return max(images, key=len), 'image/png'
    return data, 'image/x-icns'
