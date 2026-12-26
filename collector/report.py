"""Purpose-specific JSON projections. Selection never changes reported source coverage."""
from pathlib import Path
import json
import tempfile
from catalogs import matched, enrich

MODES={'전체 계정':'all','파티 구성':'party','인형 상세':'detail','장비 비교':'equipment','조달 계획':'procurement'}
STATS={1:'공격력',2:'체력',4:'방어력',9:'치명률%',10:'치명 피해%',29:'공격력%',30:'체력%',33:'방어력%'}
NESTED={'attachments':['position','typeId','statCode','rollUnits','calibrationUnitsCandidate',
                        'baseMilliCandidate','amplifiedMilliCandidate'],
        'growthData':['position','typeId','tier','featureGroupId']}


def table(records):
    columns=list(dict.fromkeys(k for row in records for k in row))
    return dict(columns=columns,rows=[[r.get(k) for k in columns] for r in records])


def references(data,db):
    spec=matched(data,db)
    if not spec:
        return {}
    if 'additionalForms' in data:
        data['additionalForms']=[dict(form) for form in data['additionalForms']]
    enrich(data,db)
    ref=db['account_reference']
    index={str(r['id']):r for r in ref['items']}
    weapons={str(r['id']):r for r in db['weapons']['items']}
    skills={str(r['id']):r for section in ('common_keys','combined_keys','unique_keys','expansion_keys')
            for r in db[section]['items']}
    doll_info={str(r['id']):r for r in db['dolls']['items']}
    base={r['id']:r['class_group_id'] for r in ref['doll_base_properties']}
    caps={(r['class_group_id'],r['stage']):r['level_cap'] for r in ref['doll_class_stages']}
    for doll in data['dolls']:
        entry=doll_info.get(doll['typeId'])
        if entry:
            doll.update(role=entry['duty_ko'],weaponType=entry['weapon_type_ko'],rarity=entry['rarity'],
                        levelCap=caps.get((base.get(entry['id']),doll.get('classStage'))))
    result={'version':spec.version}
    key_ids={k['typeId'] for d in data['dolls'] for k in d.get('keys',[])}
    key_ids.update(k['typeId'] for f in data['formations'] for m in f['members'] for k in m['keys'])
    for group in ('weapons','attachments','commonKeys','growthData','items'):
        records=data['resources']['items'] if group=='items' else data[group]
        ids={r['typeId'] for r in records}
        if group=='commonKeys':
            ids.update(key_ids-{None,'0'})
        if not ids:
            continue
        names={}
        for code in sorted(ids):
            if group=='weapons':
                src=weapons.get(code)
            elif group=='commonKeys':
                src=skills.get(code) or index.get(code)
            else:
                src=index.get(code)
            if src and src.get('name_ko'):
                names[code]=src['name_ko']
        result[group]=names
        if len(names)<len(ids):
            data['warnings'].append(f'{group}:unknownNames:{len(ids)-len(names)}')
    if data['attachments']:
        result['statCode']=STATS
    return result


def select(source,mode,selected=None):
    if mode not in MODES.values():
        raise ValueError('내보내기 범위 오류')
    data={**source,'warnings':list(source['warnings']),'selection':{'mode':mode}}
    data['dolls']=[dict(d) for d in source['dolls']]
    if mode=='all':
        return data
    if mode!='procurement':
        data['resources']={'items':[]}
    if mode!='party':
        data['formations']=[]
        data['warnings']=[w for w in data['warnings'] if not w.startswith('f') or ':' not in w]
    if mode=='equipment':
        return data
    if mode=='procurement':
        data['dolls']=[{k:d[k] for k in ('key','typeId','name','level','rank','dupes','dupesCandidate') if k in d} for d in data['dolls']]
        data.pop('additionalForms',None)
        data.update(weapons=[],attachments=[],growthData=[],commonKeys=[])
        data['warnings']=['rosterNotVerifiedInGame','procurementHistoryUnknown','currencyAndTicketTotalsUnknown']+[
            w for w in data['warnings'] if w=='newerExporterCompatibleSchema' or
            w.endswith((':unknownName',':rankFieldAbsent',':unknownRankRange'))]
        return data
    if mode=='detail':
        data['dolls']=[r for r in data['dolls'] if r['key']==selected]
        if not data['dolls']:
            raise ValueError('인형을 선택하세요.')
        data['additionalForms']=[r for r in source.get('additionalForms',[]) if r['baseDollKey']==selected]
    dolls={d['key'] for d in data['dolls']}
    keep={d['weaponKey'] for d in data['dolls']+data.get('additionalForms',[])}
    for d in data['dolls']:
        keep.update(x['growthKey'] for x in d.get('growthSlots',[]))
        keep.update(x['commonKey'] for x in d.get('keySlots',[]))
    for f in data['formations']:
        for m in f['members']:
            keep.add(m['weaponKey'])
            keep.update(x['key'] for x in m['equipment'])
    for group in ('weapons','commonKeys','growthData'):
        data[group]=[dict(r) for r in source[group] if r['key'] in keep or r['dollKey'] in dolls]
        for r in data[group]:
            if r['dollKey'] and r['dollKey'] not in dolls:
                r.update(dollKey=None,ownerOutsideSelection=True)
    weapons={w['key'] for w in data['weapons']}
    data['attachments']=[]
    for r in source['attachments']:
        if r['weaponKey'] in weapons:
            data['attachments'].append(r)
        elif r['key'] in keep:
            data['attachments'].append(dict(r,weaponKey=None,ownerOutsideSelection=True) if r['weaponKey'] else r)
    return data


def export(source,db,mode='all',selected=None):
    data=select(source,mode,selected)
    data['reference']=references(data,db)
    if not data['reference']:
        data['warnings'].append('catalogUnavailable')
    data['format']='gfl2-ai'
    data['schemaVersion']=1
    data['guide']={
        'tables':'columns 순서로 rows를 읽는다. key는 이 파일 안에서만 유효한 개체 참조, typeId는 도감 번호다. reference의 분류별 번호로 이름을 찾는다.',
        'limits':'coverage는 수집 범위다. null은 미확인이다. 선택에서 제외된 항목과 빈 목록을 미보유로 해석하지 않는다. 미확인 재화와 티켓은 0으로 가정하지 않는다.',
        'progress':'dupes는 도감과 일치한 돌파 단계다. 게임 돌파 표시 –는 0돌(명함)이다. dupesCandidate=0은 백업 필드 생략으로 추정한 명함이다. Candidate는 추정값이다. skills는 관측한 설정으로 전체 스킬 레벨이 아니다.',
        'equipment':'저장 편성의 skillVariants와 장비는 현재 설정과 다를 수 있다. attachmentSlots는 관측한 무기 슬롯이며 attachmentKey는 파츠 참조다. additionalForms는 보유 수에 더하지 않는다. MilliCandidate는 표시 단위의 1/1000이다.'}
    for group,fields in NESTED.items():
        if data[group]:
            data[group]=[{**r,'options':[[o.get(k) for k in fields] for o in r['options']]} for r in data[group]]
    for group in ('attachments','growthData','commonKeys','weapons'):
        data[group]=table(data[group])
        if group in NESTED and data[group]['rows']:
            data[group]['optionColumns']=NESTED[group]
    data['resources']={**data['resources'],'items':table(data['resources']['items'])}
    return json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def write_verified(dest,text):
    dest=Path(dest)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        file=Path(tmp)/'account.json'
        file.write_bytes(text.encode('utf8'))
        if json.loads(file.read_bytes())!=json.loads(text):
            raise ValueError('JSON 재검증 실패')
        file.replace(dest)
