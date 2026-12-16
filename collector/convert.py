"""Offline conversion of a single, isolated export directory."""
import csv
import io
import json
import math
import re
from datetime import datetime, timezone

EFFECTS = set('Ultimate Pursuit|Double Strategy|Phase Strike|Phase Resonance|Emergency Repair|Allay Support|Physical Boost|Burn Boost|Freeze Boost|Corrosion Boost|Electric Boost|Hydro Boost|Tactical Calculus|Shielded Recovery|Close Assault|Summon Boost'.split('|'))
STATS = 'Attack Health Defense CritRate CritDMG AttackBoost HealthBoost DefenseBoost'.split()
COLUMNS = {
    'weapons': 'uid weapon_id name level rank'.split(),
    'attachments': ['uid', 'part_id', 'name', 'rarity', 'type', 'effect',
                    *(p+s for p in ('attr', 'calib') for s in STATS), 'isLocked', 'weaponUid'],
    'commonkeys': ['uid', 'key_id', 'name'],
    'growthdata': ['uid', 'template_id', 'display_name',
                   *(f'attr{i}_{k}' for i in range(1, 4) for k in ('id','name','tier')),
                   'doll_id', 'doll_name'],
    'itemcounts': ['item_id', 'name', 'count'],
}
KINDS = dict(weapons='weapons', attachments='attachments', commonkeys='commonKeys',
             growthdata='growthData', itemcounts='items', formations='formations')


def empty(source, version, synthetic, observed=None):
    coverage = dict.fromkeys(['dolls','progression',*KINDS.values(),'materials','tickets',
                              'currencies','procurementHistory'], 'unknown')
    return dict(format='gfl2-account-export', schemaVersion=1,
                metadata=dict(source=source, sourceVersion=version, synthetic=synthetic,
                              server=None, observedAt=observed, catalogVersion=None),
                selection=dict(mode='allAvailable'), coverage=coverage,
                dolls=[], weapons=[], attachments=[], commonKeys=[], growthData=[], formations=[],
                resources=dict(items=[], currencies=None, tickets=None, materials=None,
                               procurementHistory=None), reference={}, warnings=[])


def identifier(value):
    if type(value) not in (str, int) or not re.fullmatch('[0-9]+', str(value)):
        raise ValueError('숫자 ID 오류')
    return str(value)


def number(value, decimal=False):
    if value in ('', None):
        return None
    if decimal:
        n = float(value)
        if math.isfinite(n):
            return n
        raise ValueError('옵션 수치 오류')
    n = int(identifier(value))
    if n > 2**53-1:
        raise ValueError('수치 정밀도 초과')
    return n


