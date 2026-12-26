"""Read supported GF2-csv_exporter account ZIPs without extracting files."""
import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

from convert import empty, identifier, number

VERSION = '1.6.2'
BUNDLE = 'gfl2_user_csv_bundle.zip'
# These archived packs have the same verified Korean ID/name pairs as the
# bundled dictionary. This does not make their equipment tables interchangeable.
PREVIOUS_REFERENCE = '9ade73e743e74185d8de9fa71124e2a30235b18060c4dde0d309630d4d0aa3f2'
ARCHIVED_NAMES = '77640aa4110039ad561ee6a2cafd53ee9eb6acc1aa17bbcea8a65ad560a7f40f'
KEY_TYPES = {'fixed_keys','common_keys','expansion_keys','bond_keys'}
CORE = ('dolls.csv','weapons.csv','attachments.csv','common_keys.csv','items.csv')
OBSERVED = ('attachment_affixes.csv','formation_saved_groups.csv','formation_slots.csv',
            'formation_slot_equipment_refs.csv','formation_slot_key_ids.csv')
STATES = {'panel-state.csv':'gf2-panel-state-3','equipment-state.csv':'gf2-equipment-state-1'}
OPTIONAL = {'additional_doll_observations.csv':'observed',
            'weapon_slot_observations.csv':'validated_observed_links',
            'formation_slot_skill_variants.csv':'observed','formation_slot_skills.csv':'observed'}
TABLES = CORE + OBSERVED + tuple(STATES) + (
    'doll_progress.csv','doll_skills.csv','doll_helix.csv','doll_key_values.csv',
    'doll_core_slots.csv','remolding_details.csv','remolding_options.csv','equipment_owner_links.csv')
# Only columns actually read by this converter. Additional columns are permitted,
# but a missing column must be detected even when a table is empty.
REQUIRED = {
    'dolls.csv':'doll_id level rank class_stage weapon_uid rank_reference_status',
    'weapons.csv':'uid item_id level rank equipped_doll_id',
    'attachments.csv':'uid part_id weapon_uid upgrade_level_candidate affix_count',
    'common_keys.csv':'uid key_id key_type',
    'items.csv':'item_id quantity item_category_code',
    'attachment_affixes.csv':('uid position affix_id stat_code roll_units calibration_units_candidate '
                              'base_stat_milli_candidate amplified_stat_milli_candidate'),
    'formation_saved_groups.csv':'formation_position slot_count',
    'formation_slots.csv':('formation_position slot_position doll_id weapon_uid weapon_reference_status '
                           'core_present core_level skill_setting_present skill_mode_code skill_variant_count'),
    'formation_slot_equipment_refs.csv':('formation_position slot_position source_field reference_kind '
                                         'reference_position uid reference_status'),
    'formation_slot_key_ids.csv':'formation_position slot_position key_kind key_position key_id reference_status',
    'panel-state.csv':'schema bundle_sha256 doll_id oath_state_candidate',
    'equipment-state.csv':'schema bundle_sha256 kind uid model_id lock_candidate',
    'doll_progress.csv':'doll_id affinity_present affinity_level affinity_cumulative_xp core_present core_level',
    'doll_skills.csv':'doll_id position skill_id parameter_raw',
    'doll_helix.csv':'doll_id position value_raw mask_set_bit_count_candidate mask_pattern_status',
    'doll_key_values.csv':'doll_id position kind value',
    'doll_core_slots.csv':'doll_id slot uid',
    'remolding_details.csv':'uid model_id',
    'remolding_options.csv':'uid position option_id feature_group_id option_level',
    'equipment_owner_links.csv':'kind uid owner_doll_id reference_status owner_field_present',
    'additional_doll_observations.csv':('doll_id level rank weapon_uid weapon_reference_status '
                                        'promotion_base_doll_id promotion_promoted_doll_id promotion_reference_status'),
    'weapon_slot_observations.csv':'weapon_uid wire_position attachment_uid',
    'formation_slot_skill_variants.csv':'formation_position slot_position variant_position submode_code active skill_count',
    'formation_slot_skills.csv':('formation_position slot_position variant_position skill_position '
                                'skill_id parameter_code reference_status'),
}


class UnsupportedBundle(ValueError):
    """Compatibility messages must not include arbitrary strings from a backup."""


def version_tuple(value):
    if not isinstance(value,str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}',value):
        raise ValueError('수집기 버전 표기 오류')
    return tuple(map(int,value.split('.')))


