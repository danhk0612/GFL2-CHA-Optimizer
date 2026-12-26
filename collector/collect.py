import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from convert import convert, empty
from gf2_bundle import BUNDLE, VERSION, UnsupportedBundle, import_bundle, version_tuple

ROOT = Path(__file__).resolve().parent
NAMES = {s.replace(' ', ''): s for s in (ROOT/'names.txt').read_text('utf8').splitlines()}


def recognize(paths):
    result = subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-File',str(ROOT/'ocr.ps1')],
                            input=json.dumps([str(p.resolve()) for p in paths]).encode(),
                            capture_output=True, check=True)
    pages = [json.loads(line) for line in result.stdout.decode('utf-8-sig').splitlines()]
    if len(pages) != len(paths):
        raise ValueError('OCR 페이지 수 불일치')
    return pages


def phrases(words):
    # Windows may split a name or the level into adjacent words.
    for start, word in enumerate(words):
        text = word['text']
        yield word, text
        prev = word
        for other in words[start+1:start+4]:
            gap = other['x'] - prev['x'] - prev['w']
            if abs(other['y']-word['y']) > word['h']*.6 or not -5 <= gap <= word['h']:
                break
            text += other['text']
            yield word, text
            prev = other


def detail(page):
    name = NAMES.get(''.join(page['detailName'].split()))
    if not name:
        return None
    def read(lang, x, y, pattern):
        values = [m.groups() for w in page[lang]
                  if abs(w['x']/page['width']*3264-x)<45
                  and abs(w['y']/page['height']*1836-y)<30
                  and (m := re.fullmatch(pattern,w['text']))]
        return values[0] if len(values)==1 else None

    level = read('en-US',2695,605,r'Lv\.(\d{1,2})/(\d{1,2})')
    if not level or not 0 < int(level[0]) <= int(level[1]):
        return None
    power = read('ko',2948,604,r'(?:\d?[^\d]{1,2})?(\d{3,6})')
    stats = []
    for x in (2572,2686,2802,2911,3030):
        a,b = [read(lang,x,725,r'(\d{1,6}%?)') for lang in ('ko','en-US')]
        stats.append(a[0] if a and a==b else None)
    return name,int(level[0]),dict(levelCap=int(level[1]),power=int(power[0]) if power else None,
                                   displayedStats=stats)


def grid_powers(page):
    # Compare the cropped strips and the original panel, preserving empty slots.
    slots = [set() for _ in range(12)]
    for source in ('grid','ko','en-US'):
        for w in page[source]:
            if not re.fullmatch(r'[1-9][0-9]{2,5}',w['text']):
                continue
            if source=='grid':
                x,y = w['x']-38,w['y']-27
                pitch = 80
            else:
                x = w['x']*3264/page['width']-163
                y = w['y']*1836/page['height']-480
                pitch = 285.5
            col,row = round(x/237),round(y/pitch)
            if (0<=col<3 and 0<=row<4 and abs(x-col*237)<42 and abs(y-row*pitch)<14):
                slots[row*3+col].add(int(w['text']))
    return [next(iter(s)) if len(s)==1 else None for s in slots]


def roster(pages, synthetic=False, total=None, observed=None):
    out = empty('windows-ocr','4',synthetic,observed)
    out['metadata']['catalogVersion'] = 'planner-4cb9acc'
    out['metadata']['pages'] = len(pages)
    out['metadata']['reportedTotal'] = total
    out['screenReview'] = []
    out['warnings'] += ['manualReviewRequired','progression:incomplete']
    levels = {}
    details = {}
    for i, page in enumerate(pages, 1):
        labels = ''.join(''.join(w['text'].split()) for w in page['ko'])
        if '미보유' in labels or ('획득경로' in labels and '로드' in labels):
            out['screenReview'].append(dict(page=i,kind='unowned',matched=0,added=0))
            continue
        if 'detailName' in page:
            result = detail(page)
            added = 0
            if result:
                name,level,info = result
                added = int(name not in levels)
                levels.setdefault(name,set()).add(level)
                if name in details and details[name]!=info:
                    details[name] = None
                    out['warnings'].append(f'page{i}:conflictingDetail')
                else:
                    details[name] = info
            else:
                out['warnings'].append(f'page{i}:unmatchedDetail')
            review = dict(page=i,kind='detail',matched=int(bool(result)),added=added)
            if 'grid' in page:
                review['visiblePowerBySlot'] = grid_powers(page)
                out['warnings'].append(f'page{i}:gridIdentitiesUnknown')
            out['screenReview'].append(review)
            continue
        names = {}
        for w, text in phrases(page['ko']):
            name = NAMES.get(text.replace(' ',''))
            if name:
                names[w['x'],w['y']] = (name,w)
        anchors = {}
        for w, text in phrases(page['en-US']):
            m = re.fullmatch(r'Lv[.]?([0-9]{1,2}|[Il])',text.replace(' ',''),re.I)
            if m:
                anchors[w['x'],w['y']] = (w, 1 if m[1].isalpha() else int(m[1]))
        found = set()
        previous = set(levels)
        for w, level in anchors.values():
            h = w['h']
            candidates = [name for name,n in names.values()
                          if 0 < w['y']-n['y'] <= 4*h and -2*h <= n['x']-w['x'] <= 4*h]
            if len(candidates)!=1 or not level:
                out['warnings'].append(f'page{i}:unmatchedLevel')
                continue
            name = candidates[0]
            if name in found:
                out['warnings'].append(f'page{i}:duplicateName')
            if w['text'].endswith(('I','l')):
                out['warnings'].append(f'page{i}:checkLevelOne')
            found.add(name)
            levels.setdefault(name, set()).add(level)
        if not found or len(found)!=len(names) or len(found)!=len(anchors):
            out['warnings'].append(f'page{i}:checkCards')
        out['screenReview'].append(dict(page=i, levelMarkers=len(anchors),
                                        matched=len(found), added=len(found-previous)))
    for name, values in levels.items():
        key = f'd{len(out["dolls"])+1}'
        if len(values) > 1:
            out['warnings'].append(key+':conflictingLevels')
        out['dolls'].append(dict(key=key,name=name,evidence=['screenCandidate'],
                                 level=next(iter(values)) if len(values)==1 else None,dupes=None))
        if details.get(name) and len(values)==1:
            out['dolls'][-1].update(details[name])
    if levels:
        out['coverage'].update(dolls='partial',progression='partial')
    if total is not None and total!=len(levels):
        out['warnings'].append('reportedTotalMismatch')
    return out


