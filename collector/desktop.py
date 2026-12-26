"""Windows desktop, no account uploads or in-game input."""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import catalogs
from assets import HOME, prepare_tool
from collect import portable_bundle, wait_bundle, copy_protected_bundle, managed_bundle
from gf2_bundle import BUNDLE, VERSION as TOOL_VERSION, UnsupportedBundle, import_bundle
from releases import check_release
from report import MODES, export, write_verified

VERSION='0.2.0'
CACHE=HOME/'last-account.json'
INK='#172838'
BG='#f0f4f7'
MUTED='#516779'
ACCENT='#006955'
BRIGHT='#62ecc4'
WHITE='#ffffff'
FONT='Malgun Gothic'
MODES_HELP=[
    '보유 인형과 모든 장비, 아이템, 저장 편성을 담습니다.',
    '현재 장착 및 편성에 쓰인 장비만 포함합니다.',
    '목록에서 고른 인형과 장착 장비를 담습니다.',
    '미장착 장비와 다른 인형의 장비도 포함합니다.',
    '보유 인형과 아이템을 담습니다. 조달 기록은 미지원입니다.'
]


def label(parent,text,size=11,color=INK,bold=False,**kw):
    return tk.Label(parent,text=text,bg=parent['bg'],fg=color,font=(FONT,size,'bold' if bold else 'normal'),
                    borderwidth=0,anchor='w',**kw)


def button(parent,text,action,bg=ACCENT,fg=WHITE):
    return tk.Button(parent,text=text,command=action,relief='flat',borderwidth=0,padx=15,pady=8,
                     font=(FONT,11,'bold'),bg=bg,fg=fg,cursor='hand2',activebackground='#b2f7df',
                     activeforeground=INK,disabledforeground='#84969c')


def view_text(value):
    return '—' if value is None else str(value)


