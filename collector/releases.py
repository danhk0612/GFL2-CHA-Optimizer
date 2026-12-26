"""Check public release metadata. Downloading a program requires a separate user action."""
import ast
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException

from assets import TOOL_SHA, TOOL_SIZE, fetch_bytes
from gf2_bundle import VERSION, unique, version_tuple

REPO = 'Kimbyeoungjang/GF2-csv_exporter'
LATEST = f'https://api.github.com/repos/{REPO}/releases/latest'
ARCHIVE = 'GFL2-Packet-CSV-Exporter.zip'


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    sha256: str
    size: int


def _asset(info,tag,version):
    assets=info['assets']
    if not isinstance(assets,list):
        raise ValueError
    item,=(a for a in assets if a['name']==ARCHIVE)
    url=f'https://github.com/{REPO}/releases/download/{tag}/{ARCHIVE}'
    size=item['size']
    if (item['state']!='uploaded' or item['browser_download_url']!=url
            or type(size) is not int or not 0<size<=150*1024*1024
            or not re.fullmatch('sha256:[0-9a-f]{64}',item['digest'])):
        raise ValueError
    return Release(version,tag,item['digest'][7:],size)


def _declares(tag,module,name,expected):
    # Read only a single top-level literal. Never import or evaluate remote code.
    url=f'https://raw.githubusercontent.com/{REPO}/{tag}/src/gfl2_packet_csv/{module}.py'
    tree=ast.parse(fetch_bytes(url,256*1024).decode('utf-8-sig'))
    writes=[n for n in ast.walk(tree) if isinstance(n,ast.Name) and n.id==name
            and isinstance(n.ctx,ast.Store)]
    if len(writes)!=1:
        return False
    for node in tree.body:
        if ((isinstance(node,ast.Assign) and node.targets==writes) or
                (isinstance(node,ast.AnnAssign) and node.target is writes[0])):
            return (isinstance(node.value,ast.Constant) and type(node.value.value) is type(expected)
                    and node.value.value==expected)
    return False


def check_release():
    """Return a candidate and a short notice. A ZIP still needs its own schema checks."""
    issue='수집기 업데이트 확인 실패'
    try:
        try:
            raw=fetch_bytes(LATEST,1024*1024)
        except urllib.error.HTTPError as error:
            error.close()
            if error.code not in (403,429):
                raise
            # The public release link can confirm a tag but cannot authorize
            # a new executable without the release asset's size and digest.
            base=f'https://github.com/{REPO}/releases/'
            with urllib.request.urlopen(urllib.request.Request(base+'latest',method='HEAD'),timeout=8) as res:
                url=res.geturl()
            if not url.startswith(base+'tag/'):
                raise ValueError
            tag=url[len(base+'tag/'):].removeprefix('v')
            if version_tuple(tag)>version_tuple(VERSION):
                return None,f'수집기 {tag} 발견 · 배포 검증 대기 · {VERSION} 유지'
            if tag==VERSION:
                return None,f'수집기 {VERSION} · 공개 릴리스 기준'
            raise ValueError
        info=json.loads(raw,object_pairs_hook=unique)
        tag=info['tag_name']
        if not isinstance(tag,str) or info['draft'] is not False or info['prerelease'] is not False:
            raise ValueError
        version=tag.removeprefix('v')
        if version_tuple(version)<version_tuple(VERSION):
            raise ValueError
        issue=f'수집기 {version} 배포 파일 확인 실패'
        candidate=_asset(info,tag,version)
        if version==VERSION:
            if (candidate.sha256,candidate.size)!=(TOOL_SHA,TOOL_SIZE):
                raise ValueError
            return None,''
        issue=f'수집기 {version} 백업 형식 미확인'
        if not (_declares(tag,'__init__','__version__',version)
                and _declares(tag,'bundle_import','CONTRACT',36)
                and _declares(tag,'account_csv','CSV_SCHEMA',17)):
            raise ValueError
        return candidate,f'새 수집기 {version} · 백업 형식 선언 일치'
    except (OSError,HTTPException,ValueError,KeyError,TypeError,SyntaxError,RecursionError,OverflowError):
        return None,f'{issue} · {VERSION} 유지'
