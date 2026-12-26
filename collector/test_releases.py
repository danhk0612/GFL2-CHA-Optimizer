import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from urllib.error import HTTPError
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch

import assets
import collect
from releases import ARCHIVE, LATEST, REPO, TOOL_SHA, TOOL_SIZE, VERSION, Release, check_release


def release_info(tag='1.6.10'):
    item=dict(name=ARCHIVE,state='uploaded',digest='sha256:'+'a'*64,size=1234,
              browser_download_url=f'https://github.com/{REPO}/releases/download/{tag}/{ARCHIVE}')
    return dict(tag_name=tag,draft=False,prerelease=False,assets=[item])


class ReleaseTests(unittest.TestCase):
    def check_unavailable(self,*responses):
        with patch('releases.fetch_bytes',side_effect=responses):
            release,message=check_release()
        self.assertIsNone(release)
        self.assertIn(VERSION,message)

    def test_pinned_assets(self):
        info=release_info(VERSION)
        asset=info['assets'][0]
        asset.update(size=TOOL_SIZE,digest='sha256:'+TOOL_SHA)
        with patch('releases.fetch_bytes',return_value=json.dumps(info).encode()) as fetch:
            self.assertEqual(check_release(),(None,''))
            fetch.assert_called_once()
            self.assertEqual(fetch.call_args.args[0],LATEST)
        for change in (dict(size=TOOL_SIZE+1),dict(digest='sha256:'+'e'*64)):
            with self.subTest(change=change):
                changed=dict(info,assets=[dict(asset,**change)])
                self.check_unavailable(json.dumps(changed).encode())

    def test_api_rate_limit_never_authorizes_a_download(self):
        for end,text in (('1.6.2','공개 릴리스'),('v1.7.0','검증 대기'),('invalid','확인 실패')):
            with (patch('releases.fetch_bytes',side_effect=HTTPError(LATEST,403,'limit',{},None)),
                  patch('urllib.request.urlopen') as fetch):
                fetch.return_value.__enter__.return_value.geturl.return_value=(
                    f'https://github.com/{REPO}/releases/tag/{end}')
                candidate,notice=check_release()
            self.assertIsNone(candidate)
            self.assertIn(text,notice)
            self.assertEqual(fetch.call_args.args[0].get_method(),'HEAD')

    def test_approved_declarations(self):
        for tag in ('v1.6.10','1.6.10'):
            with self.subTest(tag=tag):
                info=release_info(tag)
                info['assets'].append(dict(name='checksums.txt'))
                responses=[json.dumps(info).encode(),b'__version__ = "1.6.10"',
                           b'CONTRACT = 36\nraise RuntimeError("do not execute")',b'CSV_SCHEMA: int = 17']
                with patch('releases.fetch_bytes',side_effect=responses) as fetch:
                    release,message=check_release()
                self.assertEqual(release,Release('1.6.10',tag,'a'*64,1234))
                self.assertIn(release.version,message)
                base=f'https://raw.githubusercontent.com/{REPO}/{tag}/src/gfl2_packet_csv'
                self.assertEqual([call.args[0] for call in fetch.call_args_list],
                                 [LATEST,f'{base}/__init__.py',f'{base}/bundle_import.py',f'{base}/account_csv.py'])

    def test_unknown_or_ambiguous_declarations(self):
        meta=json.dumps(release_info()).encode()
        version=b'__version__="1.6.10"'
        for sources in ((b'__version__="1.6.11"',),(version,b'CONTRACT=37'),
                        (version,b'CONTRACT=36',b'CSV_SCHEMA=18'),
                        (version,b'CONTRACT=36',b'CSV_SCHEMA=17.0'),
                        (version,b'CONTRACT=36\nCONTRACT=37'),(version,b'# CONTRACT=36'),
                        (version,b'CONTRACT=get_contract()'),(version,b'if True:\n    CONTRACT=36'),
                        (version,b'CONTRACT = '),(version,TimeoutError())):
            with self.subTest(sources=sources):
                self.check_unavailable(meta,*sources)

    def test_invalid_or_unavailable_release(self):
        for tag in ('1.6.1','1.7','1.6.3-rc1','v1.6.3/../other','vv1.6.3','1.6.3\n',None):
            with self.subTest(tag=tag):
                self.check_unavailable(json.dumps(release_info(tag)).encode())
        info=release_info()
        for change in (dict(draft=True),dict(prerelease=True),dict(prerelease=0),
                       dict(assets=[]),dict(assets=info['assets']*2)):
            with self.subTest(change=change):
                self.check_unavailable(json.dumps(dict(info,**change)).encode())
        for response in (b'{}',b'null',b'{"tag_name":"1.6.2","tag_name":"1.6.3"}',
                         b'not json',OSError('offline'),IncompleteRead(b'')):
            with self.subTest(response=response):
                self.check_unavailable(response)

    def test_invalid_archive(self):
        for change in (dict(name='other.zip'),dict(state='new'),dict(size=True),dict(size=0),
                       dict(size=150*1024*1024+1),dict(digest=None),dict(digest='sha256:'+'x'*64),
                       dict(digest='sha256:'+'a'*63),dict(browser_download_url='https://example.invalid/tool.zip')):
            with self.subTest(change=change):
                info=release_info()
                info['assets'][0].update(change)
                self.check_unavailable(json.dumps(info).encode())


class InstallationTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home=root/'GFL2-CHA-Optimizer'
        self.enterContext(patch.dict('os.environ',{'LOCALAPPDATA':str(root)}))
        self.enterContext(patch.object(assets,'HOME',self.home))
        self.fetch=self.enterContext(patch('urllib.request.urlopen',side_effect=AssertionError('offline')))

    def archive(self,extra='docs/test.txt'):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as archive:
            archive.writestr('GFL2-Packet-CSV-Exporter.exe',b'test fixture only')
            archive.writestr(extra,b'text')
        raw=buf.getvalue()
        if '\\' in extra:
            # The Windows ZIP writer normalizes backslashes. Preserve this
            # nonstandard separator in both member headers for the read test.
            raw=raw.replace(extra.replace('\\','/').encode(),extra.encode())
        self.fetch.side_effect=lambda *args,**kwargs:io.BytesIO(raw)
        return Release('1.7.0','v1.7.0',hashlib.sha256(raw).hexdigest(),len(raw))

    def test_install_reuse_and_self_update(self):
        release=self.archive()
        file=assets.prepare_tool(release)
        self.assertEqual(file.read_bytes(),b'test fixture only')
        self.assertEqual(file.parent.parent.name,release.version)
        self.assertIn('/download/v1.7.0/',self.fetch.call_args.args[0])
        self.assertEqual(assets.prepare_tool(release),file)
        original=file.parent/collect.BUNDLE
        original.write_bytes(b'preserve backup')
        file.write_bytes(b'different version')
        verified=assets.prepare_tool(release)
        self.assertNotEqual(verified.parent,file.parent)
        self.assertEqual(file.read_bytes(),b'different version')
        self.assertEqual(original.read_bytes(),b'preserve backup')
        self.assertEqual(verified.read_bytes(),b'test fixture only')
        self.assertEqual(assets.prepare_tool(release),verified)
        self.fetch.assert_called_once()
        self.assertEqual(set(collect.managed_backups()),{original,verified.parent/collect.BUNDLE})
        self.assertTrue(collect.managed_bundle(verified.parent/collect.BUNDLE))
        self.assertFalse(collect.managed_bundle(verified.parent/'elsewhere.zip'))
        self.assertFalse(collect.managed_bundle(self.home/'unrelated'/'1.7.0'/'portable'/collect.BUNDLE))
        verified.write_bytes(b'changed again')
        second=assets.prepare_tool(release)
        self.assertNotIn(second,(file,verified))
        self.assertEqual(second.read_bytes(),b'test fixture only')
        self.assertEqual(verified.read_bytes(),b'changed again')
        self.assertTrue(collect.managed_bundle(second.parent/collect.BUNDLE))
        self.assertEqual(assets.prepare_tool(release),second)
        self.fetch.assert_called_once()

    def test_wrong_digest_and_bad_paths_leave_no_executable(self):
        release=self.archive()
        with self.assertRaises(ValueError):
            assets.prepare_tool(Release('1.7.0','v1.7.0','0'*64,release.size))
        for path in ('../bad.txt','/absolute.txt','a\\b','C:drive','folder/../file'):
            with self.subTest(path=path),self.assertRaises(ValueError):
                assets.prepare_tool(self.archive(path))
        self.assertFalse(list(self.home.rglob('*.exe')))

    def test_pinned_install_still_works(self):
        release=self.archive()
        with patch.multiple(assets,TOOL_SHA=release.sha256,TOOL_SIZE=release.size):
            file=assets.prepare_tool()
        self.assertEqual(file.parent,collect.portable_bundle().parent)
        self.assertTrue(collect.managed_bundle(collect.portable_bundle()))
        self.assertEqual(self.fetch.call_args.args[0],assets.TOOL_URL)
