import io
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch
from installer_runtime import server as app
from installer_runtime.common.database import load_database, save_database
from installer_runtime.common.platform import installer_suffixes
import test_management as fixtures


class BulkManagerDeletionTests(unittest.TestCase):
    def setUp(self): fixtures.ManagementTests.setUp(self)

    def test_plugin_bulk_removal_is_atomic_and_core_is_protected(self):
        project=app.read_rows('Projects')[0];profile=project['Profile ID']
        rows=[row for row in app.read_rows('Repositories') if row['Profile ID']==profile]
        plugins=[row for row in rows if row['Group']!='core'][:2]
        items=[];paths=[]
        source=self.root/project['Source root']
        for row in plugins:
            path=source/row['Repository'];path.mkdir(parents=True);(path/'CMakeLists.txt').write_text('fixture')
            paths.append(path)
            items.append({'kind':'repository','values':{key:str(row[key]) for key in ['Profile ID','Order','Repository']}})
        core=next(row for row in rows if row['Group']=='core')
        core_item={'kind':'repository','values':{key:str(core[key]) for key in ['Profile ID','Order','Repository']}}
        with self.assertRaisesRegex(ValueError,'core'):
            app.bulk_delete({'items':[*items,core_item],'confirmed':True})
        self.assertTrue(all(path.exists() for path in paths))
        result=app.bulk_delete({'items':items,'confirmed':True})
        self.assertEqual(result['count'],2)
        self.assertTrue(all(not path.exists() for path in paths))
        remaining=app.read_rows('Repositories')
        self.assertTrue(any(row['Profile ID']==profile and row['Group']=='core' for row in remaining))
        self.assertTrue(all(not any(row['Profile ID']==profile and row['Repository']==old['Repository'] for row in remaining) for old in plugins))

    def test_installer_bulk_removal_includes_signature_sidecars(self):
        output=self.root/'application';output.mkdir()
        suffix=installer_suffixes()[0]
        for name in ['one','two']:
            artifact=output/(name+suffix);artifact.write_bytes(b'fixture')
            artifact.with_name(artifact.name+'.asc').write_text('signature')
            artifact.with_name(artifact.name+'.public-key.asc').write_text('public')
        records=app.collect_installers()
        items=[{'kind':'installer','values':{'id':record['id']}} for record in records]
        app.bulk_delete({'items':items,'confirmed':True})
        self.assertEqual(list(output.iterdir()),[])

    def test_missing_selection_is_rejected_before_deleting_any_files(self):
        output=self.root/'application';output.mkdir()
        path=output/('fixture'+installer_suffixes()[0]);path.write_bytes(b'keep')
        record=app.collect_installers()[0]
        items=[{'kind':'installer','values':{'id':record['id']}},{'kind':'installer','values':{'id':'missing'}}]
        with self.assertRaises(ValueError):app.bulk_delete({'items':items,'confirmed':True})
        self.assertEqual(path.read_bytes(),b'keep')

    def test_installer_list_uses_output_or_test_location(self):
        output=self.root/'application';output.mkdir()
        copy_to=self.root/'installer_inbox';copy_to.mkdir()
        test_location=self.root/'test_installer';test_location.mkdir()
        suffix=installer_suffixes()[0]
        (output/('output'+suffix)).write_bytes(b'output')
        (copy_to/('copy'+suffix)).write_bytes(b'copy')
        (test_location/('test'+suffix)).write_bytes(b'test')
        settings=app.read_settings()
        settings.update({'Out path':str(output),'In path':str(copy_to),'Test location':str(test_location),'Test installer':'false'})
        app.save_settings(settings)
        self.assertEqual([item['name'] for item in app.collect_installers()],['output'+suffix])
        settings['Test installer']='true'
        app.save_settings(settings)
        self.assertEqual([item['name'] for item in app.collect_installers()],['test'+suffix])

    def test_installer_api_uses_one_settings_snapshot_for_mode_and_list(self):
        output=self.root/'application';output.mkdir()
        test_location=self.root/'test_installer';test_location.mkdir()
        suffix=installer_suffixes()[0]
        (output/('output'+suffix)).write_bytes(b'output')
        (test_location/('test'+suffix)).write_bytes(b'test')
        test_settings={'Out path':str(output),'In path':str(self.root/'installer_inbox'),
                       'Test location':str(test_location),'Test installer':'true'}
        normal_settings={**test_settings,'Test installer':'false'}
        handler=object.__new__(app.Handler)
        handler.path='/api/installers'
        handler.send_json=MagicMock()
        with patch.object(app,'read_settings',side_effect=[test_settings,normal_settings]) as read:
            handler.handle_get()
        payload=handler.send_json.call_args.args[0]
        self.assertEqual(read.call_count,1)
        self.assertEqual([item['name'] for item in payload['installers']],['test'+suffix])
        self.assertEqual(payload['settings']['Test installer'],'true')

    def test_settings_api_saves_test_installer_mode(self):
        values=app.read_settings()
        values['Test installer']='true'
        body=json.dumps({'values':values}).encode()
        handler=object.__new__(app.Handler)
        handler.path='/api/settings'
        handler.headers={'Content-Length':str(len(body)),'Content-Type':'application/json'}
        handler.rfile=io.BytesIO(body)
        handler.send_json=MagicMock()
        with patch.object(app,'external_live_run',return_value=None):
            handler.do_POST()
        response=handler.send_json.call_args.args[0]
        self.assertEqual(response['settings']['Test installer'],'true')
        self.assertEqual(app.read_settings()['Test installer'],'true')