def load_batch(files):
    if not files:
        raise ValueError('빈 실행')
    batch, stamps = {}, set()
    for name, content in files.items():
        match = re.fullmatch(r'gfl2logger_([a-z]+)_([0-9]{8}T[0-9]{6}Z)\.(csv|json)', name)
        if not match or match[1] not in KINDS:
            raise ValueError('지원하지 않는 파일이 섞여 있습니다')
        kind, stamp, ext = match.groups()
        stamps.add(stamp)
        if len(stamps) != 1 or kind in batch:
            raise ValueError('실행 시각 혼합 또는 범주 중복')
        text = content.decode('utf-8-sig')
        if kind == 'formations' and ext == 'json':
            rows = json.loads(text)
            if not isinstance(rows, list):
                raise ValueError('편성 목록 오류')
        elif kind in COLUMNS and ext == 'csv':
            if not text.endswith('\n'):
                raise ValueError('미완성 CSV')
            reader = csv.DictReader(io.StringIO(text, newline=''), strict=True)
            if reader.fieldnames != COLUMNS[kind]:
                raise ValueError('CSV 헤더 불일치')
            rows = list(reader)
            if any(None in r or None in r.values() for r in rows):
                raise ValueError('CSV 열 수 불일치')
        else:
            raise ValueError('파일 형식 오류')
        batch[kind] = rows
    observed = datetime.strptime(stamps.pop(), '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
    return batch, observed.isoformat()


def convert(files, synthetic=False):
    rows, observed = load_batch(files)
    out = empty('gfl2logger-compatible', '60a1be3' if synthetic else None, synthetic, observed)
    out['metadata']['schemaReference'] = 'Wffv9FNa/gfl2logger@60a1be3'
    warn = out['warnings'].append
    index = {'weapons': {}, 'attachments': {}, 'commonkeys': {}, 'growthdata': {}}
    for kind, field in KINDS.items():
        if kind not in rows:
            warn(field + ':missing')
        elif rows[kind]:
            out['coverage'][field] = 'partial'
        else:
            warn(field + ':empty')
    for kind, prefix in zip(index, 'wakg'):
        for r in rows.get(kind, []):
            uid = identifier(r['uid'])
            if int(uid) == 0 or uid in index[kind]:
                raise ValueError(kind + ' 개체 ID 중복 또는 0')
            index[kind][uid] = prefix + str(len(index[kind])+1)

    def ref(kind, uid):
        if uid in (None, '') or identifier(uid) == '0':
            return None
        key = index[kind].get(str(uid))
        if not key:
            warn(kind + ':unresolved')
        return key

    dolls = {}
    def doll(value, evidence):
        if value in (None, '') or identifier(value) == '0':
            return None
        code = str(value)
        if code not in dolls:
            d = dict(key=f'd{len(dolls)+1}', typeId=code, evidence=[], level=None, dupes=None)
            dolls[code] = d
            out['dolls'].append(d)
            out['coverage']['dolls'] = 'partial'
        d = dolls[code]
        if evidence not in d['evidence']:
            d['evidence'].append(evidence)
        return d['key']

    for r in rows.get('weapons', []):
        out['weapons'].append(dict(key=index['weapons'][r['uid']], typeId=identifier(r['weapon_id']),
                                   level=number(r['level']), rank=number(r['rank'])))
    for r in rows.get('commonkeys', []):
        out['commonKeys'].append(dict(key=index['commonkeys'][r['uid']], typeId=identifier(r['key_id'])))
    current = {}
    for r in rows.get('attachments', []):
        key = index['attachments'][r['uid']]
        current[key] = ref('weapons', r['weaponUid'])
        opts = {s: dict(base=number(r['attr'+s], True), calibration=number(r['calib'+s], True))
                for s in STATS if r['attr'+s] or r['calib'+s]}
        if r['effect'] and r['effect'] not in EFFECTS:
            warn('attachments:unknownEffect')
        locked = {'True': True, 'False': False, '': None}[r['isLocked']]
        out['attachments'].append(dict(key=key, typeId=identifier(r['part_id']), locked=locked,
            weaponKey=current[key], weaponState=state(r['weaponUid'], current[key]),
            effect=r['effect'] if r['effect'] in EFFECTS else None, options=opts))
    for r in rows.get('growthdata', []):
        dk = doll(r['doll_id'], 'growthReference')
        opts = [dict(typeId=identifier(r[f'attr{i}_id']) if r[f'attr{i}_id'] else None,
                     tier=number(r[f'attr{i}_tier'])) for i in range(1,4)]
        out['growthData'].append(dict(key=index['growthdata'][r['uid']],
            typeId=identifier(r['template_id']), dollKey=dk, dollState=state(r['doll_id'],dk), options=opts))
    items = set()
    for r in rows.get('itemcounts', []):
        code = identifier(r['item_id'])
        if code in items:
            raise ValueError('아이템 중복')
        items.add(code)
        count = number(r['count'])
        out['resources']['items'].append(dict(typeId=code, count=count if count else None,
                                              sourceZero=count == 0))
    for i, form in enumerate(rows.get('formations', []),1):
        members, seen = [], set()
        for slot, entry in enumerate(array(form.get('dolls', [])),1):
            if entry == {}:
                continue
            dk = doll(entry.get('dollId'), 'formationReference')
            if not dk:
                warn('formation:missingDoll')
            wk = ref('weapons', entry.get('weaponUid'))
            parts = [ref('attachments', v) for v in array(entry.get('attachmentUids', []))]
            keys = [ref('commonkeys', v) for v in array(entry.get('commonKeyUids', []))]
            for key in [dk, wk, *parts, *keys]:
                if key and key in seen:
                    warn(f'f{i}:duplicate:{key}')
                seen.add(key)
            for part in parts:
                if part and wk and current[part] and current[part] != wk:
                    warn(f'f{i}:differentWeapon:{part}')
            members.append(dict(slot=slot, dollKey=dk, weaponKey=wk, attachmentKeys=parts,
                commonKeyRefs=keys, **{k:[identifier(v) for v in array(entry.get(k, []))]
                                       for k in ('fixedKeyIds','expansionKeyIds')}))
        out['formations'].append(dict(key=f'f{i}', members=members))
    return out


def state(raw, key):
    if key:
        return 'linked'
    if raw in (None, ''):
        return 'unknown'
    return 'unequipped' if str(raw) == '0' else 'unresolved'


def array(value):
    if not isinstance(value, list):
        raise ValueError('목록 형식 오류')
    return value
