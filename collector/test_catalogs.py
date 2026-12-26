import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import catalogs as c
from report import export, MODES
from test_compatibility import read_sample


def sample_catalog(reference='a'*64,version='table.52401.2',name='새 인형',edit=None):
    source=version.split('.')[1]
    game='4.1.23'
    tables={}
    for key in c.SECTIONS:
        rows=[dict(id=101,name_ko='예시 장비')]
        if key=='dolls':
            rows=[dict(id=code,name_ko=label,duty_ko='지원',weapon_type_ko='도검',rarity=4)
                  for code,label in [(101,'첫째'),(102,'둘째'),(103,name)]]
        if key=='weapons':
            rows=[dict(id=999,name_ko='모형 무기')]
        if key=='account_reference':
            rows=[dict(id=900,name_ko='재료'),dict(id=901,name_ko='')]
        tables[key]=dict(schema_version=1,source_table_version=source,count=len(rows),items=rows)
    tables['account_reference'].update(doll_base_properties=[dict(id=101,class_group_id=12)],
            doll_class_stages=[dict(class_group_id=12,stage=5,level_cap=75)])
    tables['game_version']=dict(game_version=game,source_table_version=source)
    bundle=dict(schema_version=2,data_version=version,datasets=tables)
    if edit:
        edit(bundle)
    raw=gzip.compress(json.dumps(bundle).encode(),mtime=0)
    spec=c.Catalog(reference,version,hashlib.sha256(raw).hexdigest(),len(raw),game)
    return spec,raw


