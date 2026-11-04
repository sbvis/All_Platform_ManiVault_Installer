"""Checksum-verified, retried downloads shared by native packaging tools."""
from pathlib import Path
import hashlib
import shutil
import urllib.request

def download_verified(url: str, destination: Path, digest: str):
    def valid(path): return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest
    if valid(destination): return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix('.part')
    import time
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as response, temporary.open('wb') as output:
                shutil.copyfileobj(response, output)
            if not valid(temporary): raise ValueError('Downloaded tool failed its SHA-256 check')
            temporary.replace(destination)
            return
        except (OSError, ValueError):
            if attempt == 2: raise
            time.sleep(2 * (attempt + 1))
        finally: temporary.unlink(missing_ok=True)

