import csv
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
from collect import collect, main, roster, save, snapshot, steam
from convert import COLUMNS, convert

STAMP='20261216T010203Z'
UID=90071992547409931234
PRIVATE='비공개,"닉네임"'


def fixture():
    rows = {
        'weapons':[dict(uid=UID,weapon_id=999,name=PRIVATE,level=1,rank=0),
                   dict(uid=87,weapon_id=999,level=30)],
        'attachments':[dict(uid=11,part_id=777,weaponUid=UID,isLocked=True,
                            effect='Freeze Boost',attrAttack=5,calibAttack=1.5),
                       dict(uid=12,part_id=777,weaponUid=0,isLocked=False,effect=PRIVATE)],
        'growthdata':[dict(uid=31,template_id=4,doll_id=101,attr1_id=123,attr1_tier=2)],
        'commonkeys':[dict(uid=21,key_id=98),dict(uid=22,key_id=98)],
        'itemcounts':[dict(item_id=1,count=0),dict(item_id=2),dict(item_id=3,count=5)]
    }
    files={}
    for kind, entries in rows.items():
        buf=io.StringIO(newline='')
        writer=csv.DictWriter(buf,COLUMNS[kind])
        writer.writeheader()
        writer.writerows(entries)
        files[f'gfl2logger_{kind}_{STAMP}.csv']=buf.getvalue().encode('utf-8-sig')
    member=dict(dollId=102,name=PRIVATE,weaponUid=UID,attachmentUids=[11],
                fixedKeyIds=[0,32],commonKeyUids=['21','0'],expansionKeyIds=[0])
    forms=[dict(name=PRIVATE,accountUid=UID,guild=PRIVATE,dolls=[{},member]),dict(dolls=[member])]
    files[f'gfl2logger_formations_{STAMP}.json']=json.dumps(forms).encode()
    return files