def backup_format(meta):
    # The exporter version is provenance. The contract, schema and complete
    # coverage marker determine whether this reader understands the format.
    try:
        version=version_tuple(meta['exporter_version'])
    except (KeyError,ValueError) as exc:
        raise UnsupportedBundle('수집기 버전을 확인할 수 없습니다.') from exc
    layout=tuple(meta.get(k) for k in ('schema_version','account_data_contract','account_csv_schema'))
    formats={(1,35,17):(1,12),(1,36,17):(2,13)}
    if (meta.get('schema_id')!='gfl2-user-csv-backup' or any(type(x) is not int for x in layout)
            or layout not in formats or version<(1,6,0)
            or (version==(1,6,0))!=(layout[1]==35)):
        raise UnsupportedBundle('지원하지 않는 백업 형식입니다. 계정 계약 35·36, CSV 17을 지원합니다.')
    schema,count=formats[layout]
    coverage=meta.get('account_packet_coverage')
    if (meta.get('export_reason')!='login_sync' or not isinstance(coverage,dict)
            or type(coverage.get('schema_version',schema)) is not int
            or coverage.get('schema_version',schema)!=schema
            or coverage.get(f'all_{count}_decoded_without_error') is not True
            or meta.get('packet_export_scope',f'account_{count}_only')!=f'account_{count}_only'):
        raise UnsupportedBundle('완료가 확인되지 않은 백업입니다. 정상 백업 ZIP을 선택하세요.')
    return version


def check(condition):
    if not condition:
        raise ValueError('지원하지 않는 백업 형식 또는 손상된 데이터')


def unique(pairs):
    data = dict(pairs)
    check(len(data)==len(pairs))
    return data


def tables(path):
    # Only read named local data, never execute the exporter or unpack the ZIP.
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        check(len(names)==len(set(names)) and len(names)<=100)
        def read(name, limit=24*1024*1024):
            check(z.getinfo(name).file_size <= limit)
            return z.read(name)
        raw = read('manifest.json',4*1024*1024)
        meta = json.loads(raw,object_pairs_hook=unique)
        backup_format(meta)
        if not set(TABLES+('state_manifest.json',))<=set(names):
            raise UnsupportedBundle('필수 CSV 또는 상태 파일이 없습니다. 상태 정보가 포함된 정상 백업을 선택하세요.')
        state = json.loads(read('state_manifest.json',16384),object_pairs_hook=unique)
        binding = hashlib.sha256(raw).hexdigest()
        check(state['schema']=='gf2-embedded-state-1' and state['base_manifest_sha256']==binding)
        rows = {}
        for name in OPTIONAL:
            check((meta['datasets'].get(name,{}).get('present') is True)==(name in names))
        for name in TABLES + tuple(n for n in OPTIONAL if n in names):
            if name in STATES:
                info = state['files'][name]
            else:
                info = meta['datasets'][name]
                expected = 'partial_decoder_observed' if name in CORE else 'observed_projection'
                expected = OPTIONAL.get(name,'observed' if name in OBSERVED else expected)
                check(info['present'] is True and info['status']==expected)
            buf = read(name)
            check(info['bytes']==len(buf) and info['sha256']==hashlib.sha256(buf).hexdigest())
            reader = csv.DictReader(io.StringIO(buf.decode('utf-8-sig'),newline=''),strict=True)
            fields = reader.fieldnames
            check(fields and len(fields)==len(set(fields)))
            if not set(REQUIRED[name].split())<=set(fields):
                raise UnsupportedBundle('백업의 필수 CSV 열이 변경되었습니다. 호환성 확인이 필요합니다.')
            if name not in STATES:
                check(fields==info['columns'])
            rows[name] = []
            for r in reader:
                check(None not in r and None not in r.values() and len(rows[name])<200000)
                if name in STATES:
                    check(r['schema']==STATES[name] and r['bundle_sha256']==binding)
                rows[name].append(r)
            if name not in STATES:
                check(len(rows[name])==info['rows'])
            if name in CORE:
                check(len(rows[name])==meta['counts'][name.removesuffix('.csv')])
        check(len(rows['remolding_details.csv'])==meta['counts']['remoldings'])
        check(len(rows['formation_saved_groups.csv'])==meta['counts']['formations'])
    return meta,rows


def index(rows,field):
    result = {}
    for row in rows:
        key = identifier(row[field])
        check(key not in result and int(key)>0)
        result[key] = row
    return result


