import base64
import json
import os
from pathlib import Path
import unittest
from installer_runtime.common.materials import ProjectMaterials
from installer_runtime.common.database import load_database, save_database
import test_management as fixtures

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / '.manivault-root').is_file())


class ProjectMaterialTests(unittest.TestCase):
    def setUp(self):
        fixtures.ManagementTests.setUp(self)
        book=load_database(self.db)
        projects=list(book['Projects'].iter_rows(values_only=True)); headers=projects[0]
        self.profile=projects[1][headers.index('Profile ID')]
        assets=list(book['InstallerAssets'].iter_rows(values_only=True)); columns=assets[0]
        row=next(row for row in assets[1:] if row[0]==self.profile)
        self.base=self.root/row[columns.index('Installer materials root')]
        self.base.mkdir(parents=True)
        book.close()

    def manager(self,system='macos'):
        return ProjectMaterials(self.root,self.db,self.profile,system)

    def test_every_project_material_template_has_platform_scoped_assets(self):
        projects = ROOT / 'installer_materials/projects'
        for project in sorted(path for path in projects.iterdir() if path.is_dir()):
            with self.subTest(project=project.name):
                required = {
                    'macos': ('*.icns', 'dmg-background-*.png', 'folderIcons-*'),
                    'windows': ('app-icon.png', 'installer-background.png'),
                    'linux': ('app-icon.png',),
                }
                for platform, materials in required.items():
                    folder = project / platform
                    self.assertTrue(folder.is_dir(), f'{project.name} is missing {platform}/')
                    for material in materials:
                        self.assertTrue(any(folder.glob(material)), f'{project.name} is missing {platform}/{material}')

    def test_add_edit_upload_view_and_delete_clear_only_this_projects_role(self):
        with self.manager() as manager:
            manager.mutate({'action':'write','path':'app.json','content':'{"name":"first"}'})
            self.assertEqual(json.loads(manager.read('app.json')['content'])['name'],'first')
            manager.mutate({'action':'settings','mappings':{'App JSON':'app.json'},'customization':True})
            manager.mutate({'action':'write','path':'app.json','content':'{"name":"changed"}'})
            manager.mutate({'action':'mkdir','path':'pictures'})
            data=base64.b64encode(b'\x89PNG\x00fixture').decode()
            manager.mutate({'action':'upload','path':'pictures/icon.png','data':data})
            self.assertEqual(manager.read('pictures/icon.png')['mime'],'image/png')
            self.assertFalse(manager.read('pictures/icon.png')['editable'])
            result=manager.mutate({'action':'delete','path':'app.json'})
            self.assertEqual(result['mappings']['App JSON'],'')
        self.assertFalse((self.base/'app.json').exists())
        self.assertTrue((self.base/'pictures/icon.png').exists())

    def test_invalid_json_and_cross_platform_escape_are_rejected(self):
        with self.manager() as manager:
            for path in ['../outside','/private/secret','C:/secret','folder\\secret','CON.txt','folder/trailing.']:
                with self.subTest(path=path),self.assertRaises(ValueError):manager.path(path)
            with self.assertRaisesRegex(ValueError,'JSON'):
                manager.mutate({'action':'write','path':'broken.json','content':'{broken'})
            self.assertFalse((self.base/'broken.json').exists())
            with self.assertRaisesRegex(ValueError,'Application signing'):
                manager.mutate({'action':'upload','path':'secret.p12','data':base64.b64encode(b'fixture').decode()})

    def test_external_symlink_cannot_be_read_or_written(self):
        if os.name=='nt':self.skipTest('Symlink creation requires Windows privilege')
        outside=self.root/'private.txt';outside.write_text('keep private')
        (self.base/'link.txt').symlink_to(outside)
        with self.manager() as manager:
            with self.assertRaises(ValueError):manager.read('link.txt')
            with self.assertRaises(ValueError):manager.mutate({'action':'write','path':'link.txt','content':'overwrite'})
            manager.mutate({'action':'delete','path':'link.txt'})
        self.assertEqual(outside.read_text(),'keep private')

    def test_roles_are_platform_specific_and_paths_remain_relative(self):
        with self.manager('windows') as manager:
            (self.base/'app.ico').write_bytes(b'fixture')
            result=manager.mutate({'action':'settings','mappings':{'Windows icon':'app.ico'},'customization':False})
            self.assertIn('Windows icon',result['mappings'])
            self.assertNotIn('DMG background',result['mappings'])
            with self.assertRaises(ValueError):manager.mutate({'action':'settings','mappings':{'DMG background':'app.ico'}})
        book=load_database(self.db); rows=list(book['InstallerAssets'].iter_rows(values_only=True));columns=rows[0]
        row=next(row for row in rows[1:] if row[0]==self.profile)
        self.assertFalse(Path(row[columns.index('Windows icon')]).is_absolute());book.close()