def snapshot(folder, images, since=0):
    files = {}
    for p in sorted(folder.iterdir()):
        if not p.is_file() or (images and p.suffix.lower() not in ('.jpg','.jpeg','.png')):
            continue
        s = p.stat()
        created = getattr(s,'st_birthtime_ns',s.st_ctime_ns)
        if min(created,s.st_mtime_ns) >= since:
            files[p] = (s.st_size,s.st_mtime_ns,created)
    return files


def collect(folder, images, synthetic=False, total=None, since=0):
    def scan():
        return snapshot(folder,images,since)
    before = scan()
    if not before:
        raise ValueError('입력 파일 없음')
    time.sleep(.4)
    if before != scan():
        raise ValueError('입력 파일 변경 중')
    if images:
        stamp = datetime.fromtimestamp(max(v[1] for v in before.values())/1e9,timezone.utc).isoformat()
        out = roster(recognize(list(before)),synthetic,total,stamp)
    else:
        out = convert({p.name:p.read_bytes() for p in before},synthetic)
    if scan() != before or (since and steam(since) != folder):
        raise ValueError('변환 도중 파일 변경')
    return out


def save(out, directory):
    directory.mkdir(exist_ok=True,parents=True)
    dest = directory / ('partial-'+uuid.uuid4().hex+'.json')
    tmp = dest.with_suffix('.tmp')
    try:
        compact = out['metadata']['source']=='GF2-csv_exporter'
        tmp.write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,
                                  **({'separators':(',',':')} if compact else {'indent':2})),encoding='utf8')
        if json.loads(tmp.read_bytes()) != out:
            raise ValueError('저장 검증 실패')
        tmp.rename(dest)
        return dest
    finally:
        tmp.unlink(missing_ok=True)


def steam(since):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as key:
        base = Path(winreg.QueryValueEx(key,'SteamPath')[0])
    folders = [p for p in (base/'userdata').glob('*/760/remote/3308670/screenshots')
               if snapshot(p,True,since)]
    if len(folders)!=1:
        raise ValueError('이번 실행에 스크린샷을 저장한 Steam 계정이 하나여야 합니다')
    return folders[0]


def portable_bundle():
    return (Path(os.environ['LOCALAPPDATA'])/'GFL2-CHA-Optimizer'/'cache'/
            'GF2-csv_exporter'/VERSION/'portable'/BUNDLE)


def managed_bundle(path):
    # Only the fixed backup filename under a versioned portable installation.
    base=portable_bundle().parents[2]
    if (path.name!=BUNDLE or path.parent.parent.parent!=base or
            not re.fullmatch(r'portable(?:-[a-f0-9]{16}(?:-[1-9][0-9]*)?)?',path.parent.name)):
        return False
    try:
        return (version_tuple(path.parent.parent.name)>=version_tuple(VERSION)
                and path.resolve()==base.resolve()/path.relative_to(base))
    except (ValueError,OSError):
        return False


def managed_backups():
    base=portable_bundle().parents[2]
    return [folder/BUNDLE for folder in base.glob('*/portable*')
            if folder.is_dir() and managed_bundle(folder/BUNDLE)]