def apply_names(data,names):
    """Also rehydrate offline imports once their exact catalog becomes available."""
    resolved=set()
    warnings=set(data['warnings'])
    for doll in data['dolls']:
        name=names.get(doll['typeId'])
        if not name:
            continue
        doll['name']=name
        resolved.add(doll['key']+':unknownName')
        absent=doll['key']+':rankFieldAbsent'
        if absent in warnings and doll['rank'] is None and doll['dupes'] is None:
            doll['dupesCandidate']=0
            resolved.add(absent)
    for form in data.get('additionalForms',[]):
        if form['typeId'] in names:
            form['name']=names[form['typeId']]
    data['warnings']=[w for w in data['warnings'] if w not in resolved]


def skip_kind(data,kind):
    # Unknown extension rows cannot safely be linked. Never copy opaque IDs
    # or arbitrary labels from them into the account export.
    check(re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]{0,63}',kind))
    if 'unsupportedEquipmentKind' not in data['warnings']:
        data['warnings'].append('unsupportedEquipmentKind')


def import_bundle(path,synthetic=False,total=None):
    meta,rows = tables(path)
    stamp = datetime.fromisoformat(meta['exported_at'])
    check(stamp.tzinfo is not None)
    out = empty('GF2-csv_exporter',meta['exporter_version'],synthetic,stamp.isoformat())
    out['selection']['mode'] = 'allAvailable'
    catalog = meta['reference_data']['sha256']
    check(re.fullmatch('[a-f0-9]{64}',catalog))
    out['metadata'].update(catalogVersion=catalog,reportedTotal=total)
    out['warnings'] = ['rosterNotVerifiedInGame','rankAndOathNeedReview']
    if version_tuple(meta['exporter_version'])>version_tuple(VERSION):
        out['warnings'].append('newerExporterCompatibleSchema')
    labels = json.loads(Path(__file__).with_name('doll_names_ko.json').read_bytes())
    names = labels['names'] if catalog in (labels['referenceSha256'],PREVIOUS_REFERENCE,ARCHIVED_NAMES) else {}
    base = index(rows['dolls.csv'],'doll_id')
    progress = index(rows['doll_progress.csv'],'doll_id')
    panel = index(rows['panel-state.csv'],'doll_id')
    check(base and base.keys()==panel.keys() and progress.keys()<=base.keys())
    weapons = index(rows['weapons.csv'],'uid')
    weapon_keys = {uid:f'w{i}' for i,uid in enumerate(weapons,1)}
    dolls = {}
    for i,(code,row) in enumerate(base.items(),1):
        uid = row['weapon_uid']
        key = f'd{i}'
        weapon = weapon_keys.get(uid)
        if uid not in ('','0') and (not weapon or weapons[uid]['equipped_doll_id']!=code):
            out['warnings'].append(key+':checkWeapon')
        p = progress.get(code)
        if not p:
            out['warnings'].append(key+':missingProgress')
        def observed(flag,field):
            if not p:
                return None
            check(p[flag] in ('0','1'))
            return number(p[field]) if p[flag]=='1' else None
        d = dict(key=key,typeId=code,evidence=['loginInventory'],level=number(row['level']),
                 classStage=number(row['class_stage']),rank=number(row['rank']),dupes=None,
                 weaponKey=weapon,affinityLevel=observed('affinity_present','affinity_level'),
                 affinityXp=observed('affinity_present','affinity_cumulative_xp'),
                 coreLevel=observed('core_present','core_level'),
                 oathCandidate=True if panel[code]['oath_state_candidate']=='positive_flag' else None,
                 skills=[],helix=[],keys=[])
        if code in names:
            d['name'] = names[code]
        else:
            out['warnings'].append(key+':unknownName')
        if row['rank_reference_status']=='catalog_consistent' and d['rank'] in range(7):
            d['dupes']=d['rank']
        elif row['rank_reference_status']=='field_absent' and row['rank']=='':
            if code in names:
                d['dupesCandidate']=0
            else:
                out['warnings'].append(key+':rankFieldAbsent')
        elif d['rank'] is not None and d['rank']>6:
            out['warnings'].append(key+':unknownRankRange')
        dolls[code] = d
        out['dolls'].append(d)
    # Extra observations can describe alternate forms. They do not prove ownership.
    extra_owners = {}
    for code,r in index(rows.get('additional_doll_observations.csv',[]),'doll_id').items():
        base_id = r['promotion_base_doll_id']
        if (r['promotion_reference_status']!='catalog_pair_linked' or base_id not in dolls
                or r['promotion_promoted_doll_id']!=code or code in dolls):
            out['warnings'].append('unmatchedAdditionalObservation')
            continue
        uid = r['weapon_uid']
        wk = None
        if (r['weapon_reference_status']=='verified' and uid in weapons
                and weapons[uid]['equipped_doll_id']==code):
            wk = weapon_keys[uid]
            extra_owners[uid] = code
        out.setdefault('additionalForms',[]).append(dict(typeId=code,name=names.get(code),
            baseDollKey=dolls[base_id]['key'],level=number(r['level']),rank=number(r['rank']),
            weaponKey=wk,evidence='additionalObservation'))
    for uid,row in weapons.items():
        owner = row['equipped_doll_id']
        if uid not in extra_owners and owner not in ('','0') and (owner not in base or base[owner]['weapon_uid']!=uid):
            out['warnings'].append(weapon_keys[uid]+':checkOwner')
        out['weapons'].append(dict(key=weapon_keys[uid],typeId=identifier(row['item_id']),
                                   level=number(row['level']),rank=number(row['rank']),
                                   dollKey=dolls.get(owner,{}).get('key')))
        if uid in extra_owners:
            out['weapons'][-1]['formTypeId']=extra_owners[uid]
    for table,field in [('doll_skills.csv','skills'),('doll_helix.csv','helix'),('doll_key_values.csv','keys')]:
        seen = set()
        for r in rows[table]:
            code = identifier(r['doll_id'])
            kind = r.get('kind') if field=='keys' else None
            position = number(r['position'])
            slot = (code,kind,position)
            check(code in dolls and position and slot not in seen)
            seen.add(slot)
            entry = dict(position=position)
            if field=='keys':
                if kind in ('common_uids','bond_uids'):
                    continue
                if kind not in KEY_TYPES:
                    skip_kind(out,kind)
                    continue
                entry.update(kind=kind,typeId=identifier(r['value']) if r['value'] else None)
            elif field=='skills':
                entry['skillId'] = identifier(r['skill_id']) if r['skill_id'] else None
                entry['parameterCode'] = number(r['parameter_raw'])
            else:
                entry['valueRaw'] = identifier(r['value_raw']) if r['value_raw'] else None
                entry['nodeCountCandidate'] = (number(r['mask_set_bit_count_candidate'])
                    if r['mask_pattern_status']=='observed_contiguous_mask_candidate' else None)
            dolls[code][field].append(entry)
    out['coverage']['dolls'] = 'partial'
    if progress or any(d['level'] is not None for d in out['dolls']):
        out['coverage']['progression'] = 'partial'
    if weapons:
        out['coverage']['weapons'] = 'partial'
    inventory(rows, out, dolls, weapon_keys)
    if total is not None and total!=len(base):
        out['warnings'].append('reportedTotalMismatch')
    return out


