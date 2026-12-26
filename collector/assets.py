"""Public downloads only. Account bytes never enter an HTTP request."""
import hashlib
import os
import re
import shutil
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from gf2_bundle import VERSION, version_tuple

HOME = Path(os.environ.get('LOCALAPPDATA', Path.home()))/'GFL2-CHA-Optimizer'
REFERENCE = 'e13b4bb68a4a8640c2b1c01db50753a0446107601f804b95c11c261a786b0d93'
DATA_VERSION = 'table.1229131.5'
DATA_URL = ('https://raw.githubusercontent.com/Kimbyeoungjang/GF2Tools-api/'
            'c7d6ccd941c6c52b4dd6029b58e29d283c5ccd69/api/v1/bundles/core-data-table.1229131.5.json.gz')
DATA_SHA = 'adffa0e18c27da61e39eb2d0f06b9e0e5c401d4ac47490b27e85ce67747d63cb'
TOOL_URL = f'https://github.com/Kimbyeoungjang/GF2-csv_exporter/releases/download/{VERSION}/GFL2-Packet-CSV-Exporter.zip'
TOOL_SHA = '6b0190146c484abc6f3d9008150a867384c9b87a429649a4eae5da9aea2d5b54'
TOOL_SIZE = 41493123


def fetch_bytes(url,limit):
    """Only fixed public metadata origins. Never follow paths supplied by a backup."""
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc not in ('raw.githubusercontent.com','api.github.com'):
        raise ValueError('공개 데이터 주소 오류')
    request=urllib.request.Request(url,headers={'User-Agent':'GFL2-CHA-Optimizer'})
    with urllib.request.urlopen(request,timeout=8) as response:
        if response.geturl()!=url:
            raise ValueError('공개 데이터 주소 변경')
        raw=response.read(limit+1)
    if len(raw)>limit:
        raise ValueError('공개 데이터 크기 초과')
    return raw


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def download(path,url,digest,size):
    if path.is_file() and path.stat().st_size==size and sha(path)==digest:
        return path
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        part=Path(tmp)/'download'
        with urllib.request.urlopen(url,timeout=25) as response, part.open('xb') as stream:
            stream.write(response.read(size+1))
        if part.stat().st_size!=size or sha(part)!=digest:
            raise ValueError('다운로드 검증 실패')
        part.replace(path)
    return path


def catalog():
    # Preserve the original plain dataset mapping for existing callers.
    from catalogs import resolve
    db,notice=resolve(REFERENCE)
    if not db:
        raise ValueError(notice)
    return {key:value for key,value in db.items() if key!='_catalog'}


def prepare_tool(release=None):
    version,url,digest,size=VERSION,TOOL_URL,TOOL_SHA,TOOL_SIZE
    if release is not None:
        version,digest,size=release.version,release.sha256,release.size
        if (version_tuple(version)<=version_tuple(VERSION) or release.tag not in (version,'v'+version)
                or not re.fullmatch('[a-f0-9]{64}',digest)
                or type(size) is not int or not 0<size<=150*1024*1024):
            raise ValueError('수집기 배포 정보 오류')
        url=TOOL_URL.replace('/'+VERSION+'/', '/'+release.tag+'/')
    root=HOME/'cache'/'GF2-csv_exporter'/version
    archive=download(root/'GFL2-Packet-CSV-Exporter.zip',url,digest,size)
    target=root/'portable'
    with zipfile.ZipFile(archive) as bundle:
        files=[item for item in bundle.infolist() if not item.is_dir()]
        if (len(files)>16384 or sum(f.file_size for f in files)>1024**3
                or len({f.filename.casefold() for f in files})!=len(files)
                or 'GFL2-Packet-CSV-Exporter.exe' not in {f.filename for f in files}):
            raise ValueError('수집기 압축 구성 오류')
        for item in files:
            if (item.orig_filename!=item.filename or ':' in item.filename or '\\' in item.filename or
                    any(part in ('','.','..') or part.endswith((' ','.')) for part in item.filename.split('/'))):
                raise ValueError('압축 경로 오류')

        def verified(folder):
            if folder.resolve()!=folder.parent.resolve()/folder.name:
                return False
            for item in files:
                file=folder/item.filename
                if not file.is_file() or not file.resolve().is_relative_to(folder.resolve()):
                    return False
                with bundle.open(item) as source:
                    if sha(file)!=hashlib.file_digest(source,'sha256').hexdigest():
                        return False
            return True

        copy_number=0
        while target.exists() and not verified(target):
            # An upstream self-update may have replaced this installation.
            # Keep it and its backups intact, and use a separate verified copy.
            copy_number+=1
            suffix='' if copy_number==1 else f'-{copy_number}'
            target=root/('portable-'+digest[:16]+suffix)
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                folder=Path(tmp)/'portable'
                for item in files:
                    dest=folder/item.filename
                    if not dest.resolve().is_relative_to(folder.resolve()):
                        raise ValueError('압축 경로 오류')
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with bundle.open(item) as source, dest.open('xb') as out:
                        shutil.copyfileobj(source,out)
                if not verified(folder):
                    raise ValueError('수집기 파일 검증 실패')
                folder.rename(target)
    return target/'GFL2-Packet-CSV-Exporter.exe'
