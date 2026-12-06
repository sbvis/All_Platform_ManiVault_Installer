"""Host selection and portable filesystem/process operations; no saved host paths."""
from __future__ import annotations
import os
from pathlib import Path
import platform
import subprocess


def host(system: str | None = None) -> str:
    name = system or platform.system()
    try:
        return {'Darwin': 'macos', 'macOS': 'macos', 'macos': 'macos',
                'Windows': 'windows', 'windows': 'windows', 'Linux': 'linux',
                'linux': 'linux'}[name]
    except KeyError:
        raise ValueError(f'Unsupported operating system: {name}') from None


def architecture(machine: str | None = None) -> str:
    native_machine = os.environ.get('PROCESSOR_ARCHITEW6432') if machine is None and os.name == 'nt' else None
    value = (machine or native_machine or platform.machine()).lower()
    if value in {'arm64', 'aarch64'}:
        return 'arm64'
    if value in {'x86_64', 'amd64', 'x64'}:
        return 'x64'
    raise ValueError(f'Unsupported CPU architecture: {value}')


def installer_suffixes(system: str | None = None) -> tuple[str, ...]:
    return {'macos': ('.dmg',), 'windows': ('.exe', '.msi'),
            'linux': ('.AppImage', '.deb', '.rpm')}[host(system)]


def open_folder(path: Path) -> None:
    if host() == 'windows':
        os.startfile(str(path))
    else:
        subprocess.Popen(['open' if host() == 'macos' else 'xdg-open', str(path)])


def process_tree(pid: int, action: str) -> None:
    import psutil
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        processes = [parent, *children] if action == 'suspend' else [*reversed(children), parent]
        for process in processes:
            try:
                getattr(process, action)()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except psutil.NoSuchProcess:
        pass


def stop_command(pid: int, system: str | None = None) -> str:
    if not isinstance(pid, int) or pid <= 0:
        raise ValueError('Invalid process ID')
    return f'taskkill /PID {pid} /T /F' if host(system) == 'windows' else f'kill {pid}'


def process_alive(pid: int) -> bool:
    if os.name == 'nt':
        import psutil
        return psutil.pid_exists(pid)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def choose_folder(prompt: str) -> str:
    if host() == 'macos':
        result = subprocess.run(['osascript', '-e', 'POSIX path of (choose folder with prompt "' + prompt.replace('"', '') + '")'], text=True, capture_output=True)
        if result.returncode: raise ValueError('Folder selection was cancelled.')
        return result.stdout.strip()
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk(); root.withdraw()
    try:
        result = filedialog.askdirectory(title=prompt, mustexist=False)
        if not result: raise ValueError('Folder selection was cancelled.')
        return result
    finally:
        root.destroy()


def target_architecture(system: str | None = None) -> str:
    # Qt 6.10 Windows ARM64 uses its own native kit; the x64-hosted
    # cross-compiled kit does not contain the application's Qt WebEngine.
    # Keep one native installer per architecture; Windows executables are not
    # universal binaries like the macOS fat binaries.
    return architecture()
