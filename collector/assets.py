"""Pinned optional downloads. Account bytes never enter an HTTP request."""
import gzip
import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from gf2_bundle import VERSION

HOME = Path(os.environ.get('LOCALAPPDATA', Path.home()))/'GFL2-CHA-Optimizer'
REFERENCE = 'e13b4bb68a4a8640c2b1c01db50753a0446107601f804b95c11c261a786b0d93'
DATA_VERSION = 'table.1229131.5'
DATA_URL = ('https://raw.githubusercontent.com/Kimbyeoungjang/GF2Tools-api/'
            'c7d6ccd941c6c52b4dd6029b58e29d283c5ccd69/api/v1/bundles/core-data-table.1229131.5.json.gz')
DATA_SHA = 'adffa0e18c27da61e39eb2d0f06b9e0e5c401d4ac47490b27e85ce67747d63cb'
TOOL_URL = f'https://github.com/Kimbyeoungjang/GF2-csv_exporter/releases/download/{VERSION}/GFL2-Packet-CSV-Exporter.zip'
TOOL_SHA = '6b0190146c484abc6f3d9008150a867384c9b87a429649a4eae5da9aea2d5b54'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def download(path,url,digest,size):
    if path.is_file() and sha(path)==digest:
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
    path=download(HOME/'cache'/DATA_VERSION/'core.gz',DATA_URL,DATA_SHA,1114824)
    with gzip.open(path) as f:
        return json.load(f)['datasets']


def prepare_tool():
    root=HOME/'cache'/'GF2-csv_exporter'/VERSION
    archive=download(root/'GFL2-Packet-CSV-Exporter.zip',TOOL_URL,TOOL_SHA,41493123)
    target=root/'portable'
    with zipfile.ZipFile(archive) as bundle:
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                folder=Path(tmp)/'portable'
                for item in bundle.infolist():
                    if item.is_dir():
                        continue
                    dest=folder/item.filename
                    if not dest.resolve().is_relative_to(folder) or ':' in item.filename:
                        raise ValueError('압축 경로 오류')
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with bundle.open(item) as source, dest.open('xb') as out:
                        shutil.copyfileobj(source,out)
                folder.rename(target)
        for item in bundle.infolist():
            if item.is_dir():
                continue
            file=target/item.filename
            if not file.resolve().is_relative_to(target.resolve()) or sha(file)!=hashlib.sha256(bundle.read(item)).hexdigest():
                raise ValueError('수집기 파일 검증 실패')
    return target/'GFL2-Packet-CSV-Exporter.exe'
