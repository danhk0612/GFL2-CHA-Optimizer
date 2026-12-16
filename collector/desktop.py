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

from assets import HOME, REFERENCE, catalog, prepare_tool
from collect import portable_bundle, wait_bundle, copy_protected_bundle
from gf2_bundle import import_bundle
from report import MODES, export, write_verified

VERSION='0.1.2'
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


def label(parent,text,size=10,color=INK,bold=False,**kw):
    return tk.Label(parent,text=text,bg=parent['bg'],fg=color,font=(FONT,size,'bold' if bold else 'normal'),
                    borderwidth=0,anchor='w',**kw)


def button(parent,text,action,bg=ACCENT,fg=WHITE):
    return tk.Button(parent,text=text,command=action,relief='flat',borderwidth=0,padx=15,pady=8,
                     font=(FONT,10,'bold'),bg=bg,fg=fg,cursor='hand2',activebackground='#b2f7df',
                     activeforeground=INK,disabledforeground='#84969c')


def view_text(value):
    return '—' if value is None else str(value)


class App:
    def __init__(self,root):
        self.root=root
        self.data=None
        self.db=None
        self.events=queue.Queue()
        self.cancel=threading.Event()
        self.busy=False
        self.selected=None
        self.mode='all'
        self.raw=''
        root.title('GFL2-CHA-Optimizer   /   '+VERSION)
        root.configure(bg=BG)
        w=min(1110,root.winfo_screenwidth()-36)
        h=min(760,root.winfo_screenheight()-78)
        root.geometry(f'{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2-15)}')
        root.minsize(980,620)
        root.tk.call('tk','scaling',4/3)
        root.protocol('WM_DELETE_WINDOW',self.close)
        nav=tk.Frame(root,bg=INK,padx=24,pady=15)
        nav.pack(fill='x')
        label(nav,'GFL2',17,BRIGHT,True).pack(side='left')
        label(nav,'  /  CHA Optimizer',15,WHITE,True).pack(side='left')
        label(nav,'     v'+VERSION,9,'#adc2d4').pack(side='left')
        self.refresh_button=button(nav,'계정 자료 갱신',self.refresh,BRIGHT,INK)
        self.refresh_button.pack(side='right')
        self.open_button=button(nav,'백업 ZIP 열기',self.open_file,'#32495b')
        self.open_button.pack(side='right',padx=10)
        self.stop=button(nav,'대기 취소',self.cancel.set,'#78452d')
        self.status=label(root,'',10,MUTED)
        self.status.pack(fill='x',padx=26,pady=(13,11))
        foot=tk.Frame(root,bg=WHITE,padx=22,pady=15)
        foot.pack(side='bottom',fill='x')
        self.save_button=button(foot,'JSON 저장',self.save)
        self.save_button.pack(side='right')
        self.preview_button=button(foot,'미리보기',self.preview,'#e3edf1',INK)
        self.preview_button.pack(side='right',padx=10)
        self.size=label(foot,'',11,INK,True)
        self.size.pack(side='left')
        self.main=tk.Frame(root,bg=BG)
        self.main.pack(fill='both',expand=True,padx=24,pady=(0,18))
        self.first=tk.Frame(self.main,bg=WHITE,padx=55,pady=34)
        self.first.pack(fill='both',expand=True)
        label(self.first,'GET STARTED     /     WINDOWS',10,ACCENT,True).pack(anchor='w')
        label(self.first,'계정 자료를 한 파일로 정리하세요',19,INK,True).pack(anchor='w',pady=(9,24))
        for num,title,sub in [
            ('01','계정 자료 갱신','외부 수집기를 준비합니다. 이미 정상 백업이 있다면 위의 백업 ZIP 열기를 사용하세요.'),
            ('02','수집기에서 준비 완료 확인 후 게임 로그인','수집기 사용 여부와 Windows 권한 요청은 직접 확인하세요. 완료 후 게임이 종료될 수 있습니다.'),
            ('03','목적 선택 후 JSON 저장','보유 수량과 누락 항목을 확인한 뒤 파일을 저장하세요. 앱은 AI에 자료를 보내지 않습니다.')]:
            line=tk.Frame(self.first,bg='#f3f7f9',padx=19,pady=13)
            line.pack(fill='x',pady=5)
            label(line,num,14,ACCENT,True).pack(side='left',padx=(0,19))
            label(line,title,11,INK,True).pack(anchor='w')
            label(line,sub,10,MUTED).pack(anchor='w',pady=(4,0))
        label(self.first,'계정 자료는 이 PC의 Windows 사용자 폴더에 보관됩니다.',10,MUTED).pack(anchor='w',pady=15)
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
            label(box,name,9,MUTED,True).pack(anchor='w')
            metric=label(box,'0',16,ACCENT if not i else INK,True)
            metric.pack(anchor='w')
            self.metrics.append(metric)
        panel=tk.Frame(self.workspace,bg=WHITE,width=298)
        panel.pack(side='right',fill='y',padx=(14,0))
        panel.pack_propagate(False)
        label(panel,'내보낼 자료',13,INK,True).pack(anchor='w',padx=18,pady=(16,10))
        self.buttons={}
        for name,mode in MODES.items():
            b=button(panel,name,lambda mode=mode:self.choose(mode),WHITE,INK)
            b.config(anchor='w',pady=6)
            b.pack(fill='x',padx=15,pady=1)
            self.buttons[mode]=b
        self.explain=label(panel,'',10,MUTED,wraplength=254,justify='left')
        self.explain.pack(anchor='w',padx=19,pady=(10,8))
        self.missing=label(panel,'',9,'#834707',wraplength=257,justify='left')
        self.missing.pack(anchor='w',padx=19,pady=5)
        left=tk.Frame(self.workspace,bg=WHITE,padx=16,pady=15)
        left.pack(fill='both',expand=True)
        tools=tk.Frame(left,bg=WHITE)
        tools.pack(fill='x',pady=(0,12))
        self.title=label(tools,'보유 인형',13,INK,True)
        self.title.pack(side='left')
        self.query=tk.StringVar()
        entry=tk.Entry(tools,textvariable=self.query,relief='flat',bg='#edf2f6',font=(FONT,11),width=18)
        entry.pack(side='right',ipady=5)
        label(tools,'이름 검색  ',9,MUTED).pack(side='right')
        self.query.trace_add('write',lambda *_: self.populate())
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('Treeview',rowheight=33,background=WHITE,fieldbackground=WHITE,
                        font=(FONT,10),foreground=INK,borderwidth=0)
        style.configure('Treeview.Heading',font=(FONT,9,'bold'),background='#eaf0f4',
                        foreground=MUTED,relief='flat',padding=7)
        style.map('Treeview',background=[('selected','#c9f5e9')],foreground=[('selected',ACCENT)])
        columns=('이름','레벨','돌파','결합도','코어','저장 편성')
        self.tree=ttk.Treeview(left,columns=columns,show='headings',selectmode='browse')
        for name,width in zip(columns,(135,70,64,72,68,90)):
            self.tree.heading(name,text=name)
            self.tree.column(name,width=width,anchor='center')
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
        items=[x for x in self.data['dolls'] if self.query.get().strip().lower() in x.get('name',x['typeId']).lower()]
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
        estimated=sum(x['dupes'] is None and x.get('dupesCandidate')==0 for x in data['dolls'])
        missing=sum(x['dupes'] is None for x in data['dolls'])-estimated
        self.missing.config(text=f'0* 명함 추정 {estimated}명  ·  돌파 미확인 {missing}명\n재화·티켓 총액 및 조달 기록 미확인\n게임 내 보유 총수와 대조해 주세요.')
        stamp=datetime.fromisoformat(data['metadata']['observedAt']).astimezone().strftime('%Y.%m.%d   %H:%M')
        source='가상 계정' if data['metadata']['synthetic'] else '로그인 백업'
        ref='한국어 도감 연결됨' if db and data['metadata']['catalogVersion']==REFERENCE else '도감 미연결 · 일부 이름은 ID로 표시'
        self.status.config(text=f'{source}     {stamp}      /      {ref}      /      저장 편성 밖 {len(data["dolls"])-len(self.active)}명')
        self.selected=None
        self.query.set('')
        self.pick()
        self.choose('all')

    def preview(self):
        win=tk.Toplevel(self.root,bg=WHITE)
        win.title('JSON 미리보기')
        win.geometry('850x600')
        label(win,'JSON 미리보기   /   들여쓰기는 화면에서만 표시됩니다.',11,INK,True).pack(padx=18,pady=15,anchor='w')
        box=tk.Text(win,wrap='none',font=('Consolas',11),bg=INK,fg='#e6faf8',padx=15,pady=10)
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

    def set_busy(self,state):
        self.busy=state
        for b in (self.refresh_button,self.open_button):
            b.config(state='disabled' if state else 'normal')
        if state:
            self.stop.pack(side='right',padx=4)
        else:
            self.stop.pack_forget()
        for b in (self.save_button,self.preview_button):
            b.config(state='normal' if self.raw else 'disabled')

    def load(self,kind,path=None):
        if self.busy:
            return
        self.set_busy(True)
        self.cancel.clear()
        self.status.config(text='수집기를 검증하고 있습니다…' if kind=='live' else '계정 자료와 한국어 도감을 확인하고 있습니다…')
        def worker():
            try:
                if kind=='live':
                    exe=prepare_tool()
                    if self.cancel.is_set():
                        raise InterruptedError
                    since=time.time()
                    subprocess.Popen([str(exe)],cwd=exe.parent,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))
                    self.events.put(('status','외부 수집기에서 준비 완료를 확인한 뒤 게임에 로그인하세요. 새 백업을 기다리고 있습니다.'))
                    data=wait_bundle(portable_bundle(),since,cancel=self.cancel)
                elif kind=='cache':
                    data=json.loads(CACHE.read_bytes())
                else:
                    try:
                        data=import_bundle(path)
                    except PermissionError:
                        if path!=portable_bundle():
                            raise
                        data=import_bundle(copy_protected_bundle(path))
                try:
                    db=catalog() if data['metadata']['catalogVersion']==REFERENCE else None
                except (OSError,ValueError):
                    db=None
                self.events.put(('done',(data,db)))
            except InterruptedError:
                self.events.put(('fail','대기를 취소했습니다. 외부 수집기는 별도로 종료하세요.'))
            except Exception as error:
                reason='수집기 다운로드·검증 또는 백업 확인에 실패했습니다.' if kind=='live' else '정상 1.6.2 백업 ZIP과 읽기 권한을 확인하세요.'
                self.events.put(('fail',reason+'  ('+type(error).__name__+')'))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        while not self.events.empty():
            kind,msg=self.events.get()
            if kind=='status':
                self.status.config(text=msg)
                continue
            self.set_busy(False)
            if self.cancel.is_set():
                self.status.config(text='대기를 취소했습니다. 외부 수집기는 별도로 종료하세요.')
            elif kind=='done':
                try:
                    self.display(*msg)
                    HOME.mkdir(parents=True,exist_ok=True)
                    write_verified(CACHE,json.dumps(self.data,ensure_ascii=False))
                except OSError:
                    self.status.config(text='최근 계정 저장 실패 · JSON 저장으로 따로 보관하세요.')
                except (KeyError,TypeError,ValueError):
                    self.status.config(text='최근 자료를 읽지 못했습니다. 정상 백업 ZIP을 다시 열어 주세요.')
            else:
                self.status.config(text=msg)
        self.root.after(120,self.poll)

    def open_file(self):
        path=filedialog.askopenfilename(filetypes=[('GF2 백업','*.zip')],initialdir=portable_bundle().parent)
        if path:
            self.load('file',Path(path))

    def refresh(self):
        if messagebox.askokcancel('외부 수집기 사용 전 확인',
            '게임을 먼저 종료하세요. GF2-csv_exporter 1.6.2를 준비하고 실행합니다.\n\n'
            '비공식 도구가 WinDivert로 로그인 통신을 읽습니다. 한국 운영사의 허용 여부는 미확인입니다. '
            '관리자 권한과 캡처 시작은 직접 결정하세요. 완료 확인 시 게임이 종료될 수 있습니다.\n\n'
            '인증서나 드라이버를 이 앱이 직접 설치하지 않습니다. 계속하시겠습니까?',default='cancel'):
            self.load('live')

    def close(self):
        self.cancel.set()
        self.root.destroy()


def main():
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    app=App(root)
    if len(sys.argv)==2 and Path(sys.argv[1]).suffix.lower()=='.zip':
        app.load('file',Path(sys.argv[1]))
    elif CACHE.is_file():
        app.load('cache')
    root.mainloop()


if __name__=='__main__':
    main()