def public_data(spec,raw,api=c.API):
    source=spec.version.split('.')[1]
    core=dict(type='core_gzip',path=spec.path,sha256=spec.digest,bytes=spec.size)
    approval=dict(schema='gf2-reference-approval-1',status='approved',reference_sha256=spec.reference,
                  source_table_version=source,reference_input={'sha256':'5'*64})
    ref=dict(reference_sha256=spec.reference,status='approved',source_table_version=source,
             latest='exporter-reference/latest.json',approval='exporter-reference/approval.json')
    head=dict(schema_version=2,game_version=spec.game,data_version=spec.version,bundles={'core_gzip':core},
              source_table_version=source,reference_input=approval['reference_input'],exporter_reference=ref,
              exporter_reference_packs={spec.reference:'ignored','b'*64:'ignored'})
    return {api+'manifest.json':json.dumps(head).encode(),
            api+'exporter-reference/latest.json':json.dumps(dict(schema='gf2-reference-csv-1',
                   reference_sha256=spec.reference)).encode(),
            api+'exporter-reference/approval.json':json.dumps(approval).encode(),api+spec.path:raw}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(c,'HOME',self.home))
        self.spec,self.raw=sample_catalog()
        self.public=public_data(self.spec,self.raw)
        def fetch(url,limit):
            value=self.public[url]
            self.assertLessEqual(len(value),limit)
            return value
        self.fetch=self.enterContext(patch.object(c,'fetch_bytes',side_effect=fetch))

    def test_online_offline_and_recheck(self):
        db,archive=c.sync_latest()
        self.assertIn('b'*64,archive)
        self.assertEqual(db['_catalog'],self.spec)
        self.assertEqual(self.fetch.call_count,4)
        self.fetch.reset_mock()
        c.sync_latest()
        self.assertEqual(self.fetch.call_count,3)
        self.fetch.reset_mock()
        self.public.clear()
        self.assertEqual(c.resolve(self.spec.reference),(db,''))
        self.assertEqual(c.resolve('e'*64)[0],None)
        self.fetch.assert_not_called()

    def test_game_patch_new_reference_and_offline_restore(self):
        before,_=c.sync_latest()
        updated,raw=sample_catalog('b'*64,'table.53002.1','다른 이름')
        self.public.update(public_data(updated,raw))
        after,_=c.sync_latest()
        data=read_sample(edit=lambda d:d['dolls.csv'][2].update(rank_reference_status='field_absent'))
        self.assertNotIn('name',data['dolls'][2])
        self.assertNotIn('dupesCandidate',data['dolls'][2])
        c.enrich(data,after)
        self.assertNotIn('name',data['dolls'][2])
        self.assertIn('catalogUnavailable',json.loads(export(data,after))['warnings'])
        self.assertEqual(c.cached(data['metadata']['catalogVersion'])[0],before)
        self.assertEqual(c.cached(updated.reference)[0],after)
        c.enrich(data,before)
        self.assertEqual(data['dolls'][2]['name'],'새 인형')
        self.assertEqual(data['dolls'][2]['dupesCandidate'],0)
        self.assertNotIn('d3:unknownName',data['warnings'])
        self.assertNotIn('d3:rankFieldAbsent',data['warnings'])
        original=json.dumps(data)
        for mode in MODES.values():
            out=json.loads(export(data,before,mode,'d1'))
            self.assertEqual(out['reference']['version'],self.spec.version)
            self.assertNotIn('catalogUnavailable',out['warnings'])
            if mode!='procurement':
                self.assertEqual(out['reference']['weapons']['999'],'모형 무기')
                self.assertEqual(out['dolls'][0]['levelCap'],75)
        self.assertEqual(json.dumps(data),original)

    def test_same_version_new_digest_and_rollback(self):
        before,_=c.sync_latest()
        updated,raw=sample_catalog(name='수정된 이름')
        self.public.update(public_data(updated,raw))
        after,_=c.sync_latest()
        self.assertNotEqual(before,after)
        self.assertEqual(c.cached(updated.reference),(after,''))
        (updated.folder/(updated.digest+'.gz')).write_bytes(b'broken')
        restored,notice=c.cached(updated.reference)
        self.assertEqual(restored,before)
        self.assertTrue(notice)
        self.assertEqual(c.sync_latest()[0],after)
        self.assertEqual(c.cached(updated.reference),(after,''))

    def test_invalid_new_catalog_leaves_old_index_untouched(self):
        before,_=c.sync_latest()
        index=self.spec.folder/'index.json'
        old=index.read_bytes()
        for edit in (lambda b:b.update(data_version='table.101.2'),
                     lambda b:b['datasets']['dolls']['items'][0].update(name_ko=''),
                     lambda b:b['datasets']['dolls']['items'][1].update(id=101),
                     lambda b:b['datasets']['weapons'].update(source_table_version='2'),
                     lambda b:b['datasets']['account_reference'].pop('doll_class_stages'),
                     lambda b:b['datasets']['dolls'].update(count=999)):
            updated,raw=sample_catalog(version='table.52401.3',edit=edit)
            self.public.update(public_data(updated,raw))
            db,archive=c.sync_latest()
            self.assertIsNone(db)
            self.assertIn('b'*64,archive)
            self.assertEqual(index.read_bytes(),old)
            self.assertEqual(c.cached(self.spec.reference),(before,''))
        updated,raw=sample_catalog(version='table.52401.3')
        self.public.update(public_data(updated,bytes(len(raw))))
        self.assertIsNone(c.sync_latest()[0])
        self.assertEqual(index.read_bytes(),old)

    def test_reject_wrong_approval_or_untrusted_path(self):
        for key,change in (('manifest.json',lambda m:m['bundles']['core_gzip'].update(path='https://example.invalid')),
                           ('manifest.json',lambda m:m['exporter_reference'].update(status='pending')),
                           ('exporter-reference/latest.json',lambda a:a.update(reference_sha256='b'*64)),
                           ('exporter-reference/approval.json',lambda a:a.update(reference_sha256='b'*64)),
                           ('exporter-reference/approval.json',lambda a:a.update(status='review'))):
            self.public.update(public_data(self.spec,self.raw))
            url=c.API+key
            doc=json.loads(self.public[url])
            change(doc)
            self.public[url]=json.dumps(doc).encode()
            with self.assertRaises(ValueError):
                c.sync_latest()
            self.assertFalse(self.spec.folder.exists())
        self.assertTrue(all(req.args[0].startswith(c.API) for req in self.fetch.call_args_list))

    def test_public_history_only_for_known_references(self):
        previous,raw=sample_catalog('b'*64,'table.50234.1')
        commit='c'*40
        root=c.ROOT+commit+'/'
        self.public[c.HISTORY]=json.dumps([dict(sha=commit)]).encode()
        self.public[root+'latest.json']=json.dumps({'exporter_reference':{'reference_sha256':previous.reference}}).encode()
        self.public.update(public_data(previous,raw,root+'api/v1/'))
        db,notice=c.resolve(previous.reference,{previous.reference})
        self.assertFalse(notice)
        self.assertEqual(db['_catalog'],previous)
        self.assertTrue(all(previous.reference not in req.args[0] for req in self.fetch.call_args_list))
        self.fetch.reset_mock()
        self.assertIsNone(c.resolve('3'*64,{previous.reference})[0])
        self.fetch.assert_not_called()

    def test_failed_write_cannot_replace_previous_catalog(self):
        before,_=c.sync_latest()
        updated,raw=sample_catalog(name='후속')
        self.public.update(public_data(updated,raw))
        with patch.object(Path,'replace',side_effect=OSError('disk full')):
            self.assertIsNone(c.sync_latest()[0])
        self.assertEqual(c.cached(self.spec.reference),(before,''))

    def test_damaged_index_entry_preserves_other_versions(self):
        before,_=c.sync_latest()
        index=self.spec.folder/'index.json'
        good=json.loads(index.read_bytes())
        index.write_text(json.dumps([{'incomplete':True},*good]),encoding='utf8')
        cached,warning=c.cached(self.spec.reference)
        self.assertTrue(warning)
        self.assertEqual(cached,before)
        self.assertEqual(c.sync_latest()[0],before)
        self.assertEqual(json.loads(index.read_bytes()),good)
