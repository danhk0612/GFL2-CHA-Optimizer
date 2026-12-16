import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from assets import download, REFERENCE
from gf2_bundle import import_bundle
from report import export, MODES, write_verified
from test_gf2_bundle import make_zip, UID


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        zip_path=self.folder/'sample.zip'
        make_zip(zip_path,'formations')
        self.data=import_bundle(zip_path,True)
        self.data['metadata']['catalogVersion']=REFERENCE
        self.db={'account_reference':{'items':[dict(id=5,name_ko='예시 파츠'),dict(id=900,name_ko='예시 재료')],
                  'doll_base_properties':[], 'doll_class_stages':[]},
                 'weapons':{'items':[dict(id=999,name_ko='예시 장비')]},
                 'dolls':{'items':[dict(id=101,duty_ko='지원',weapon_type_ko='예시',rarity=4)]}}
        for group in ('unique_keys','combined_keys','expansion_keys','common_keys'):
            self.db[group]={'items':[]}

    def test_projections(self):
        self.data['dolls'][0]['dupesCandidate']=0
        original=json.dumps(self.data)
        for mode in MODES.values():
            with self.subTest(mode=mode):
                raw=export(self.data,self.db,mode,'d1')
                self.assertNotIn(UID,raw)
                self.assertNotIn('PRIVATE',raw)
                self.assertNotIn('SECRET',raw)
                r=json.loads(raw)
                self.assertEqual(self.data['coverage'],r['coverage'])
                self.assertEqual(r['selection']['mode'],mode)
                self.assertEqual(r['dolls'][0]['dupesCandidate'],0)
                self.assertEqual(len(r['dolls']),1 if mode=='detail' else 3)
                self.assertEqual(len(r['formations']),2 if mode in ('all','party') else 0)
                if mode!='procurement':
                    self.assertEqual(r['reference']['weapons']['999'],'예시 장비')
                    self.assertEqual(r['reference']['attachments']['5'],'예시 파츠')
                    part=r['attachments']
                    first=dict(zip(part['columns'],part['rows'][0]))
                    self.assertEqual(first['weaponKey'],'w1')
                    self.assertEqual(dict(zip(part['optionColumns'],first['options'][0]))['calibrationUnitsCandidate'],0)
                if mode in ('procurement','all'):
                    self.assertEqual(r['reference']['items']['900'],'예시 재료')
                    self.assertEqual(len(r['resources']['items']['rows']),2)
                else:
                    self.assertEqual(r['resources']['items']['rows'],[])
                self.assertEqual(json.dumps(self.data),original)

    def test_saved_part_on_unselected_weapon(self):
        self.data['weapons'][0].pop('attachmentSlots')
        self.data['weapons'].append(dict(key='w2',typeId='999',dollKey=None))
        self.data['attachments'][0]['weaponKey']='w2'
        party=json.loads(export(self.data,self.db,'party'))
        part=party['attachments']
        first=dict(zip(part['columns'],part['rows'][0]))
        self.assertTrue(first['ownerOutsideSelection'])
        self.assertIsNone(first['weaponKey'])
        self.assertEqual(self.data['attachments'][0]['weaponKey'],'w2')

    def test_offline_and_version(self):
        self.data['metadata']['catalogVersion']='missing'
        out=json.loads(export(self.data,self.db))
        self.assertFalse(out['reference'])
        self.assertEqual(out,json.loads(export(self.data,None)))
        self.assertIn('catalogUnavailable',out['warnings'])

    def test_verified_write(self):
        path=self.folder/'한글 결과.json'
        raw=export(self.data,self.db)
        write_verified(path,raw)
        with self.assertRaises(ValueError):
            write_verified(path,'{')
        self.assertEqual(path.read_bytes(),raw.encode())

    def test_download_integrity(self):
        path=self.folder/'data.gz'
        checksum=hashlib.sha256(b'data').hexdigest()
        with patch('urllib.request.urlopen',return_value=io.BytesIO(b'fail')):
            with self.assertRaises(ValueError):
                download(path,'https://example.invalid',checksum,4)
        self.assertFalse(path.exists())
        with patch('urllib.request.urlopen',return_value=io.BytesIO(b'data')) as fetch:
            for _ in range(2):
                download(path,'https://example.invalid',checksum,4)
            self.assertEqual(fetch.call_count,1)