def inventory(rows, out, dolls, weapons):
    warn = out['warnings'].append
    weapon_records = dict(zip(weapons,out['weapons']))
    parts, keys, growth = {}, {}, {}
    lookup = {'attachment':parts, 'common_key':keys, 'remolding':growth}

    def ref(table,uid):
        if uid in ('','0'):
            return None
        check(uid in table)
        return table[uid]['key']

    for uid,r in index(rows['attachments.csv'],'uid').items():
        weapon = r['weapon_uid']
        part = dict(key=f'a{len(parts)+1}',typeId=identifier(r['part_id']),
                    weaponKey=ref(weapon_records,weapon),
                    weaponState='unknown' if not weapon else 'unequipped' if weapon=='0' else 'linked',
                    upgradeCandidate=number(r['upgrade_level_candidate']),options=[])
        parts[uid]=part
        out['attachments'].append(part)
    slotted=set()
    for r in positioned(rows.get('weapon_slot_observations.csv',[]),'weapon_uid','wire_position'):
        w=weapon_records[r['weapon_uid']]
        uid=r['attachment_uid']
        key=ref(parts,uid)
        if key:
            check(key not in slotted and parts[uid]['weaponKey']==w['key'])
            slotted.add(key)
        w.setdefault('attachmentSlots',[]).append(dict(position=number(r['wire_position']),attachmentKey=key))
    for uid,r in index(rows['common_keys.csv'],'uid').items():
        key=dict(key=f'k{len(keys)+1}',typeId=identifier(r['key_id']),keyType=number(r['key_type']))
        keys[uid]=key
        out['commonKeys'].append(key)
    for uid,r in index(rows['remolding_details.csv'],'uid').items():
        core=dict(key=f'g{len(growth)+1}',typeId=identifier(r['model_id']),options=[])
        growth[uid]=core
        out['growthData'].append(core)
    for uid,r in index(rows['items.csv'],'item_id').items():
        out['resources']['items'].append(dict(typeId=uid,count=number(r['quantity']),
                                              categoryCode=number(r['item_category_code'])))
    for name,group in [('attachment_affixes.csv',parts),('remolding_options.csv',growth)]:
        for r in positioned(rows[name],'uid','position'):
            opts=group[r['uid']]['options']
            pos=number(r['position'])
            if group is parts:
                opts.append(dict(position=pos,typeId=identifier(r['affix_id']),statCode=number(r['stat_code']),
                                 rollUnits=number(r['roll_units']),calibrationUnitsCandidate=number(r['calibration_units_candidate']),
                                 baseMilliCandidate=number(r['base_stat_milli_candidate']),
                                 amplifiedMilliCandidate=number(r['amplified_stat_milli_candidate'])))
            else:
                opts.append(dict(position=pos,typeId=identifier(r['option_id']),tier=number(r['option_level']),
                                 featureGroupId=identifier(r['feature_group_id']) if r['feature_group_id'] else None))
    for r in rows['attachments.csv']:
        count=number(r['affix_count'])
        if count is None:
            warn(parts[r['uid']]['key']+':unknownAffixes')
        else:
            check(count==len(parts[r['uid']]['options']))
    for r in rows['equipment-state.csv']:
        if r['kind'] not in ('weapon','attachment'):
            skip_kind(out,r['kind'])
            continue
        item=(parts if r['kind']=='attachment' else weapon_records)[r['uid']]
        check(item['typeId']==r['model_id'] and 'lockedCandidate' not in item)
        flag=r['lock_candidate']
        check(flag in ('','1','0'))
        item['lockedCandidate']=None if flag=='' else flag=='1'
    check(all('lockedCandidate' in item for group in (parts,weapon_records) for item in group.values()))
    current={'common_key':{r['value'] for r in rows['doll_key_values.csv'] if r['kind'] in ('common_uids','bond_uids')},
             'remolding':{r['uid'] for r in rows['doll_core_slots.csv']}}
    for r in rows['equipment_owner_links.csv']:
        if r['kind'] not in ('common_key','remolding'):
            skip_kind(out,r['kind'])
            continue
        obj=lookup[r['kind']][r['uid']]
        check('dollKey' not in obj)
        status=r['reference_status']
        obj['dollKey']=None
        obj['ownerState']='unknown'
        if status=='verified':
            obj['dollKey']=dolls[r['owner_doll_id']]['key']
            obj['ownerState']='linked'
        elif (status=='detached' and r['uid'] not in current[r['kind']] and
              (r['owner_doll_id']=='0' or (not r['owner_doll_id'] and r['owner_field_present']=='0'))):
            obj['ownerState']='unequipped'
        else:
            warn(obj['key']+':checkOwner')
    check(all('dollKey' in item for group in (keys,growth) for item in group.values()))
    for r in positioned(rows['doll_core_slots.csv'],'doll_id','slot'):
        d=dolls[r['doll_id']]
        d.setdefault('growthSlots',[]).append(dict(slot=number(r['slot']),growthKey=ref(growth,r['uid'])))
    for r in rows['doll_key_values.csv']:
        if r['kind'] in ('common_uids','bond_uids'):
            d=dolls[r['doll_id']]
            d.setdefault('keySlots',[]).append(dict(position=number(r['position']),
                kind='bond' if r['kind']=='bond_uids' else 'common',commonKey=ref(keys,r['value'])))
    saved_formations(rows,out,dolls,weapon_records,lookup)
    for field in ('attachments','growthData','commonKeys','formations','items'):
        if (out['resources'] if field=='items' else out)[field]:
            out['coverage'][field]='partial'


