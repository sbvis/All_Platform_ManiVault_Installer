import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / ".manivault-root").is_file())
HELPER = ROOT / 'scripts/common/dependencies/download_archive.sh'


class DownloadTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Unix recipe fixture")
    def test_failed_or_corrupt_download_never_replaces_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            curl = root / 'curl'
            curl.write_text('''#!/bin/bash
while [ "$1" != --output ]; do shift; done
shift
cp "$PAYLOAD" "$1"
exit "${CURL_STATUS:-0}"
''')
            curl.chmod(0o755)
            payload = root / 'payload'
            source = root / 'source'
            source.write_text('source contents')
            archive = root / 'cached.tar.gz'
            env = dict(os.environ, PATH=str(root) + ':' + os.environ['PATH'], PAYLOAD=str(payload))
            command = ['bash', '-c', 'set -euo pipefail; source "$1"; download_archive "$2" https://example.invalid/source', 'test', str(HELPER), str(archive)]
            for status in ['0', '22']:
                payload.write_text('<html>upstream error</html>')
                archive.write_text('existing cache')
                result = subprocess.run(command, env=dict(env, CURL_STATUS=status), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(archive.read_text(), 'existing cache')
                self.assertEqual(list(root.glob('*.part.*')), [])
            subprocess.run(['tar', '-czf', str(payload), '-C', str(root), 'source'], check=True)
            result = subprocess.run(command, env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run(['tar', '-tzf', str(archive)], check=True, capture_output=True)

    def test_generic_recipe_recovers_from_corrupt_cache_and_bad_response(self):
        import hashlib
        import importlib.util
        import io
        import sys
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT / 'scripts/common/dependencies'))
        spec = importlib.util.spec_from_file_location('recipe_download_test', ROOT / 'scripts/common/dependencies/dependency_recipe.py')
        recipe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(recipe)
        content = b'verified source archive'
        digest = hashlib.sha256(content).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / 'source.archive'
            archive.write_bytes(b'previous interrupted download')
            with patch.object(recipe.urllib.request, 'urlopen', side_effect=[io.BytesIO(b'bad response'), io.BytesIO(content)]) as fetch, patch.object(recipe.time, 'sleep'):
                recipe.download_verified('https://example.invalid/source', archive, digest)
                self.assertEqual(fetch.call_count, 2)
                self.assertEqual(archive.read_bytes(), content)
                self.assertEqual(list(Path(directory).glob('*.part.*')), [])
            with patch.object(recipe.urllib.request, 'urlopen') as fetch:
                recipe.download_verified('https://example.invalid/source', archive, digest)
                fetch.assert_not_called()
