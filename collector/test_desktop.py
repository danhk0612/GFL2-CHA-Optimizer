"""Tk integration checks use synthetic files and no live game, downloads or prompts."""
import json
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import catalogs
import desktop
from gf2_bundle import BUNDLE, import_bundle
from releases import Release
from test_catalogs import sample_catalog
from test_gf2_bundle import make_zip


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache=self.home/'last-account.json'
        self.enterContext(patch.multiple(desktop,HOME=self.home,CACHE=self.cache))
        self.enterContext(patch.object(catalogs,'HOME',self.home))
        self.enterContext(patch('urllib.request.urlopen',side_effect=AssertionError('network not allowed')))
        self.sync=self.enterContext(patch('catalogs.sync_latest',return_value=(None,())))
        self.release=self.enterContext(patch('desktop.check_release',return_value=(None,'')))
        self.launch=self.enterContext(patch('desktop.subprocess.Popen'))
        self.file=self.home/'sample.zip'
        make_zip(self.file,'formations',edit=lambda rows:rows['dolls.csv'][2].update(rank_reference_status='field_absent'))
        self.db=catalogs.unpack(*sample_catalog())
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f'Tk 화면을 열 수 없는 환경: {exc}')
        self.root.withdraw()
        self.addCleanup(self.close)
        self.errors=[]
        self.root.report_callback_exception=lambda *args:self.errors.append(args[1])
        self.app=desktop.App(self.root)

    def close(self):
        for timer in self.root.tk.call('after','info'):
            self.root.after_cancel(timer)
        self.root.destroy()

    def wait(self,condition=None):
        deadline=time.monotonic()+6
        while time.monotonic()<deadline:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            done=condition() if condition else not (self.app.busy or self.app.checking or self.app.lookup)
            if done:
                return
            time.sleep(.01)
        self.fail('화면 이벤트 처리 시간 초과')

    def loaded(self):
        self.app.latest=self.db
        self.app.load('file',self.file)
        self.wait()
        self.assertTrue(self.cache.is_file())
        self.assertEqual(len(self.app.tree.get_children()),3)
        self.assertIn('table.52401.2',self.app.status['text'])

    def test_startup_reads_cache_before_network_and_keeps_detail(self):
        self.cache.write_text(json.dumps(import_bundle(self.file,True)),encoding='utf8')
        original=self.cache.read_bytes()
        ready=threading.Event()
        self.addCleanup(ready.set)
        def delayed():
            ready.wait(5)
            return self.db,{'a'*64}
        self.sync.side_effect=delayed
        self.app.check_updates()
        self.app.load('cache')
        self.wait(lambda:not self.app.busy)
        self.assertTrue(self.app.checking)
        self.assertEqual(self.app.tree.item('d3','values')[0],'103')
        self.app.query.set('103')
        self.app.pick()
        self.app.choose('detail')
        ready.set()
        self.wait()
        self.assertEqual(self.app.query.get(),'103')
        self.assertEqual(self.app.tree.item('d3','values')[:3],('새 인형','2','0*'))
        self.assertEqual(self.app.selected,'d3')
        self.assertEqual(json.loads(self.app.raw)['selection']['mode'],'detail')
        self.assertEqual(self.cache.read_bytes(),original)
        self.launch.assert_not_called()

    def test_failed_update_and_bad_backup_preserve_previous(self):
        self.loaded()
        self.app.choose('party')
        original=self.cache.read_bytes()
        previous=self.app.raw
        self.sync.side_effect=TimeoutError()
        self.app.update_button.invoke()
        self.wait()
        self.assertIn('실패',self.app.update_label['text'])
        make_zip(self.file,metadata={'account_data_contract':37})
        self.app.load('file',self.file)
        self.wait()
        self.assertIn('지원하지 않는',self.app.status['text'])
        self.assertEqual(self.app.raw,previous)
        self.assertEqual(self.app.mode,'party')
        self.assertEqual(self.cache.read_bytes(),original)
        self.launch.assert_not_called()

    def test_unknown_reference_retains_good_account_until_recovered(self):
        self.loaded()
        previous=self.cache.read_bytes()
        make_zip(self.file,metadata={'reference_data':{'sha256':'b'*64}})
        self.app.load('file',self.file)
        self.wait()
        self.sync.assert_called_once()
        self.assertIn('catalogUnavailable',json.loads(self.app.raw)['warnings'])
        self.assertIn('이전 계정 캐시 유지',self.app.update_label['text'])
        self.assertEqual(self.cache.read_bytes(),previous)
        self.sync.return_value=(catalogs.unpack(*sample_catalog('b'*64,name='변경')),{'b'*64})
        self.app.check_updates()
        self.wait()
        self.assertEqual(self.app.tree.item('d3','values')[0],'변경')
        self.assertNotIn('catalogUnavailable',json.loads(self.app.raw)['warnings'])
        self.assertEqual(json.loads(self.cache.read_bytes())['metadata']['catalogVersion'],'b'*64)

    def test_mid_session_reference_change_auto_refreshes_and_exports(self):
        self.loaded()
        db=catalogs.unpack(*sample_catalog('b'*64,'table.56123.3','추가'))
        self.sync.return_value=(db,{'b'*64})
        make_zip(self.file,metadata={'reference_data':{'sha256':'b'*64},'exporter_version':'1.7.0'})
        self.app.load('file',self.file)
        self.wait()
        self.sync.assert_called_once()
        self.assertIn('새 수집기',self.app.update_label['text'])
        self.assertEqual(self.app.tree.item('d3','values')[0],'추가')
        self.app.buttons['equipment'].invoke()
        dest=self.home/'saved.json'
        with patch('desktop.filedialog.asksaveasfilename',return_value=str(dest)):
            self.app.save_button.invoke()
        out=json.loads(dest.read_bytes())
        self.assertEqual(out['selection']['mode'],'equipment')
        self.assertEqual(out['metadata']['sourceVersion'],'1.7.0')
        self.assertEqual(out['reference']['version'],'table.56123.3')

    def test_candidate_needs_user_choice_and_waits_at_selected_location(self):
        candidate=Release('1.6.3','v1.6.3','e'*64,140)
        self.app.candidate=candidate
        self.app.latest=self.db
        exe=self.home/'1.6.3'/'portable'/'mock.exe'
        with (patch('desktop.messagebox.askyesnocancel',side_effect=[None,True,False]),
              patch('desktop.prepare_tool',return_value=exe) as prepare,
              patch('desktop.wait_bundle',side_effect=lambda *a,**kw:import_bundle(self.file,True)) as wait):
            self.app.refresh()
            self.launch.assert_not_called()
            prepare.assert_not_called()
            self.app.refresh()
            self.wait()
            prepare.assert_called_once_with(candidate)
            self.assertEqual(wait.call_args.args[0],exe.parent/BUNDLE)
            with patch('desktop.filedialog.askopenfilename',return_value='') as open_file:
                self.app.open_file()
                self.assertEqual(open_file.call_args.kwargs['initialdir'],exe.parent)
            self.app.refresh()
            self.wait()
            prepare.assert_called_with(None)
            self.assertEqual(self.launch.call_count,2)

    def test_recheck_invalidates_stale_candidate(self):
        candidate=Release('1.6.3','v1.6.3','e'*64,140)
        self.app.candidate=candidate
        self.app.check_updates()
        self.assertIsNone(self.app.candidate)
        self.wait()
        self.app.candidate=candidate
        def withdraw(*args,**kwargs):
            self.app.candidate=None
            return True
        with (patch('desktop.messagebox.askyesnocancel',side_effect=withdraw),
              patch('desktop.prepare_tool') as prepare):
            self.app.refresh()
            prepare.assert_not_called()
            self.launch.assert_not_called()
        self.assertIn('배포 정보',self.app.status['text'])
