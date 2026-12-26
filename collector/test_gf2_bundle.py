import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from collect import main, wait_bundle, copy_protected_bundle
from gf2_bundle import import_bundle, BUNDLE

# Public CSV column names, release 1.6.2. No upstream code runs in these tests.
HEADERS = {
    'weapon_slot_observations.csv':'weapon_uid wire_position attachment_uid'.split(),
    'formation_slot_skill_variants.csv':'formation_position slot_position variant_position submode_code active skill_count'.split(),
    'formation_slot_skills.csv':'formation_position slot_position variant_position skill_position skill_id parameter_code reference_status'.split(),
    'attachments.csv': 'uid part_id upgrade_plan_id upgrade_level_candidate upgrade_reference_status field5_observation_status field6_observation_status weapon_uid affix_reference_status affix_count calibration_status calibration_observation_source'.split(),
    'common_keys.csv': 'uid key_id key_type key_type_reference_status evolution_observation_status evolution_option_count_candidate evolution_stat_code_1 evolution_stage_candidate_1 evolution_stat_code_2 evolution_stage_candidate_2 evolution_stat_code_3 evolution_stage_candidate_3'.split(),
    'items.csv': 'item_id quantity item_category_code item_rarity_code item_reference_status gift_base_affinity_candidate gift_reference_status'.split(),
    'doll_core_slots.csv': 'doll_id slot uid'.split(),
    'remolding_details.csv': 'uid model_id model_reference_status'.split(),
    'remolding_options.csv': 'uid position option_id feature_group_id option_level option_reference_status'.split(),
    'attachment_affixes.csv': 'uid position affix_group_id affix_id stat_code roll_units value_type_code min_roll_units max_roll_units calibration_units_candidate calibration_flag_bit12 stat_unit_candidate base_stat_milli_candidate amplification_percent_candidate amplified_stat_milli_candidate'.split(),
    'formation_saved_groups.csv': 'formation_position formation_name slot_count'.split(),
    'formation_slots.csv': 'formation_position formation_name slot_position doll_id weapon_uid weapon_reference_status core_present core_level core_model_id core_model_status core_slots_present fixed_keys_present expansion_keys_present skill_setting_present skill_mode_code attachment_ref_count common_key_ref_count bond_key_ref_count fixed_key_count expansion_key_count skill_variant_count movement_directive_code_candidate movement_directive_status'.split(),
    'formation_slot_equipment_refs.csv': 'formation_position slot_position source_field reference_kind reference_position uid reference_status key_role key_model_id key_type key_type_reference_status'.split(),
    'formation_slot_key_ids.csv': 'formation_position slot_position key_kind key_position key_id reference_status'.split(),
    'equipment_owner_links.csv': 'kind uid owner_field_present owner_doll_id reference_status'.split(),
    'equipment-state.csv': 'schema bundle_sha256 kind uid model_id observation lock_candidate read_dot_candidate skin_use_candidate'.split(),
    'dolls.csv': 'doll_id level rank class_stage class_stage_reference_status weapon_uid grade_record_id_candidate rank_reference_status'.split(),
    'weapons.csv': 'uid item_id level rank equipped_doll_id owner_reference_status weapon_skin_item_id weapon_skin_reference_status static_level_cap static_rank_cap level_reference_status rank_reference_status'.split(),
    'doll_progress.csv': 'doll_id costume_id costume_state_raw affinity_present affinity_level affinity_cumulative_xp core_present core_level core_model_id core_slots_present skill_present skill_mode_raw skill_submode_raw fixed_keys_present common_keys_present common_uids_present helix_present expansion_keys_present expansion_stage_raw bond_keys_present bond_uids_present affinity_reference_status core_model_reference_status costume_model_reference_status costume_wardrobe_state_status skill_variant_count skill_active_variant_position skill_active_entry_count movement_directive_code_candidate movement_directive_status conditional_directive_status part_index_low_candidate part_index_middle_candidate part_index_high_candidate part_index_fourth_candidate upper_part_index_candidate lower_part_index_candidate leg_part_index_candidate part_projection_status'.split(),
    'doll_skills.csv': 'doll_id position skill_id parameter_raw skill_prefix_code_candidate condition_type_code_candidate priority_code_candidate once_only_candidate condition_type_label priority_label parameter_projection_status'.split(),
    'doll_helix.csv': 'doll_id position value_raw mask_set_bit_count_candidate mask_pattern_status helix_group_id static_node_count helix_group_reference_status'.split(),
    'doll_key_values.csv': 'doll_id kind position value'.split(),
    'panel-state.csv': 'schema bundle_sha256 doll_id management_stage_candidate oath_state_candidate food_observation attack_xp_candidate defense_xp_candidate hp_xp_candidate element_xp_candidate unmapped_food_nonzero'.split(),
}

