"""Verify public GF2Tools catalogs and keep exact reference matches offline."""
import gzip
import hashlib
import io
import json
import re
import tempfile
import time
import zlib
from dataclasses import asdict, dataclass
from http.client import HTTPException
from pathlib import Path

from assets import HOME, REFERENCE, DATA_VERSION, DATA_URL, DATA_SHA, fetch_bytes
from gf2_bundle import PREVIOUS_REFERENCE, ARCHIVED_NAMES, apply_names, unique

ROOT = 'https://raw.githubusercontent.com/Kimbyeoungjang/GF2Tools-api/'
API = ROOT+'main/api/v1/'
HISTORY = 'https://api.github.com/repos/Kimbyeoungjang/GF2Tools-api/commits?path=api/v1/manifest.json&per_page=12'
SECTIONS = ('dolls','weapons','common_keys','combined_keys','unique_keys','expansion_keys','account_reference')
ERRORS = (OSError,HTTPException,ValueError,KeyError,TypeError,AttributeError,EOFError,
          zlib.error,RecursionError,OverflowError)


def require(valid):
    if not valid:
        raise ValueError('도감 버전 또는 무결성 확인 실패')


def is_digest(value):
    return isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) is not None


@dataclass(frozen=True)
class Catalog:
    reference: str
    version: str
    digest: str
    size: int
    game: str

    def __post_init__(self):
        require(is_digest(self.reference) and is_digest(self.digest))
        require(re.fullmatch(r'table\.[0-9]{1,12}(?:\.[0-9]{1,8}){1,3}',self.version))
        require(type(self.size) is int and 0<self.size<=16*1024*1024)
        require(re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,10}){1,4}',self.game))

    @property
    def path(self):
        return f'bundles/core-data-{self.version}.json.gz'

    @property
    def folder(self):
        return HOME/'cache'/'catalogs'/self.reference


BASE = Catalog(REFERENCE,DATA_VERSION,DATA_SHA,1114824,'3.0.5388')
PREVIOUS = Catalog(PREVIOUS_REFERENCE,'table.1216453.12',
                   '98843963d749bdf6ded20fc367188bf2896d9af656a93eaf4c1b4c419d2d1203',
                   1111656,'3.0.5388')
PINNED = {
    REFERENCE:(BASE,DATA_URL),
    PREVIOUS_REFERENCE:(PREVIOUS,ROOT+'fecd3287d5f5b181c7424c388310dc19530bc6f9/api/v1/'+PREVIOUS.path),
}


def public_json(url,limit=32768):
    return json.loads(fetch_bytes(url,limit),object_pairs_hook=unique)


def manifest(api):
    # Only use known paths. Neither account values nor arbitrary links from
    # the manifest become network destinations.
    doc=public_json(api+'manifest.json',8*1024*1024)
    info=doc['bundles']['core_gzip']
    ref=doc['exporter_reference']
    spec=Catalog(ref['reference_sha256'],doc['data_version'],info['sha256'],info['bytes'],doc['game_version'])
    require(doc['schema_version']==2 and info['type']=='core_gzip' and info['path']==spec.path
            and ref['status']=='approved' and ref['latest']=='exporter-reference/latest.json'
            and ref['approval']=='exporter-reference/approval.json'
            and ref['source_table_version']==doc['source_table_version']==spec.version.split('.')[1])
    approval=public_json(api+'exporter-reference/approval.json')
    require(approval['schema']=='gf2-reference-approval-1' and approval['status']=='approved'
            and approval['source_table_version']==doc['source_table_version']
            and approval['reference_sha256']==spec.reference
            and approval['reference_input']==doc['reference_input']
            and is_digest(doc['reference_input']['sha256']))
    latest=public_json(api+'exporter-reference/latest.json')
    require(latest['schema']=='gf2-reference-csv-1' and latest['reference_sha256']==spec.reference)
    archived=doc.get('exporter_reference_packs',{})
    return spec,frozenset(k for k in archived if is_digest(k))


