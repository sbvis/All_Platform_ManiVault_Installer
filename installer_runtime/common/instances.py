"""Discover this user's Studio servers; never terminate an arbitrary PID."""
from __future__ import annotations
import contextlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
from installer_runtime.common import locking as fcntl
from installer_runtime.common.platform import stop_command


def discover(root: Path, current_pid: int) -> list[dict]:
    candidates = {current_pid: root}
    if os.name == 'nt':
        import psutil
        lines = []
        for process in psutil.process_iter(['pid', 'cmdline', 'username']):
            try:
                if process.info['username'] == psutil.Process().username():
                    lines.append(str(process.pid) + ' ' + ' '.join(process.info['cmdline'] or []))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        result = subprocess.CompletedProcess([], 0, stdout='\n'.join(lines))
    else:
        result = subprocess.run(['ps','-U',str(os.getuid()),'-o','pid=,command='],text=True,capture_output=True,timeout=3)
    for line in result.stdout.splitlines():
        match = re.match(r'\s*(\d+)\s+(.+)',line)
        if not match: continue
        script = re.search(r'\s((?:[A-Za-z]:[\\/]|/).+?[\\/](?:installer_app\.py|installer_runtime[\\/]server\.py))(?=\s|$)',match[2])
        if script:
            path = Path(script[1])
            candidates[int(match[1])] = path.parent.parent if path.name == 'server.py' else path.parent
    instances = []
    for pid, directory in candidates.items():
        try:
            info_file = directory / '.installer_runtime/server/instance.json'
            if not info_file.is_file(): info_file = directory / '.installer_app.json'
            info=json.loads(info_file.read_text())
            port=int(info['port'])
            if int(info['pid'])!=pid or not 0<port<65536: continue
            record={'pid':pid,'port':port,'workspace':str(directory),'current':pid==current_pid,'responding':False,'managed':False,'busy':False}
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health',timeout=.5) as response: health=json.load(response)
                if int(health.get('pid',0))==pid:
                    record.update(responding=True,managed=health.get('instanceControl')==1,busy=bool(health.get('busy')))
            except (OSError,ValueError): pass
            instances.append(record)
        except (OSError,ValueError,KeyError,TypeError): continue
    healthy=sum(item['responding'] for item in instances)
    for item in instances:
        item['canStop']=healthy>1 and item['responding'] and item['managed'] and not item['busy']
        item['terminalCommand']=stop_command(item['pid'])
    return instances


@contextlib.contextmanager
def shutdown_lock():
    # Shared by clones of this app, so two stop requests cannot remove the last server.
    path=Path(tempfile.gettempdir())/f'manivault-studio-instances-{getattr(os, "getuid", lambda: os.environ.get("USERNAME", "user"))()}.lock'
    descriptor=os.open(path,os.O_CREAT|os.O_RDWR|getattr(os, "O_NOFOLLOW", 0),0o600)
    with os.fdopen(descriptor,'a+') as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def validate_shutdown(instances: list[dict], expected_pid: int, current_pid: int, busy: bool):
    if expected_pid!=current_pid: raise ValueError('The selected process changed. Refresh the instance list.')
    if sum(item['responding'] for item in instances)<2:
        raise ValueError('The last app instance can only be stopped from Terminal.')
    if busy: raise ValueError('This instance has a running build. Finish or stop the build first.')