class App:
    def px(self,value):
        return round(value*self.scale)

    def __init__(self,root):
        self.root=root
        self.data=None
        self.db=None
        self.events=queue.Queue()
        self.cancel=threading.Event()
        self.busy=False
        self.checking=False
        self.catalog_ready=True
        self.checked_refs=set()
        self.latest=None
        self.archive=()
        self.candidate=None
        self.tool_folder=None
        self.catalog_status=''
        self.update_status=''
        self.tool_status=''
        self.lookup=None
        self.pending_save=False
        self.selected=None
        self.mode='all'
        self.raw=''
        root.title('GFL2-CHA-Optimizer   /   '+VERSION)
        root.configure(bg=BG)
        # Tk sizes fonts in points, but window and table dimensions in pixels.
        system_scale=round(root.winfo_fpixels('1i'))/96
        width=root.winfo_screenwidth()-round(36*system_scale)
        height=root.winfo_screenheight()-round(94*system_scale)
        self.scale=max(1,min(system_scale,width/980,height/620))
        if self.scale<system_scale:
            root.tk.call('tk','scaling',self.scale*96/72)
        w=min(self.px(1110),width)
        h=min(self.px(760),height)
        root.geometry(f'{w}x{h}+{(root.winfo_screenwidth()-w)//2}+{(height-h)//2}')
        root.minsize(min(w,self.px(980)),min(h,self.px(620)))
        root.protocol('WM_DELETE_WINDOW',self.close)
        nav=tk.Frame(root,bg=INK,padx=24,pady=15)
        nav.pack(fill='x')
        label(nav,'GFL2',18,BRIGHT,True).pack(side='left')
        label(nav,'  /  CHA Optimizer',16,WHITE,True).pack(side='left')
        label(nav,'     v'+VERSION,10,'#adc2d4').pack(side='left')
        self.refresh_button=button(nav,'계정 자료 갱신',self.refresh,BRIGHT,INK)
        self.refresh_button.pack(side='right')
        self.open_button=button(nav,'백업 ZIP 열기',self.open_file,'#32495b')
        self.open_button.pack(side='right',padx=10)
        self.update_button=button(nav,'업데이트 확인',self.check_updates,'#32495b')
        self.update_button.pack(side='right')
        self.stop=button(nav,'대기 취소',self.cancel.set,'#78452d')
        self.status=label(root,'',11,MUTED,justify='left')
        self.status.pack(fill='x',padx=26,pady=(9,2))
        self.update_label=label(root,'',10,MUTED,justify='left')
        self.update_label.pack(fill='x',padx=26,pady=(0,8))
        foot=tk.Frame(root,bg=WHITE,padx=22,pady=15)
        foot.pack(side='bottom',fill='x')
        self.save_button=button(foot,'JSON 저장',self.save)
        self.save_button.pack(side='right')
        self.preview_button=button(foot,'미리보기',self.preview,'#e3edf1',INK)
        self.preview_button.pack(side='right',padx=10)
        self.size=label(foot,'',12,INK,True)
        self.size.pack(side='left')
        if h<620:
            for b in (self.refresh_button,self.open_button,self.update_button,self.stop,self.save_button,self.preview_button):
                b.config(pady=2)
        self.main=tk.Frame(root,bg=BG)
        self.main.pack(fill='both',expand=True,padx=24,pady=(0,18))
        def fit_window(event):
            if event.widget is not root:
                return
            compact=event.height<self.px(690)
            for bar in (nav,foot):
                bar.config(pady=6 if compact else 15)
            self.main.pack_configure(pady=(0,8 if compact else 18))
            for note in (self.status,self.update_label):
                note.config(wraplength=event.width-56)
        root.bind('<Configure>',fit_window)
        self.first=tk.Frame(self.main,bg=WHITE,padx=55,pady=34)
        self.first.pack(fill='both',expand=True)
        self.first.bind('<Configure>',lambda event:self.first.config(pady=8 if event.height<self.px(500) else 34))
        label(self.first,'GET STARTED     /     WINDOWS',11,ACCENT,True).pack(anchor='w')
        label(self.first,'계정 자료를 한 파일로 정리하세요',20,INK,True).pack(anchor='w',pady=(9,24))
        for num,title,sub in [
            ('01','계정 자료 갱신','외부 수집기를 준비합니다. 이미 정상 백업이 있다면 위의 백업 ZIP 열기를 사용하세요.'),
            ('02','수집기에서 준비 완료 확인 후 게임 로그인','수집기 사용 여부와 Windows 권한 요청은 직접 확인하세요. 완료 후 게임이 종료될 수 있습니다.'),
            ('03','목적 선택 후 JSON 저장','보유 수량과 누락 항목을 확인한 뒤 파일을 저장하세요. 앱은 AI에 자료를 보내지 않습니다.')]:
            line=tk.Frame(self.first,bg='#f3f7f9',padx=19,pady=13)
            line.pack(fill='x',pady=5)
            label(line,num,15,ACCENT,True).pack(side='left',padx=(0,19))
            label(line,title,12,INK,True).pack(anchor='w')
            label(line,sub,11,MUTED).pack(anchor='w',pady=(4,0))
        label(self.first,'계정 자료는 이 PC의 Windows 사용자 폴더에 보관됩니다.',11,MUTED).pack(anchor='w',pady=15)
        self.workspace=tk.Frame(self.main,bg=BG)
        self.build_workspace()
        self.set_busy(False)
        self.status.config(text='저장된 계정 자료가 없습니다. 먼저 갱신하거나 백업을 열어 주세요.')
        self.size.config(text='내보낼 자료 대기 중')
        root.after(120,self.poll)

    def build_workspace(self):
        top=tk.Frame(self.workspace,bg=BG)
        top.pack(fill='x',pady=(0,14))
        self.metrics=[]
        for i,name in enumerate(('인형','무기','파츠','공용키','성장 데이터','아이템','편성')):
            top.columnconfigure(i,weight=1,uniform='stats')
            box=tk.Frame(top,bg=WHITE,padx=14,pady=10)
            box.grid(row=0,column=i,sticky='ew',padx=(0,7 if i<6 else 0))
            label(box,name,10,MUTED,True).pack(anchor='w')
            metric=label(box,'0',17,ACCENT if not i else INK,True)
            metric.pack(anchor='w')
            self.metrics.append(metric)
        panel_width=self.px(298)
        panel=tk.Frame(self.workspace,bg=WHITE,width=panel_width)
        panel.pack(side='right',fill='y',padx=(14,0))
        panel.pack_propagate(False)
        heading=label(panel,'내보낼 자료',14,INK,True)
        heading.pack(anchor='w',padx=18,pady=(16,10))
        self.buttons={}
        for name,mode in MODES.items():
            b=button(panel,name,lambda mode=mode:self.choose(mode),WHITE,INK)
            b.config(anchor='w',pady=6)
            b.pack(fill='x',padx=15,pady=1)
            self.buttons[mode]=b
        self.explain=label(panel,'',11,MUTED,wraplength=panel_width-42,justify='left')
        self.explain.pack(anchor='w',padx=19,pady=(10,8))
        self.missing=label(panel,'',10,'#834707',wraplength=panel_width-42,justify='left')
        self.missing.pack(anchor='w',padx=19,pady=5)
        def fit_panel(event):
            compact=event.height<self.px(410)
            heading.pack_configure(pady=(6,3) if compact else (16,10))
            for b in self.buttons.values():
                b.config(pady=2 if compact else 6)
            self.explain.pack_configure(pady=(4,2) if compact else (10,8))
            self.missing.pack_configure(pady=1 if compact else 5)
        panel.bind('<Configure>',fit_panel)
        left=tk.Frame(self.workspace,bg=WHITE,padx=16,pady=15)
        left.pack(fill='both',expand=True)
        tools=tk.Frame(left,bg=WHITE)
        tools.pack(fill='x',pady=(0,12))
        self.title=label(tools,'보유 인형',14,INK,True)
        self.title.pack(side='left')
        self.query=tk.StringVar()
        entry=tk.Entry(tools,textvariable=self.query,relief='flat',bg='#edf2f6',font=(FONT,12),width=18)
        entry.pack(side='right',ipady=5)
        label(tools,'이름 검색  ',10,MUTED).pack(side='right')
        self.query.trace_add('write',lambda *_: self.populate())
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('Treeview',rowheight=self.px(36),background=WHITE,fieldbackground=WHITE,
                        font=(FONT,11),foreground=INK,borderwidth=0)
        style.configure('Treeview.Heading',font=(FONT,10,'bold'),background='#eaf0f4',
                        foreground=MUTED,relief='flat',padding=7)
        style.map('Treeview',background=[('selected','#c9f5e9')],foreground=[('selected',ACCENT)])
        columns=('이름','레벨','돌파','결합도','코어','저장 편성')
        self.tree=ttk.Treeview(left,columns=columns,show='headings',selectmode='browse')
        for name,width in zip(columns,(135,70,64,72,68,90)):
            self.tree.heading(name,text=name)
            self.tree.column(name,width=self.px(width),anchor='center')
        self.tree.tag_configure('even',background='#f6f9fa')
        self.tree.bind('<<TreeviewSelect>>',self.pick)
        self.tree.bind('<Double-1>',lambda _:self.choose('detail'))
        scroll=ttk.Scrollbar(left,command=self.tree.yview)
        scroll.pack(side='right',fill='y')
        self.tree.config(yscrollcommand=scroll.set)
        self.tree.pack(fill='both',expand=True)

    def populate(self):
        if not self.data:
            return
        query=self.query.get().strip().lower()
        items=[x for x in self.data['dolls'] if query in x.get('name','').lower() or query in x['typeId']]
        self.tree.delete(*self.tree.get_children())
        for i,d in enumerate(items):
            rank='0*' if d['dupes'] is None and d.get('dupesCandidate')==0 else d['dupes']
            v=(d.get('name',d['typeId']),d['level'],rank,d['affinityLevel'],d['coreLevel'],
               '포함' if d['key'] in self.active else '미편성')
            self.tree.insert('','end',iid=d['key'],values=list(map(view_text,v)),tags=('even' if i%2 else 'odd',))
        self.title.config(text=f'보유 인형   {len(items)}')
        if items:
            self.tree.selection_set(self.selected if self.tree.exists(self.selected or 'missing') else items[0]['key'])
        else:
            self.selected=None
            self.choose(self.mode)

    def pick(self,event=None):
        if self.tree.selection():
            self.selected=self.tree.selection()[0]
            if self.mode=='detail':
                self.choose('detail')

    def choose(self,mode):
        self.mode=mode
        for key,b in self.buttons.items():
            b.config(bg=ACCENT if key==mode else '#f1f5f7',fg=WHITE if key==mode else INK)
        idx=list(MODES.values()).index(mode)
        self.explain.config(text=MODES_HELP[idx])
        self.raw=export(self.data,self.db,mode,self.selected) if self.selected or mode!='detail' else ''
        extra=('  ·  '+self.tree.item(self.selected,'values')[0]) if mode=='detail' and self.selected else ''
        self.size.config(text=(list(MODES)[idx]+extra+f'    /    {len(self.raw.encode())/1024:,.1f} KB') if self.raw else '인형을 선택하세요.')
        for b in (self.save_button,self.preview_button):
            b.config(state='normal' if self.raw else 'disabled')

    def display(self,data,db):
        self.data,self.db=data,db
        self.root.title(f'GFL2-CHA-Optimizer   /   {VERSION}   /   인형 {len(data["dolls"])}명')
        self.first.pack_forget()
        self.workspace.pack(fill='both',expand=True)
        self.active={m['dollKey'] for f in data['formations'] for m in f['members'] if m['dollKey']}
        for metric,field in zip(self.metrics,('dolls','weapons','attachments','commonKeys','growthData','items','formations')):
            metric.config(text=f"{len(data['resources']['items'] if field=='items' else data[field]):,}")
        self.account_status()
        self.selected=None
        self.query.set('')
        self.pick()
        self.choose('all')

    def account_status(self):
        data=self.data
        estimated=sum(x['dupes'] is None and x.get('dupesCandidate')==0 for x in data['dolls'])
        missing=sum(x['dupes'] is None for x in data['dolls'])-estimated
        self.missing.config(text=f'0* 명함 추정 {estimated}명  ·  돌파 미확인 {missing}명\n재화·티켓 총액 및 조달 기록 미확인\n게임 내 보유 총수와 대조해 주세요.')
        stamp=datetime.fromisoformat(data['metadata']['observedAt']).astimezone().strftime('%Y.%m.%d   %H:%M')
        source='가상 계정' if data['metadata']['synthetic'] else '로그인 백업'
        spec=catalogs.matched(data,self.db)
        ref='적용 도감 '+spec.version if spec else '도감 미연결 · 확인된 이름과 ID 사용'
        version=data['metadata']['sourceVersion']
        self.status.config(text=f'{source} {stamp}   /   수집기 {version}   /   {ref}   /   저장 편성 밖 {len(data["dolls"])-len(self.active)}명')
        self.show_updates()

    def preview(self):
        win=tk.Toplevel(self.root,bg=WHITE)
        win.title('JSON 미리보기')
        win.geometry(f'{self.px(850)}x{min(self.px(600),self.root.winfo_height())}')
        label(win,'JSON 미리보기   /   들여쓰기는 화면에서만 표시됩니다.',12,INK,True).pack(padx=18,pady=15,anchor='w')
        box=tk.Text(win,wrap='none',font=('Consolas',12),bg=INK,fg='#e6faf8',padx=15,pady=10)
        for axis,side in [('x','bottom'),('y','right')]:
            bar=ttk.Scrollbar(win,orient='horizontal' if axis=='x' else 'vertical',command=getattr(box,axis+'view'))
            bar.pack(side=side,fill=axis)
            box.configure(**{axis+'scrollcommand':bar.set})
        box.pack(fill='both',expand=True)
        box.insert('1.0',json.dumps(json.loads(self.raw),ensure_ascii=False,indent=2))
        box.config(state='disabled')
        win.transient(self.root)
        win.grab_set()

    def save(self):
        path=filedialog.asksaveasfilename(defaultextension='.json',initialfile=f'GFL2-{self.mode}.json',
                                          filetypes=[('JSON','*.json')])
        if path:
            try:
                write_verified(path,self.raw)
                self.status.config(text='저장 및 재검증 완료    /    '+Path(path).name)
            except OSError:
                messagebox.showerror('저장 실패','쓰기 가능한 폴더를 선택하세요.')

    def show_updates(self):
        notes=[self.update_status,self.tool_status,self.catalog_status]
        if self.data:
            warnings=self.data['warnings']
            if 'newerExporterCompatibleSchema' in warnings:
                notes.append('새 수집기 형식 검사 통과 · 게임 내 수량 확인 권장')
            if 'unsupportedEquipmentKind' in warnings:
                notes.append('알 수 없는 장비 분류 제외')
            if any(w.endswith(':unknownRankRange') for w in warnings):
                notes.append('새 돌파 범위 미확인')
            unknown=sum('name' not in d for d in self.data['dolls'])
            if unknown and self.db:
                notes.append(f'이름 미확인 {unknown}명')
            if self.pending_save and not self.db:
                notes.append('이전 계정 캐시 유지')
        text='   /   '.join(n for n in notes if n)
        warning=any(s in text for s in ('실패','미확인','제외','손상','검증 대기','유지'))
        self.update_label.config(text=text,fg='#834707' if warning else MUTED)

    def check_updates(self,catalog_only=False):
        if self.checking:
            return
        self.checking=True
        self.catalog_ready=False
        self.update_button.config(state='disabled')
        self.update_status='공개 도감 확인 중…'
        if not catalog_only:
            self.candidate=None
            self.tool_status='수집기 버전 확인 중…'
        self.show_updates()
        def worker():
            try:
                db,archive=catalogs.sync_latest()
                status=(f"공개 도감 {db['_catalog'].version} · 게임 {db['_catalog'].game}"
                        if db else '도감 갱신 실패 · 저장된 자료 사용')
            except catalogs.ERRORS:
                db,archive=None,()
                status='도감 업데이트 확인 실패 · 저장된 자료 사용'
            self.events.put(('catalog',(db,archive,status)))
            self.events.put(('release',None if catalog_only else check_release()))
        threading.Thread(target=worker,daemon=True).start()

    def match_catalog(self):
        if not self.data:
            return
        if catalogs.matched(self.data,self.latest):
            self.attach_catalog(self.latest,'')
        elif not self.db and self.lookup is not self.data:
            data,archive=self.data,self.archive
            reference=data['metadata']['catalogVersion']
            # A new reference can appear mid-session, including during collection.
            if (catalogs.is_digest(reference) and reference not in self.checked_refs
                    and reference not in archive and reference not in catalogs.PINNED
                    and reference!=catalogs.ARCHIVED_NAMES and not self.checking):
                self.checked_refs.add(reference)
                self.check_updates(catalog_only=True)
                return
            self.lookup=data
            self.catalog_status='백업과 일치하는 도감 확인 중…'
            self.show_updates()
            def worker():
                result=catalogs.resolve(reference,archive)
                self.events.put(('matched',(data,*result)))
            threading.Thread(target=worker,daemon=True).start()

    def attach_catalog(self,db,notice):
        self.catalog_status=notice
        if catalogs.matched(self.data,db):
            if catalogs.matched(self.data,self.db)!=db['_catalog']:
                catalogs.enrich(self.data,db)
                self.db=db
                self.populate()
                self.pick()
                self.choose(self.mode)
                if not self.busy:
                    self.account_status()
            self.remember()
        self.show_updates()

    def remember(self):
        if not self.pending_save or (not self.db and CACHE.is_file()):
            return
        try:
            HOME.mkdir(parents=True,exist_ok=True)
            write_verified(CACHE,json.dumps(self.data,ensure_ascii=False,allow_nan=False))
            self.pending_save=False
        except (OSError,ValueError):
            self.status.config(text='최근 계정 저장 실패 · JSON 저장으로 따로 보관하세요.')

    def set_busy(self,state):
        self.busy=state
        for b in (self.refresh_button,self.open_button):
            b.config(state='disabled' if state else 'normal')
        self.update_button.config(state='disabled' if state or self.checking else 'normal')
        if state:
            self.stop.pack(side='right',padx=4)
        else:
            self.stop.pack_forget()
        for b in (self.save_button,self.preview_button):
            b.config(state='normal' if self.raw else 'disabled')

    def load(self,kind,path=None,release=None):
        if self.busy:
            return
        self.set_busy(True)
        self.cancel.clear()
        self.status.config(text='수집기를 검증하고 있습니다…' if kind=='live' else '계정 자료와 한국어 도감을 확인하고 있습니다…')
        def worker():
            try:
                if kind=='live':
                    exe=prepare_tool(release)
                    if self.cancel.is_set():
                        raise InterruptedError
                    since=time.time()
                    subprocess.Popen([str(exe)],cwd=exe.parent,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))
                    self.events.put(('tool',exe.parent))
                    data=wait_bundle(exe.parent/BUNDLE,since,cancel=self.cancel)
                elif kind=='cache':
                    data=json.loads(CACHE.read_bytes())
                else:
                    try:
                        data=import_bundle(path)
                    except PermissionError:
                        if not managed_bundle(path):
                            raise
                        data=import_bundle(copy_protected_bundle(path))
                db,notice=catalogs.cached(data['metadata']['catalogVersion'])
                catalogs.enrich(data,db)
                # Verify the projection before replacing a previously usable account.
                export(data,db)
                self.events.put(('done',(kind,data,db,notice)))
            except UnsupportedBundle as error:
                self.events.put(('fail',str(error)))
            except InterruptedError:
                self.events.put(('fail','대기를 취소했습니다. 외부 수집기는 별도로 종료하세요.'))
            except Exception as error:
                reason='수집기 다운로드·검증 또는 백업 확인에 실패했습니다.' if kind=='live' else '백업 형식·무결성과 읽기 권한을 확인하세요.'
                self.events.put(('fail',reason+'  ('+type(error).__name__+')'))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        while not self.events.empty():
            kind,msg=self.events.get()
            if kind=='catalog':
                self.latest,self.archive,self.update_status=msg
                self.catalog_ready=True
                if self.data:
                    self.checked_refs.add(self.data['metadata']['catalogVersion'])
                self.show_updates()
                self.match_catalog()
                continue
            if kind=='release':
                if msg is not None:
                    self.candidate,notice=msg
                    self.tool_status=notice or f'수집기 {TOOL_VERSION} 최신'
                self.checking=False
                self.update_button.config(state='disabled' if self.busy else 'normal')
                self.show_updates()
                continue
            if kind=='matched':
                data,db,notice=msg
                if data is self.data and not self.db:
                    self.attach_catalog(db,notice)
                if self.lookup is data:
                    self.lookup=None
                continue
            if kind=='tool':
                self.tool_folder=msg
                self.status.config(text='외부 수집기에서 준비 완료를 확인한 뒤 게임에 로그인하세요. 새 백업을 기다리고 있습니다.')
                continue
            self.set_busy(False)
            if self.cancel.is_set():
                self.status.config(text='대기를 취소했습니다. 외부 수집기는 별도로 종료하세요.')
            elif kind=='done':
                try:
                    origin,data,db,self.catalog_status=msg
                    if catalogs.matched(data,self.latest):
                        db=self.latest
                        catalogs.enrich(data,db)
                        self.catalog_status=''
                    self.pending_save=origin!='cache'
                    self.display(data,db)
                    self.remember()
                    self.show_updates()
                    if self.catalog_ready:
                        self.match_catalog()
                except (KeyError,TypeError,ValueError,AttributeError):
                    self.status.config(text='최근 자료를 읽지 못했습니다. 정상 백업 ZIP을 다시 열어 주세요.')
            else:
                self.status.config(text=msg)
        self.root.after(120,self.poll)

    def open_file(self):
        path=filedialog.askopenfilename(filetypes=[('GF2 백업','*.zip')],initialdir=self.tool_folder or portable_bundle().parent)
        if path:
            self.load('file',Path(path))

    def refresh(self):
        release=self.candidate
        caution=('게임을 먼저 종료하세요. 비공식 도구가 WinDivert로 로그인 통신을 읽습니다. '
                 '한국 운영사의 허용 여부는 미확인입니다. 관리자 권한과 캡처 시작은 직접 결정하세요. '
                 '완료 확인 시 게임이 종료될 수 있습니다.\n\n')
        if release:
            choice=messagebox.askyesnocancel('외부 수집기 선택',caution+
                f'새 버전 {release.version}의 백업 형식 선언이 일치합니다. 실제 호환성은 백업을 열 때 확인합니다.\n\n'
                f'예  ·  {release.version} 다운로드·검증 후 실행\n아니요  ·  기본 {TOOL_VERSION} 실행\n취소  ·  실행 안 함',
                default='cancel')
            if choice and release!=self.candidate:
                self.status.config(text='수집기 배포 정보가 바뀌었습니다. 계정 자료 갱신을 다시 선택하세요.')
            elif choice is not None:
                self.load('live',release=release if choice else None)
        elif messagebox.askokcancel('외부 수집기 사용 전 확인',caution+
                f'GF2-csv_exporter {TOOL_VERSION}을 준비하고 실행하시겠습니까?',default='cancel'):
            self.load('live')

    def close(self):
        self.cancel.set()
        self.root.destroy()


def main():
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    app=App(root)
    app.check_updates()
    if len(sys.argv)==2 and Path(sys.argv[1]).suffix.lower()=='.zip':
        app.load('file',Path(sys.argv[1]))
    elif CACHE.is_file():
        app.load('cache')
    root.mainloop()


if __name__=='__main__':
    main()