def positioned(rows,*columns):
    seen=set()
    for row in rows:
        key=tuple(row[k] for k in columns)
        check(key not in seen and number(key[-1]))
        seen.add(key)
        yield row


def saved_formations(rows,out,dolls,weapons,lookup):
    groups=index(rows['formation_saved_groups.csv'],'formation_position')
    members={}
    seen={p:set() for p in groups}
    for pos in groups:
        out['formations'].append(dict(key='f'+pos,members=[]))
    forms=dict(zip(groups,out['formations']))

    def saved_ref(pos,table,uid,status):
        if status!='verified':
            if status not in ('empty','not_observed'):
                out['warnings'].append('f'+pos+':unresolved')
            return None
        key=table[uid]['key']
        if key in seen[pos]:
            out['warnings'].append('f'+pos+':duplicate:'+key)
        seen[pos].add(key)
        return key

    for r in positioned(rows['formation_slots.csv'],'formation_position','slot_position'):
        pos,slot=r['formation_position'],r['slot_position']
        check(number(slot)<=number(groups[pos]['slot_count']))
        code=r['doll_id']
        dk=saved_ref(pos,dolls,code,'verified' if code in dolls else 'unmatched' if code else 'empty')
        wk=saved_ref(pos,weapons,r['weapon_uid'],r['weapon_reference_status'])
        m=dict(slot=number(slot),dollKey=dk,weaponKey=wk,equipment=[],keys=[])
        if r['core_present']=='1':
            m['coreLevel']=number(r['core_level'])
        if r['skill_setting_present']=='1':
            m['skillModeCode']=number(r['skill_mode_code'])
        if dk and wk and dolls[code]['weaponKey'] and dolls[code]['weaponKey']!=wk:
            out['warnings'].append('f'+pos+':differentWeapon:'+dk)
        members[pos,slot]=m
        forms[pos]['members'].append(m)
    for pos,r in groups.items():
        check(len(forms[pos]['members'])==number(r['slot_count']))
    variants={}
    for r in positioned(rows.get('formation_slot_skill_variants.csv',[]),'formation_position','slot_position','variant_position'):
        slot=(r['formation_position'],r['slot_position'])
        check(r['active'] in ('0','1',''))
        variant=dict(position=number(r['variant_position']),submodeCode=number(r['submode_code']),
                     active=None if not r['active'] else r['active']=='1',skills=[])
        members[slot].setdefault('skillVariants',[]).append(variant)
        variants[slot+(r['variant_position'],)]=(variant,number(r['skill_count']))
    for r in positioned(rows.get('formation_slot_skills.csv',[]),'formation_position','slot_position','variant_position','skill_position'):
        variant,_=variants[r['formation_position'],r['slot_position'],r['variant_position']]
        verified=r['reference_status']=='verified'
        if not verified:
            out['warnings'].append('f'+r['formation_position']+':unresolvedSkill')
        variant['skills'].append(dict(position=number(r['skill_position']),
            skillId=identifier(r['skill_id']) if verified else None,parameterCode=number(r['parameter_code'])))
    for variant,count in variants.values():
        check(len(variant['skills'])==count)
    for r in rows['formation_slots.csv']:
        m=members[r['formation_position'],r['slot_position']]
        if r['skill_variant_count'] and len(m.get('skillVariants',[]))!=number(r['skill_variant_count']):
            out['warnings'].append('f'+r['formation_position']+':incompleteSkillVariants')
    for r in positioned(rows['formation_slot_equipment_refs.csv'],'formation_position',
                        'slot_position','source_field','reference_position'):
        pos=r['formation_position']
        m=members[pos,r['slot_position']]
        kind=r['reference_kind']
        tag={'3':'attachment','6':'common_key','9':'bond_key','7.2':'remolding'}.get(r['source_field'])
        if tag is None:
            check(re.fullmatch(r'[0-9]+(?:\.[0-9]+)*',r['source_field']))
            skip_kind(out,kind)
            continue
        check(kind==('common_key' if tag=='bond_key' else tag))
        key=saved_ref(pos,lookup[kind],r['uid'],r['reference_status'])
        m['equipment'].append(dict(position=number(r['reference_position']),kind=tag,key=key))
        if key and kind=='attachment':
            weapon=lookup[kind][r['uid']]['weaponKey']
            if weapon and m['weaponKey'] and weapon!=m['weaponKey']:
                out['warnings'].append('f'+pos+':differentWeapon:'+key)
    for r in positioned(rows['formation_slot_key_ids.csv'],'formation_position',
                        'slot_position','key_kind','key_position'):
        pos=r['formation_position']
        m=members[pos,r['slot_position']]
        if r['key_kind'] not in ('fixed_key','expansion_key'):
            skip_kind(out,r['key_kind'])
            continue
        code=identifier(r['key_id']) if r['reference_status']=='verified' else None
        if r['reference_status'] not in ('verified','empty'):
            out['warnings'].append('f'+pos+':unresolvedKey')
        m['keys'].append(dict(position=number(r['key_position']),kind=r['key_kind'],typeId=code))