UID='9007199254740993007'


def raw_csv(name,rows):
    fp=io.StringIO(newline='')
    writer=csv.DictWriter(fp,HEADERS[name])
    writer.writeheader()
    writer.writerows(rows)
    return fp.getvalue().encode('utf-8-sig')


def digest(blob):
    return dict(bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest())


def make_zip(path,case='ok',*,metadata=None,edit=None):
    data={
        'attachments.csv':[dict(uid=41,part_id=5,weapon_uid=UID,affix_count=1),
                           dict(uid=42,part_id=5,weapon_uid=0,affix_count=0)],
        'attachment_affixes.csv':[dict(uid=41,position=1,affix_id=22,stat_code=4,roll_units=37,
                                       calibration_units_candidate=0)],
        'common_keys.csv':[dict(uid=UID,key_id=9,key_type=2),dict(uid=72,key_id=9,key_type=2)],
        'items.csv':[dict(item_id=900,quantity=0,item_category_code=2),dict(item_id=901,quantity=37)],
        'remolding_details.csv':[dict(uid=51,model_id=601)],
        'remolding_options.csv':[dict(uid=51,position=1,option_id=333,option_level=3)],
        'equipment_owner_links.csv':[dict(kind=kind,uid=uid,owner_doll_id=owner,reference_status=status)
            for kind,uid,owner,status in [('remolding',51,101,'verified'),('common_key',UID,101,'verified'),
                                           ('common_key',72,'','detached')]],
        'doll_core_slots.csv':[dict(doll_id=101,slot=1,uid=51)],
        'formation_saved_groups.csv':[],
        'formation_slots.csv':[],
        'formation_slot_equipment_refs.csv':[],
        'formation_slot_key_ids.csv':[],
        'dolls.csv':[dict(doll_id=101,level=60,rank=6,class_stage=5,weapon_uid=UID),
                     dict(doll_id=102,level=1,rank=0),dict(doll_id=103,level=2)],
        'weapons.csv':[dict(uid=UID,item_id=999,level=60,rank=1,equipped_doll_id=101)],
        'doll_progress.csv':[dict(doll_id=i,affinity_present=int(i==101),core_present=0,
                                  affinity_level=9 if i==101 else None) for i in range(101,104)],
        'doll_helix.csv':[dict(doll_id=101,position=1,value_raw=0)],
        'doll_skills.csv':[dict(doll_id=101,position=1,skill_id=557)],
        'doll_key_values.csv':[dict(doll_id=101,position=1,kind='fixed_keys',value=10),
                               dict(doll_id=101,position=1,kind='common_uids',value=UID)],
    }
    if case=='alternate':
        data['weapons.csv'][0]['equipped_doll_id']=1075
        data['dolls.csv'][0]['weapon_uid']=''
        data['additional_doll_observations.csv']=[dict(doll_id=1075,level=1,rank='',
            weapon_uid=UID,weapon_reference_status='verified',promotion_base_doll_id=101,
            promotion_promoted_doll_id=1075,promotion_reference_status='catalog_pair_linked')]
    if case in ('formations','badref','mixedstate','badoption','badslot','badskill','conflict'):
        data['weapon_slot_observations.csv']=[
            dict(weapon_uid=UID,wire_position=1,attachment_uid=41),
            dict(weapon_uid=UID,wire_position=2,attachment_uid=41 if case=='badslot' else '')]
        data['equipment_owner_links.csv'][2]['owner_field_present']=0
        if case=='conflict':
            data['doll_key_values.csv'][1]['value']=72
        variant=dict(formation_position=1,slot_position=1,variant_position=1)
        data['formation_slot_skill_variants.csv']=[dict(**variant,submode_code=3,active=1,skill_count=2 if case=='badskill' else 1)]
        data['formation_slot_skills.csv']=[dict(**variant,skill_position=1,skill_id=123,parameter_code=7,reference_status='verified')]
        for i in (1,2):
            data['formation_saved_groups.csv'].append(dict(formation_position=i,slot_count=1,formation_name='PRIVATE'))
            slot=dict(formation_position=i,slot_position=1)
            data['formation_slots.csv'].append(dict(**slot,doll_id=101,weapon_uid=UID,weapon_reference_status='verified'))
            data['formation_slot_equipment_refs.csv'].append(dict(**slot,source_field=3,reference_kind='attachment',
                reference_position=1,uid=999 if case=='badref' else 41,reference_status='verified'))
            data['formation_slot_key_ids.csv'].append(dict(**slot,key_kind='fixed_key',key_position=1,
                                                         key_id=18,reference_status='verified'))
    if case=='badoption':
        data['attachment_affixes.csv'].clear()
    if case=='duplicate':
        data['dolls.csv'].append(data['dolls.csv'][0])
    if case=='broken':
        data['doll_skills.csv'][0]['doll_id']=999
    if edit:
        edit(data)
    meta=dict(schema_id='gfl2-user-csv-backup',schema_version=1,
              counts=dict(dolls=4 if case=='count' else len(data['dolls.csv']),weapons=1,
                          attachments=2,common_keys=2,items=2,remoldings=1,formations=len(data['formation_saved_groups.csv'])),
              exporter_version='1.6.2',account_data_contract=36,account_csv_schema=17,
              export_reason='login_sync' if case!='interrupted' else 'login_sync_incomplete',
              exported_at='2026-12-16T00:00:00+00:00',reference_data=dict(sha256='a'*64),
              account_packet_coverage=dict(all_13_decoded_without_error=True),
              datasets={},nickname='SECRET')
    if metadata:
        meta.update(metadata)
    files={}
    for name,rows in data.items():
        files[name]=raw_csv(name,rows)
        status='partial_decoder_observed' if name in ('dolls.csv','weapons.csv','attachments.csv','items.csv','common_keys.csv') else 'observed_projection'
        if name.startswith('formation_') or name in ('attachment_affixes.csv','additional_doll_observations.csv'):
            status='observed'
        if name=='weapon_slot_observations.csv':
            status='validated_observed_links'
        meta['datasets'][name]=dict(**digest(files[name]),rows=len(rows),columns=HEADERS[name],
                                    present=True,status=status)
    files['manifest.json']=json.dumps(meta).encode()
    binding=digest(files['manifest.json'])['sha256']
    panel=[dict(schema='gf2-panel-state-3',bundle_sha256=binding,doll_id=i,
                oath_state_candidate='positive_flag' if i==101 else 'both_absent') for i in range(101,104)]
    files['panel-state.csv']=raw_csv('panel-state.csv',panel)
    files['equipment-state.csv']=raw_csv('equipment-state.csv',[
        dict(schema='gf2-equipment-state-1',bundle_sha256='x' if case=='mixedstate' else binding,
             kind=kind,uid=uid,model_id=model,lock_candidate=lock)
        for kind,uid,model,lock in [('weapon',UID,999,''),('attachment',41,5,1),('attachment',42,5,0)]])
    state=dict(schema='gf2-embedded-state-1',base_manifest_sha256=binding if case!='mixed' else '0'*64,
               files={n:digest(files[n]) for n in ('panel-state.csv','equipment-state.csv')})
    files['state_manifest.json']=json.dumps(state).encode()
    if case=='modified':
        files['dolls.csv']=files['dolls.csv'].replace(b'60',b'55')
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        for name,blob in files.items():
            z.writestr(name,blob)


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='검증 자료 ')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/BUNDLE

    def test_rank_zero_and_absent(self):
        import gf2_bundle
        make_zip(self.path)
        meta,rows=gf2_bundle.tables(self.path)
        labels=json.loads(Path(gf2_bundle.__file__).with_name('doll_names_ko.json').read_bytes())
        meta['reference_data']['sha256']=labels['referenceSha256']
        a,b,c=rows['dolls.csv']
        a['rank_reference_status']=b['rank_reference_status']='catalog_consistent'
        c['rank_reference_status']='field_absent'
        with patch('gf2_bundle.tables',return_value=(meta,rows)), patch.object(Path,'read_bytes',return_value=json.dumps({
                'referenceSha256':labels['referenceSha256'],'names':{'103':'예시'}}).encode()):
            dolls=import_bundle(self.path,True)['dolls']
            self.assertEqual([d['dupes'] for d in dolls],[6,0,None])
            self.assertEqual([d.get('dupesCandidate') for d in dolls],[None,None,0])
            meta['reference_data']['sha256']='a'*64
            self.assertNotIn('dupesCandidate',import_bundle(self.path,True)['dolls'][2])
            meta['reference_data']['sha256']=labels['referenceSha256']
            c['rank_reference_status']='unknown'
            self.assertNotIn('dupesCandidate',import_bundle(self.path,True)['dolls'][2])

    def test_without_formations(self):
        make_zip(self.path)
        out=import_bundle(self.path,True,3)
        a,b,c=out['dolls']
        self.assertEqual((a['affinityLevel'],a['oathCandidate'],a['weaponKey']),(9,True,'w1'))
        self.assertEqual(a['skills'][0]['skillId'],'557')
        self.assertEqual(a['helix'][0]['valueRaw'],'0')
        self.assertEqual(a['keys'],[dict(position=1,kind='fixed_keys',typeId='10')])
        self.assertEqual(out['weapons'][0]['dollKey'],'d1')
        self.assertEqual((b['level'],b['rank'],c['rank']),(1,0,None))
        self.assertIsNone(c['oathCandidate'])
        self.assertEqual(out['coverage']['dolls'],'partial')
        self.assertNotIn(UID,json.dumps(out))
        self.assertNotIn('SECRET',json.dumps(out))

    def test_equipment(self):
        make_zip(self.path,'formations')
        out=import_bundle(self.path,True)
        part,other=out['attachments']
        self.assertEqual((part['weaponKey'],other['weaponState']),('w1','unequipped'))
        self.assertEqual((part['lockedCandidate'],other['lockedCandidate']),(True,False))
        self.assertEqual(part['options'][0]['calibrationUnitsCandidate'],0)
        self.assertEqual(out['growthData'][0]['options'][0]['tier'],3)
        self.assertEqual(out['dolls'][0]['growthSlots'][0]['growthKey'],'g1')
        self.assertEqual(out['dolls'][0]['keySlots'][0]['commonKey'],'k1')
        self.assertEqual(out['commonKeys'][1]['ownerState'],'unequipped')
        self.assertEqual([s['attachmentKey'] for s in out['weapons'][0]['attachmentSlots']],['a1',None])
        variant=out['formations'][0]['members'][0]['skillVariants'][0]
        self.assertTrue(variant['active'])
        self.assertEqual(variant['skills'],[dict(position=1,skillId='123',parameterCode=7)])
        self.assertEqual(out['resources']['items'][0]['count'],0)
        self.assertEqual(out['coverage']['tickets'],'unknown')
        self.assertEqual(len(out['formations']),2)
        for f in out['formations']:
            self.assertEqual(f['members'][0]['equipment'][0]['key'],'a1')
        self.assertNotIn('PRIVATE',json.dumps(out))
        self.assertNotIn(UID,json.dumps(out))
        self.assertFalse(any('duplicate' in w for w in out['warnings']))

    def test_detached_evidence(self):
        for case in ('ok','conflict'):
            make_zip(self.path,case)
            out=import_bundle(self.path,True)
            self.assertEqual(out['commonKeys'][1]['ownerState'],'unknown')
            self.assertIn('k2:checkOwner',out['warnings'])

    def test_rejected(self):
        for case in ('modified','duplicate','broken','mixed','interrupted','count','badref','badoption','mixedstate','badslot','badskill'):
            with self.subTest(case=case):
                make_zip(self.path,case)
                with self.assertRaises((ValueError,KeyError)):
                    import_bundle(self.path,True)

    def test_extra_form_is_not_another_owned_doll(self):
        fields='doll_id level rank weapon_uid weapon_reference_status promotion_base_doll_id promotion_promoted_doll_id promotion_reference_status'
        with patch.dict(HEADERS,{'additional_doll_observations.csv':fields.split()}):
            make_zip(self.path,'alternate')
        data=import_bundle(self.path,True)
        self.assertEqual(len(data['dolls']),3)
        self.assertEqual(data['additionalForms'][0]['baseDollKey'],'d1')
        self.assertEqual(data['weapons'][0]['formTypeId'],'1075')
        self.assertNotIn(UID,json.dumps(data))

    def test_wait_for_new_zip(self):
        with patch('collect.time.sleep') as sleep:
            def publish(_):
                if not self.path.exists():
                    make_zip(self.path,'formations')
            sleep.side_effect=publish
            data=wait_bundle(self.path,0,synthetic=True)
        self.assertEqual(len(data['dolls']),3)
        with patch('collect.time.sleep'),self.assertRaisesRegex(ValueError,'내부 시각'):
            import os
            os.utime(self.path,(1900000000,1900000000))
            wait_bundle(self.path,1890000000,synthetic=True)

    def test_protected_source(self):
        make_zip(self.path)
        with patch('collect.portable_bundle',return_value=self.root/'other.zip'),self.assertRaises(PermissionError):
            copy_protected_bundle(self.path)
        backup=self.root/'local.zip'
        backup.write_bytes(self.path.read_bytes())
        original=Path.open
        def open_file(path,*args,**kwargs):
            if path==self.path:
                raise PermissionError
            return original(path,*args,**kwargs)
        with (patch('collect.time.sleep'),patch('builtins.print'),
              patch.object(Path,'open',open_file),
              patch('collect.copy_protected_bundle',return_value=backup) as copier):
            out=wait_bundle(self.path,0)
        copier.assert_called_once_with(self.path)
        self.assertEqual(len(out['dolls']),3)

    def test_portable_discovery(self):
        folder=self.root/'GFL2-CHA-Optimizer/cache/GF2-csv_exporter/1.6.2/portable'
        folder.mkdir(parents=True)
        make_zip(folder/BUNDLE,'formations')
        with (patch('collect.ROOT',self.root),patch('builtins.print'),
              patch.dict('os.environ',{'LOCALAPPDATA':str(self.root)}),
              patch('sys.argv',['collect.py','bundle']),patch('sys.stderr',io.StringIO())):
            main()
            make_zip(self.path)
            with self.assertRaises(SystemExit):
                main()
        dest,=(self.root/'previews').glob('*.json')
        self.assertEqual(len(json.loads(dest.read_bytes())['formations']),2)

    def test_cli(self):
        make_zip(self.path)
        with patch('collect.ROOT',self.root),patch('builtins.print'),patch(
                'sys.argv',['collect.py','bundle','--synthetic','--total','4']):
            main()
        path,=(self.root/'synthetic').glob('*.json')
        out=json.loads(path.read_bytes())
        self.assertIn('reportedTotalMismatch',out['warnings'])
        self.assertEqual(out,import_bundle(self.path,True,4))