def unpack(spec,raw):
    require(len(raw)==spec.size and hashlib.sha256(raw).hexdigest()==spec.digest)
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        plain=stream.read(64*1024*1024+1)
    require(len(plain)<=64*1024*1024)
    bundle=json.loads(plain,object_pairs_hook=unique)
    require(bundle['schema_version']==2 and bundle['data_version']==spec.version)
    db=bundle['datasets']
    source=spec.version.split('.')[1]
    require(db['game_version']['game_version']==spec.game
            and db['game_version']['source_table_version']==source)
    for key in SECTIONS:
        section=db[key]
        items=section['items']
        require(section['schema_version']==1 and section['source_table_version']==source
                and isinstance(items,list) and section['count']==len(items))
        require(len({r['id'] for r in items})==len(items))
        for r in items:
            require(type(r['id']) is int and r['id']>0)
            name=r.get('name_ko')
            if key!='account_reference' or name:
                require(isinstance(name,str) and 0<len(name.strip())<=512)
    require(db['dolls']['items'] and db['weapons']['items'] and db['account_reference']['items'])
    for doll in db['dolls']['items']:
        require(isinstance(doll['duty_ko'],str) and isinstance(doll['weapon_type_ko'],str)
                and type(doll['rarity']) is int)
    ref=db['account_reference']
    for key,fields in (('doll_base_properties',('id','class_group_id')),
                       ('doll_class_stages',('class_group_id','stage','level_cap'))):
        require(isinstance(ref[key],list))
        require(all(type(row[f]) is int for row in ref[key] for f in fields))
        require(len({tuple(row[f] for f in fields[:-1]) for row in ref[key]})==len(ref[key]))
    db['_catalog']=spec
    return db


def matched(data,db):
    # Existing callers may still provide the original unannotated datasets.
    if db and data['metadata']['catalogVersion']==db.get('_catalog',BASE).reference:
        return db.get('_catalog',BASE)
    return None


def enrich(data,db):
    if matched(data,db):
        apply_names(data,{str(d['id']):d['name_ko'] for d in db['dolls']['items'] if d.get('name_ko')})


def atomic(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        part=Path(tmp)/'new'
        part.write_bytes(raw)
        require(part.read_bytes()==raw)
        part.replace(path)


def index(reference):
    require(is_digest(reference))
    file=HOME/'cache'/'catalogs'/reference/'index.json'
    entries=[]
    damaged=False
    try:
        if file.is_file():
            require(file.stat().st_size<=1024*1024)
            items=json.loads(file.read_bytes(),object_pairs_hook=unique)
            require(isinstance(items,list))
            for item in items:
                try:
                    spec=Catalog(**item)
                    require(spec.reference==reference)
                    entries.append(spec)
                except (ValueError,TypeError):
                    damaged=True
    except ERRORS:
        return entries,True
    return entries,damaged


def read(spec):
    path=spec.folder/(spec.digest+'.gz')
    if not path.is_file() and spec==BASE:
        # v0.1.2 used this cache without an index.
        path=HOME/'cache'/DATA_VERSION/'core.gz'
    require(path.stat().st_size==spec.size)
    return unpack(spec,path.read_bytes())


def cached(reference):
    if not is_digest(reference):
        return None,''
    known,damaged=index(reference)
    if reference==REFERENCE and BASE not in known and (HOME/'cache'/DATA_VERSION/'core.gz').is_file():
        known.append(BASE)
    for spec in known:
        try:
            return read(spec),'도감 손상 · 이전 검증본 사용' if damaged else ''
        except ERRORS:
            damaged=True
    return None,'저장된 도감 확인 실패' if damaged else ''


def install(spec,url):
    known,damaged=index(spec.reference)
    try:
        db=read(spec)
    except ERRORS:
        raw=fetch_bytes(url,spec.size)
        db=unpack(spec,raw)
        atomic(spec.folder/(spec.digest+'.gz'),raw)
    # Commit the selection only after the entire new catalog validates. Keep
    # previous digests, including updates with an unchanged data_version.
    if damaged or not known or spec!=known[0]:
        records=[asdict(spec)]+[asdict(item) for item in known if item!=spec]
        atomic(spec.folder/'index.json',json.dumps(records).encode())
    return db


def sync_latest():
    spec,archive=manifest(API)
    try:
        return install(spec,API+spec.path),archive
    except ERRORS:
        return None,archive


def historical(reference):
    """Look up a publicly listed, uncached reference without transmitting its ID."""
    commits=public_json(HISTORY,1024*1024)
    deadline=time.monotonic()+12
    for entry in commits[:12]:
        if time.monotonic()>deadline:
            break
        revision=entry['sha']
        require(re.fullmatch('[0-9a-f]{40}',revision))
        root=ROOT+revision+'/'
        try:
            pointer=public_json(root+'latest.json')
            if pointer['exporter_reference']['reference_sha256']!=reference:
                continue
            api=root+'api/v1/'
            spec,_=manifest(api)
            require(spec.reference==reference)
            return install(spec,api+spec.path)
        except ERRORS:
            continue
    return None


def resolve(reference,archive=()):
    """Never substitute the newest catalog for a different backup reference."""
    db,notice=cached(reference)
    if db:
        return db,notice
    try:
        if reference in PINNED:
            return install(*PINNED[reference]),''
        if reference in archive and reference!=ARCHIVED_NAMES:
            db=historical(reference)
            if db:
                return db,''
    except ERRORS:
        return None,'도감 갱신 실패 · 확인된 이름과 ID만 표시'
    return None,notice or '일치하는 도감 미확인 · 확인된 이름과 ID만 표시'
