import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class UmapOverlayTests(unittest.TestCase):
    def test_only_installed_centrally_patched_sources_bypass_upstream_patches(self):
        for installed in [False,True]:
            with self.subTest(installed=installed), tempfile.TemporaryDirectory() as directory:
                root=Path(directory); libraries=root/'libraries'; libraries.mkdir()
                manifest=root/'pins.json'
                manifest.write_text(json.dumps({'dependencies':[{'name':'umappp','source':'umap-v1','version':'v1','patch_file':'umap.patch'}]}))
                if installed:
                    cache=libraries/'umap-v1';cache.mkdir();(cache/'.installer-version').write_text('v1')
                requirements=root/'requirements.json'
                requirements.write_text(json.dumps({'records':[]}))
                declarations=root/'GetExternalDependencies.cmake'
                declarations.write_text('\n'.join('fetch_cpm_repo_patch('+name+' "https://example.invalid/repo" v1 "local.patch")' for name in ['umappp','knncolle_hnsw','knncolle_annoy']))
                helper=ROOT/'scripts/common/dependencies/prepare_umap_cmake_declarations.py'
                command=[sys.executable,str(helper),str(declarations),'--manifest',str(manifest),
                         '--requirements',str(requirements),'--libraries',str(libraries),'--project','example']
                subprocess.run(command,check=True)
                text=declarations.read_text()
                self.assertIn('fetch_cpm_repo_patch(knncolle_hnsw',text)
                self.assertIn('fetch_cpm_repo_patch(knncolle_annoy',text)
                self.assertIn(('fetch_cpm_repo(' if installed else 'fetch_cpm_repo_patch(')+'umappp',text)
                if installed:
                    subprocess.run(command,check=True)
                    self.assertEqual(declarations.read_text(),text)