def copy_protected_bundle(path):
    if not managed_bundle(path) or path.is_symlink():
        raise PermissionError('전용 폴더의 정상 백업만 복사할 수 있습니다.')
    target = Path(os.environ['LOCALAPPDATA'])/'GFL2-CHA-Optimizer'/'imports'/uuid.uuid4().hex
    target.mkdir(parents=True,exist_ok=False)
    # Only Robocopy is elevated, after Windows consent. Do not change the original ACL.
    env = dict(os.environ, GF_SOURCE=str(path.parent), GF_DEST=str(target))
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',r"""
        $ErrorActionPreference = 'Stop'
        $acl = Get-Acl -LiteralPath $env:GF_DEST
        $acl.SetAccessRuleProtection($true,$false)
        $ids = @([Security.Principal.WindowsIdentity]::GetCurrent().User,
                 [Security.Principal.SecurityIdentifier]::new('S-1-5-18'),
                 [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544'))
        foreach ($sid in $ids) {
            $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
                $sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
        }
        Set-Acl -LiteralPath $env:GF_DEST -AclObject $acl
        $argsList = @(('"' + $env:GF_SOURCE + '"'), ('"' + $env:GF_DEST + '"'),
                      'gfl2_user_csv_bundle.zip','/COPY:DT','/R:0','/W:0','/XJ','/XC','/XN','/XO')
        $proc = Start-Process -FilePath "$env:SystemRoot\System32\robocopy.exe" -Verb RunAs -WindowStyle Hidden -ArgumentList $argsList -Wait -PassThru
        if ($proc.ExitCode -ne 1) {exit 1}
    """],env=env,check=True,capture_output=True)
    return target/BUNDLE


def wait_bundle(path, since, total=None, synthetic=False, cancel=None):
    # Exporter replaces its fixed ZIP name. A previous success must not count.
    previous = None
    while cancel is None or not cancel.is_set():
        try:
            stat = path.stat()
            current = stat.st_ino, stat.st_mtime_ns, stat.st_size
            if stat.st_mtime >= since and current == previous:
                try:
                    fp = path.open('rb')
                except PermissionError:
                    if synthetic:
                        raise
                    print('새 백업 읽기 권한이 필요합니다. Windows에서 ZIP 한 개의 복사를 확인하세요.',flush=True)
                    out = import_bundle(copy_protected_bundle(path),False,total)
                else:
                    with fp:
                        out = import_bundle(fp, synthetic, total)
                after = path.stat()
                if current == (after.st_ino, after.st_mtime_ns, after.st_size):
                    if datetime.fromisoformat(out['metadata']['observedAt']).timestamp() >= since:
                        return out
                    raise ValueError('백업 내부 시각이 이번 실행보다 이릅니다.')
            previous = current
        except FileNotFoundError:
            previous = None
        if cancel is None:
            time.sleep(1)
        else:
            cancel.wait(1)
    raise InterruptedError('대기를 취소했습니다.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode',choices=['steam','screens','logger','bundle','watch'])
    parser.add_argument('folder',nargs='?',type=Path)
    parser.add_argument('--total',type=int)
    parser.add_argument('--synthetic',action='store_true')
    args = parser.parse_args()
    if args.total is not None and (args.mode=='logger' or args.total < 0):
        parser.error('--total은 화면에서 확인한 보유 인형 수만 입력하세요')
    since = 0
    if args.mode=='watch':
        if args.synthetic and not args.folder:
            parser.error('합성 테스트용 폴더를 지정하세요.')
        choices=[args.folder/BUNDLE] if args.folder else managed_backups()
        if len(choices)>1:
            parser.error('수집기 폴더가 둘 이상입니다. 기다릴 백업 폴더를 지정하세요.')
        path=choices[0] if choices else portable_bundle()
        start = time.time()
        print('새 로그인 백업을 기다립니다. 취소는 Ctrl+C',flush=True)
        out = wait_bundle(path,start,args.total,args.synthetic)
    elif args.mode=='bundle':
        path = args.folder
        if not path:
            choices = [ROOT/BUNDLE]
            if not args.synthetic and os.getenv('LOCALAPPDATA'):
                choices.extend(managed_backups())
            available = [p for p in choices if p.is_file()]
            if not available:
                parser.error('정상 백업 ZIP을 찾지 못했습니다.')
            if len(available)>1:
                parser.error('백업이 둘 이상입니다. 가져올 ZIP 경로를 지정하세요.')
            path = available[0]
        out = import_bundle(path/BUNDLE if path.is_dir() else path, args.synthetic, args.total)
    elif args.mode=='steam':
        since = time.time_ns()
        input('같은 계정의 보유 인형 목록만 처음부터 끝까지 한 줄씩 겹치게 F12로 저장한 뒤 Enter (취소 Ctrl+C) ')
        folder = steam(since)
    else:
        if not args.folder:
            parser.error('한 계정, 한 실행의 전용 입력 폴더를 지정하세요')
        folder = args.folder
    if args.mode not in ('bundle','watch'):
        out = collect(folder,args.mode!='logger',args.synthetic,args.total,since)
    else:
        from catalogs import cached, enrich
        db,_=cached(out['metadata']['catalogVersion'])
        enrich(out,db)
    dest = save(out,ROOT/('synthetic' if args.synthetic else 'previews'))
    print('부분 결과',dest)
    print('인형 후보 또는 참조',len(out['dolls']),'경고',out['warnings'])


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('취소했습니다.')
    except UnsupportedBundle as error:
        sys.exit(str(error))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,csv.Error,subprocess.SubprocessError,zipfile.BadZipFile):
        sys.exit('수집 실패. 입력 파일 형식, 실행 시각, 접근 권한과 Windows 한·영 OCR을 확인하세요.')