def sample(files=None):
    return convert(fixture() if files is None else files,True)


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='한글 경로 ')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_full_roundtrip(self):
        for name,data in fixture().items():
            (self.root/name).write_bytes(data)
        out=collect(self.root,False,True)
        path=save(out,self.root/'결과')
        self.assertEqual(json.loads(path.read_bytes()),sample())
        self.assertNotIn(PRIVATE,path.read_text('utf8'))
        self.assertNotIn(str(UID),path.read_text('utf8'))
        self.assertNotRegex(path.read_text('utf8').lower(),r'uid|guild|nickname|token|path')
        self.assertEqual(out['coverage']['dolls'],'partial')
        self.assertEqual(out['coverage']['progression'],'unknown')
        self.assertEqual(out['dolls'][1]['evidence'],['formationReference'])
        self.assertEqual(out['growthData'][0]['dollKey'],'d1')
        self.assertEqual(out['growthData'][0]['options'][0]['tier'],2)
        self.assertEqual(out['warnings'],['attachments:unknownEffect'])

    def test_refs(self):
        out=sample()
        self.assertEqual([w['key'] for w in out['weapons']],['w1','w2'])
        self.assertEqual([w['key'] for w in out['commonKeys']],['k1','k2'])
        self.assertEqual(out['formations'][0]['members'][0]['weaponKey'],'w1')
        self.assertEqual(out['formations'][0]['members'][0]['attachmentKeys'],['a1'])
        self.assertEqual(out['attachments'][0]['options']['Attack'],dict(base=5,calibration=1.5))
        self.assertEqual(out['attachments'][1]['weaponState'],'unequipped')
        self.assertEqual(out['weapons'][0]['rank'],0)
        self.assertIsNone(out['weapons'][1]['rank'])
        self.assertEqual([x['count'] for x in out['resources']['items']],[None,None,5])
        self.assertEqual([x['sourceZero'] for x in out['resources']['items']],[True,False,False])

    def test_conflicts(self):
        files=fixture()
        files[f'gfl2logger_formations_{STAMP}.json']=json.dumps([dict(dolls=[
            dict(dollId=1,weaponUid=87,attachmentUids=[11,999]),dict(dollId=2,weaponUid=87)])]).encode()
        out=sample(files)
        self.assertEqual(out['attachments'][0]['weaponKey'],'w1')
        for w in ('f1:duplicate:w2','f1:differentWeapon:a1','attachments:unresolved'):
            self.assertIn(w,out['warnings'])

    def test_mixed(self):
        files=fixture()
        key=next(iter(files))
        files[key.replace('010203','010204')]=files.pop(key)
        with self.assertRaises(ValueError):
            sample(files)

    def test_partial(self):
        files=fixture()
        files.pop(next(iter(files)))
        out=sample(files)
        self.assertEqual(out['coverage']['weapons'],'unknown')
        self.assertIn('weapons:unresolved',out['warnings'])

    def test_corrupt(self):
        for key in fixture():
            files=fixture()
            files[key]=files[key][:-3]
            with self.assertRaises(ValueError):
                sample(files)
        files=fixture()
        key=next(iter(files))
        files[key]=files[key].replace(b'87,999',str(UID).encode()+b',999')
        with self.assertRaises(ValueError):
            sample(files)

    def test_save_failure(self):
        old=save(sample(),self.root)
        original=old.read_bytes()
        for exc in (PermissionError,KeyboardInterrupt):
            with patch.object(Path,'rename',side_effect=exc),self.assertRaises(exc):
                save(sample(),self.root)
            self.assertEqual(list(self.root.iterdir()),[old])
            self.assertEqual(old.read_bytes(),original)
        self.assertEqual(save(sample(),self.root).read_bytes(),original)

    def test_late(self):
        (self.root/'a.jpg').touch()
        since=time.time_ns()
        time.sleep(.05)
        (self.root/'b.jpg').touch()
        self.assertEqual(list(snapshot(self.root,True,since)),[self.root/'b.jpg'])
        with patch('collect.time.sleep',side_effect=lambda _: (self.root/'c.jpg').touch()):
            with self.assertRaisesRegex(ValueError,'변경'):
                collect(self.root,True)

    def test_steam(self):
        with patch('winreg.OpenKey'), patch('winreg.QueryValueEx',return_value=(str(self.root),1)):
            for n in ('a','b'):
                folder=self.root/f'userdata/{n}/760/remote/3308670/screenshots'
                folder.mkdir(parents=True)
                (folder/'1.jpg').touch()
                if n=='a':
                    self.assertEqual(steam(0),folder)
            with self.assertRaises(ValueError):
                steam(0)

    def test_windows_ocr(self):
        subprocess.run(['powershell.exe','-NoProfile','-File',str(Path(__file__).with_name('mock.ps1')),
                        str(self.root)],check=True)
        (self.root/'2.png').write_bytes((self.root/'test.png').read_bytes())
        out=collect(self.root,True,True,2)
        self.assertEqual({d['name']:d['level'] for d in out['dolls']},{'그로자':60,'수오미':1})
        self.assertEqual(out['coverage']['dolls'],'partial')
        self.assertEqual(out['metadata']['pages'],2)
        self.assertEqual([p['added'] for p in out['screenReview']],[2,0])

    def test_steam_cli(self):
        folder=self.root/'userdata/a/760/remote/3308670/screenshots'
        folder.mkdir(parents=True)
        (folder/'old.jpg').write_bytes(b'not an image')
        real_save=save
        def take_screenshot(prompt):
            subprocess.run(['powershell.exe','-NoProfile','-File',str(Path(__file__).with_name('mock.ps1')),
                            str(folder)],check=True)
        with (patch('sys.argv',['collect.py','steam','--synthetic','--total','2']),
              patch('winreg.OpenKey'), patch('winreg.QueryValueEx',return_value=(str(self.root),1)),
              patch('builtins.input',side_effect=take_screenshot),
              patch('builtins.print'),
              patch('collect.save',side_effect=lambda out,_:real_save(out,self.root))):
            main()
        out=json.loads(next(self.root.glob('*.json')).read_bytes())
        self.assertEqual(out['metadata']['pages'],1)
        self.assertEqual(len(out['dolls']),2)

    def test_detail(self):
        page=dict(width=3264,height=1836,detailName='그 로 자',
                  ko=[dict(x=2950,y=605,text='!12345'),dict(x=2572,y=725,text='102')],
                  **{'en-US':[dict(x=2695,y=605,text='Lv.31/40'),
                              dict(x=2572,y=725,text='103')]})
        out=roster([page,page],True)
        doll,=out['dolls']
        self.assertEqual((doll['name'],doll['level'],doll['levelCap'],doll['power']),('그로자',31,40,12345))
        self.assertIsNone(doll['displayedStats'][0])
        self.assertIsNone(doll['dupes'])
        self.assertEqual(out['coverage']['dolls'],'partial')
        page['detailName']='SECRET'
        out=roster([page],True)
        self.assertEqual(out['dolls'],[])
        self.assertNotIn('SECRET',json.dumps(out))

    def test_skip_unowned_before_detail_or_list(self):
        for labels in (['미보유'], ['미','보유 인형'], ['획득','경로','로드']):
            page = dict(width=3264,height=1836,detailName='웰로드',
                        ko=[dict(text=t) for t in labels],
                        **{'en-US':[dict(x=2695,y=605,text='Lv.1/20')]})
            out=roster([page,{ 'ko':page['ko'],'en-US':[] }],True)
            self.assertEqual(out['dolls'],[])
            self.assertEqual(out['coverage']['dolls'],'unknown')
            self.assertEqual([r['kind'] for r in out['screenReview']],['unowned']*2)

    def test_grid_is_not_roster(self):
        page = dict(width=3264,height=1836,detailName='',
                    grid=[dict(x=38,y=27,text='1234'),dict(x=275,y=27,text='1234'),
                          dict(x=512,y=27,text='4567')],
                    ko=[dict(x=637,y=480,text='4568'),dict(x=163,y=1336,text='2000')],
                    **{'en-US':[]})
        out=roster([page],True)
        powers=out['screenReview'][0]['visiblePowerBySlot']
        self.assertEqual(powers,[1234,1234,None]+[None]*6+[2000,None,None])
        self.assertEqual(out['dolls'],[])
        self.assertEqual(out['coverage']['dolls'],'unknown')

    def test_ambiguous(self):
        def page(n):
            return {'ko':[dict(x=20,y=0,h=12,w=60,text='그로자')],
                    'en-US':[dict(x=20,y=20,h=12,w=25,text=f'Lv.{n}')]}
        out=roster([page(1),page(60)],True,3)
        self.assertIsNone(out['dolls'][0]['level'])
        self.assertIn('reportedTotalMismatch',out['warnings'])


if __name__=='__main__':
    unittest.main()
