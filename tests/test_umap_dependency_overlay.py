import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class UmapOverlayTests(unittest.TestCase):
    def test_only_installed_centrally_patched_sources_bypass_upstream_patches(self):
        shell=(ROOT/'scripts/platforms/macos/stages/build_plugins.sh').read_text()
        script=re.search(r'python3 - "\$umap_dependencies_file"[^\n]*<<\x27PYTHON\x27\n(.*?)\nPYTHON',shell,re.S).group(1)
        for installed in [False,True]:
            with self.subTest(installed=installed), tempfile.TemporaryDirectory() as directory:
                root=Path(directory); libraries=root/'libraries'; libraries.mkdir()
                manifest=root/'pins.json'
                manifest.write_text(json.dumps({'dependencies':[{'name':'umappp','source':'umap-v1','version':'v1','patch_file':'umap.patch'}]}))
                if installed:
                    cache=libraries/'umap-v1';cache.mkdir();(cache/'.installer-version').write_text('v1')
                declarations=root/'GetExternalDependencies.cmake'
                declarations.write_text('\n'.join('fetch_cpm_repo_patch('+name+' "https://example.invalid/repo" v1 "local.patch")' for name in ['umappp','knncolle_hnsw','knncolle_annoy']))
                subprocess.run([sys.executable,'-c',script,str(declarations),str(manifest),str(libraries)],check=True)
                text=declarations.read_text()
                self.assertIn('fetch_cpm_repo_patch(knncolle_hnsw',text)
                self.assertIn('fetch_cpm_repo_patch(knncolle_annoy',text)
                self.assertIn(('fetch_cpm_repo(' if installed else 'fetch_cpm_repo_patch(')+'umappp',text)
