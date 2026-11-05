"""Portable saved folder references and readable machine-independent build output."""
from pathlib import Path, PureWindowsPath
import os
import re
import tempfile


def portable_path(value, workspace: Path):
    path = Path(value).expanduser()
    if not path.is_absolute():
        return path.as_posix()
    path = path.resolve()
    root = workspace.resolve()
    if path.is_relative_to(root):
        return path.relative_to(root).as_posix() or '.'
    home = Path.home().resolve()
    if path.is_relative_to(home):
        return '~/' + path.relative_to(home).as_posix()
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:
        raise ValueError('Choose a folder relative to this workspace or your home directory so the saved setting remains portable.') from None


def display_path(value, workspace: Path):
    try:
        return portable_path(value, workspace)
    except ValueError:
        return '<external>/' + PureWindowsPath(str(value)).name


def display_text(value, workspace: Path):
    text = str(value)
    urls = []
    def protect(match):
        urls.append(match.group(0)); return f'URLPLACEHOLDER{len(urls)-1}END'
    text = re.sub(r'https?://[^\s<>"\']+', protect, text)
    substitutions = [(str(workspace.resolve()), '.'), (str(Path.home().resolve()), '~'),
                     (tempfile.gettempdir(), '<temporary>')]
    for key, label in [('TMPDIR','<temporary>'),('TEMP','<temporary>'),('VULKAN_SDK','<Vulkan SDK>'),('LOCALAPPDATA','<local-data>'),('ProgramFiles','<tools>'),('ProgramFiles(x86)','<tools>')]:
        if os.environ.get(key): substitutions.append((os.environ[key].rstrip('/\\'), label))
    substitutions += [('/private/tmp','<temporary>'),('/tmp','<temporary>'),('/opt/homebrew','<tools>'),('/opt/miniconda3','<tools>/python'),('/usr/local','<tools>'),('/Applications','<applications>'),('/Library','<system>'),('/System','<system>'),('/usr','<system>'),('/lib64','<system>/lib64'),('/lib','<system>/lib'),('/bin','<system>/bin')]
    # Resolve longest prefixes first so a workspace inside a home folder remains
    # workspace-relative rather than exposing the machine's home directory.
    for original, replacement in sorted(substitutions, key=lambda item: len(item[0]), reverse=True):
        if not original or original in {'/', '\\'}: continue
        variants = {original, original.replace('\\','/'), original.replace('/','\\'), original.replace('\\','\\\\')}
        for variant in variants:
            text = re.sub(re.escape(variant), lambda _: replacement, text, flags=re.I if os.name=='nt' else 0)
    text = re.sub(r'\b[A-Za-z]:[\\/][^\s"\'<>]+', lambda match: '<external>/' + PureWindowsPath(match.group(0)).name, text)
    text = re.sub(r'(?<![\w.:~>])/(?:[^\s"\'<>/]+/)+[^\s"\'<>]*', lambda match: '<external>/' + match.group(0).rstrip('/').rsplit('/',1)[-1], text)
    for index, url in enumerate(urls): text = text.replace(f'URLPLACEHOLDER{index}END',url)
    return text
