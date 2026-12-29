"""Janela independente de mapas estáticos e imagens próprias."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import webbrowser

from PIL import Image, ImageTk, ImageGrab
import avalon as av
import avalon_windows as win

class AvalonPanel:
    def __init__(self,app,side,root):
        self.app=app
        self.root=Path(root)
        self.window=None
        self.busy=False
        self.jobs=queue.Queue()
        self.sequence=0
        self.image=None
        self.pending=None
        self.selected=None
        self.last_keys=(False,False)
        self.capture_due=None
        self.cache={}
        self.tick_id=None
        self.preview_job=None
        self.resize_job=None
        self.button=ttk.Button(side,text='Mapas • Avalon',style='Nav.TButton',command=self.open)
        self.button.pack(fill='x',pady=2)

    def open(self):
        if self.window is not None:
            self.window.deiconify()
            self.window.lift()
            self.refresh()
            self.start_tick()
            return
        try:
            self.base=av.read_catalog()
            self.archive=av.Archive(self.root)
        except Exception as exc:
            messagebox.showerror('Avalon',f'Não foi possível abrir o catálogo: {exc}',parent=self.app)
            return
        w=self.window=tk.Toplevel(self.app)
        w.title('AMA • Catálogo de Avalon')
        w.geometry('1180x780');w.minsize(780,530)
        w.protocol('WM_DELETE_WINDOW',self.hide)
        shell=ttk.Frame(w,padding=12);shell.pack(fill='both',expand=True)
        ttk.Label(shell,text='Mapas de Avalon',style='Title.TLabel').pack(anchor='w')
        line=ttk.Frame(shell);line.pack(fill='x',pady=(6,5))
        self.search=tk.StringVar(master=w)
        self.tier=tk.StringVar(master=w,value='Todos')
        self.resource=tk.StringVar(master=w,value='Todos')
        self.size=tk.StringVar(master=w,value='Todos')
        self.content=tk.StringVar(master=w,value='Todos')
        def field(label,var,values=None,width=12):
            f=ttk.Frame(line);f.pack(side='left',fill='x',padx=(0,8))
            ttk.Label(f,text=label).pack(anchor='w')
            box=ttk.Entry(f,textvariable=var,width=width) if values is None else ttk.Combobox(f,textvariable=var,values=values,width=width,state='readonly')
            box.pack(fill='x');var.trace_add('write',lambda *_:self.refresh())
        self.resource_options={'Todos':'Todos',**{v:k for k,v in av.RESOURCES.items()}}
        self.content_options={'Todos':'Todos','Com imagem local':'Com imagem local','Sem imagem local':'Sem imagem local',
                              **{'Baú '+v:k for k,v in av.CHESTS.items()},**{'DG '+v:k for k,v in av.DUNGEONS.items()},
                              'Abrigo':'Abrigo','Brecilien (catálogo)':'Brecilien (catálogo)'}
        field('Pesquisar mapa',self.search,width=31)
        field('Tier',self.tier,['Todos','T4','T5','T6','T7','T8','?'],6)
        field('Recurso',self.resource,list(self.resource_options),11)
        field('Spot',self.size,['Todos','Grandes','Pequenos'],10)
        field('Conteúdo',self.content,list(self.content_options),21)
        ttk.Button(line,text='Limpar',command=self.clear_filters).pack(side='left',anchor='s')
        tools=ttk.Frame(shell);tools.pack(fill='x',pady=(0,6))
        ttk.Button(tools,text='Importar print',command=self.import_file).pack(side='left')
        ttk.Button(tools,text='Colar print',command=self.paste).pack(side='left',padx=4)
        ttk.Button(tools,text='Salvar captura',command=self.save_capture).pack(side='left')
        self.capture_enabled=tk.BooleanVar(master=w,value=False)
        check=ttk.Checkbutton(tools,text='Atalhos de tela nesta sessão (N e Ctrl+Shift+M)',variable=self.capture_enabled,command=self.toggle_hotkeys)
        check.pack(side='left',padx=10)
        if not win.IS_WINDOWS:check.state(['disabled'])
        self.count=tk.StringVar(master=w);ttk.Label(shell,textvariable=self.count).pack(anchor='w')
        body=ttk.Panedwindow(shell,orient='horizontal');body.pack(fill='both',expand=True)
        left=ttk.Frame(body,padding=(0,4,6,4));right=ttk.Frame(body,padding=(6,4,0,4));body.add(left,weight=1);body.add(right,weight=3)
        self.tree=ttk.Treeview(left,columns=('tier','big','small','local'),show='tree headings',selectmode='browse')
        for col,label,width in (('#0','Mapa',175),('tier','Tier',50),('big','G',36),('small','P',36),('local','Print',55)):
            self.tree.heading(col,text=label);self.tree.column(col,width=width,minwidth=30,stretch=col=='#0',anchor='w' if col=='#0' else 'center')
        scroll=ttk.Scrollbar(left,command=self.tree.yview);scroll.pack(side='right',fill='y')
        self.tree.configure(yscrollcommand=scroll.set);self.tree.pack(side='left',fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.choose)
        self.title=tk.StringVar(master=w,value='Selecione um mapa')
        self.detail=tk.StringVar(master=w,value='G = spots grandes  •  P = spots pequenos')
        ttk.Label(right,textvariable=self.title,style='Title.TLabel').pack(anchor='w')
        ttk.Label(right,textvariable=self.detail,wraplength=720,justify='left').pack(fill='x',anchor='w',pady=(4,3))
        bar=ttk.Frame(right);bar.pack(fill='x',pady=3)
        self.actual=tk.BooleanVar(master=w,value=False)
        ttk.Checkbutton(bar,text='Resolução original',variable=self.actual,command=self.draw).pack(side='left')
        ttk.Button(bar,text='Ver imagem/fonte online',command=self.open_source).pack(side='left',padx=4)
        ttk.Button(bar,text='Anotações e tiers',command=self.notes).pack(side='left')
        ttk.Button(bar,text='Voltar ao mapa',command=self.discard_capture).pack(side='left',padx=4)
        preview=ttk.Frame(right);preview.pack(fill='both',expand=True)
        self.canvas=tk.Canvas(preview,bg='#222a2b',highlightthickness=0)
        sx=ttk.Scrollbar(preview,orient='horizontal',command=self.canvas.xview);sy=ttk.Scrollbar(preview,command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        sy.pack(side='right',fill='y');sx.pack(side='bottom',fill='x');self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',self.schedule_draw)
        self.status=tk.StringVar(master=w,value='Catálogo de referência • imagens consultadas sob demanda • prints ficam apenas no computador.')
        ttk.Label(shell,textvariable=self.status,wraplength=1080,justify='left').pack(fill='x',pady=(5,0))
        ttk.Label(shell,text='Fontes: Avalon Atlas (MIT) e All Things Albion. Dados estáticos; não representam conexões de portais ou recursos disponíveis agora.',wraplength=1080).pack(fill='x')
        self.refresh();self.start_tick()

    def hide(self):
        self.capture_enabled.set(False)
        self.capture_due=None
        if self.tick_id is not None:
            self.window.after_cancel(self.tick_id);self.tick_id=None
        self.window.withdraw()

    def toggle_hotkeys(self):
        self.last_keys=win.read_keys()
        self.capture_due=None
        if self.capture_enabled.get():
            self.status.set('Atalhos ativos. N: captura para revisar. Ctrl+Shift+M: consultar nome sob o mouse. Use em modo janela e confira as regras do jogo.')
        else:
            self.status.set('Atalhos desligados. Importar/colar e pesquisar continuam disponíveis.')

    def clear_filters(self):
        self.search.set('');self.tier.set('Todos');self.resource.set('Todos');self.size.set('Todos');self.content.set('Todos')

    def refresh(self):
        if not hasattr(self,'tree'):
            return
        records=self.archive.records(self.base)
        self.records=records
        target=self.selected
        existing=self.tree.get_children()
        if existing:self.tree.delete(*existing)
        total=0
        for k,row in sorted(records.items(),key=lambda item:item[1]['name'].casefold()):
            local=self.archive.has(k)
            if not av.matches(row,self.search.get(),self.tier.get(),self.resource_options[self.resource.get()],
                              self.size.get(),self.content_options[self.content.get()],local):
                continue
            s=row.get('spots',{})
            self.tree.insert('','end',iid=k,text=row['name'],values=(row.get('tier','?'),len(s['big']) if 'big' in s else '—',
                             len(s['small']) if 'small' in s else '—','Sim' if local else '—'))
            total+=1
        if target and self.tree.exists(target):
            self.tree.selection_set(target)
        self.count.set(f'{total} / {len(records)} mapas   •   {sum(self.archive.has(k) for k in records)} prints locais')

    def choose(self,_event=None):
        items=self.tree.selection()
        if items and items[0]!=self.selected:
            if self.pending is not None and not messagebox.askyesno('Captura pendente','Descartar o print ainda não salvo?',parent=self.window):
                if self.selected and self.tree.exists(self.selected):self.tree.selection_set(self.selected)
                return
            self.selected=items[0];self.pending=None;self.load_selected()

    def load_selected(self):
        if self.selected not in self.records:
            self.image=None;self.title.set('Selecione um mapa');self.detail.set('');self.status.set('Nenhum mapa selecionado.');self.draw();return
        key=self.selected;row=self.records[key];self.sequence+=1
        self.image=None;self.draw()
        self.title.set(row['name']+'  •  '+row.get('tier','?'))
        def counts(field,labels):
            data=row.get(field,{})
            return '  •  '.join(f'{n} {labels[k]}' for k,n in data.items() if k in labels and n) or ('Nenhum catalogado' if data else 'Desconhecidos')
        note=self.archive.local.get(key,{}).get('notes','')
        flags=[]
        if row.get('type','').startswith('TUNNEL_HIDEOUT'):flags.append('Zona de abrigo')
        if row.get('brecilien'):flags.append('Brecilien (referência estática)')
        flag_text='  •  '.join(flags)
        self.detail.set((flag_text+'\n' if flags else '')+'Grandes: '+av.spot_summary(row,'big')+'\nPequenos: '+av.spot_summary(row,'small')+'\nBaús: '+counts('chests',av.CHESTS)+'  |  DGs: '+counts('dungeons',av.DUNGEONS)+('\nNotas: '+note if note else ''))
        if self.preview_job is not None:
            self.window.after_cancel(self.preview_job);self.preview_job=None
        if self.archive.has(key):
            try:
                self.image=av.safe_image(self.archive.path(key));self.draw()
                self.status.set('Print local • armazenado em resolução original.')
            except Exception as exc:self.status.set(f'Print local indisponível: {exc}')
        elif key in self.base:
            if key in self.cache:
                self.image=self.cache[key];self.draw();self.status.set('Imagem de referência • Avalon Atlas.')
            else:
                self.status.set('Carregando imagem de referência…')
                seq=self.sequence
                self.preview_job=self.window.after(250,lambda:self.request_image(seq,key,row))
        else:self.status.set('Mapa adicionado ao acervo. Importe ou cole um print para catalogar.')

    def request_image(self,seq,key,row):
        self.preview_job=None
        # Uma consulta de imagem por vez; a seleção mais nova tem prioridade.
        if getattr(self,'image_loading',False):
            self.preview_job=self.window.after(300,lambda:self.request_image(seq,key,row));return
        self.image_loading=True
        def work():
            try:self.jobs.put(('image',seq,key,av.remote_image(row),None))
            except Exception as exc:self.jobs.put(('image',seq,key,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def schedule_draw(self,_event=None):
        if self.resize_job is not None:self.window.after_cancel(self.resize_job)
        self.resize_job=self.window.after(80,self.draw)

    def draw(self):
        self.resize_job=None
        self.canvas.delete('all')
        if self.image is None:
            self.canvas.create_text(12,15,text='Imagem do mapa',anchor='nw',fill='#cbd5d1')
            self.canvas.config(scrollregion=(0,0,1,1));self.photo=None
            return
        img=self.image.copy()
        if not self.actual.get():
            img.thumbnail((max(1,self.canvas.winfo_width()-4),max(1,self.canvas.winfo_height()-4)),Image.Resampling.LANCZOS)
        self.photo=ImageTk.PhotoImage(img,master=self.window)
        self.canvas.create_image(0,0,anchor='nw',image=self.photo)
        self.canvas.config(scrollregion=(0,0,img.width,img.height));self.canvas.xview_moveto(0);self.canvas.yview_moveto(0)

    def start_tick(self):
        if self.tick_id is None:self.tick()

    def tick(self):
        self.tick_id=None
        while True:
            try:kind,seq,key,result,error=self.jobs.get_nowait()
            except queue.Empty:break
            if kind=='image':
                self.image_loading=False
                if result is not None:
                    self.cache[key]=result
                    while len(self.cache)>6:self.cache.pop(next(iter(self.cache)))
                    if seq==self.sequence:
                        self.image=result;self.draw();self.status.set('Imagem de referência • Avalon Atlas.')
                elif seq==self.sequence:self.status.set('Imagem online indisponível. Use a fonte ou seu próprio print.')
            elif kind=='ocr':
                self.busy=False
                if seq!=self.sequence:continue
                if error:
                    self.status.set(error);continue
                found=av.exact_names(result or '',self.records)
                if len(found)==1:
                    if key=='capture':
                        self.capture_name=self.records[found[0]]['name']
                        self.title.set('Revisar captura — '+self.capture_name)
                        self.status.set('Nome sugerido pelo OCR. Confirme em Salvar captura.')
                    else:
                        self.clear_filters();self.selected=found[0];self.refresh();self.tree.see(self.selected);self.pending=None;self.load_selected()
                else:
                    self.status.set('OCR: '+('vários nomes encontrados; escolha manualmente.' if found else 'nome não reconhecido; pesquise ou informe o nome.')+(' '+str(result)[:140] if result else ''))
        if self.capture_enabled.get() and not getattr(self.app,'_update_installing',False):
            keys=win.read_keys();hwnd=win.foreground_game()
            if hwnd:
                if keys[0] and not self.last_keys[0] and not keys[1]:
                    self.capture_due=(time.monotonic()+.8,hwnd,False)
                elif keys[1] and not self.last_keys[1]:
                    self.capture_due=(time.monotonic()+.1,hwnd,True)
            if self.capture_due and time.monotonic()>=self.capture_due[0]:
                _,expected,tooltip=self.capture_due;self.capture_due=None
                if hwnd==expected and not self.busy and (tooltip or not keys[0]):
                    if self.pending is not None:
                        self.status.set('Salve ou descarte o print pendente antes de capturar outro.')
                    else:
                        self.on_capture(hwnd,tooltip)
            self.last_keys=keys
        self.tick_id=self.window.after(75 if self.capture_enabled.get() else 200,self.tick)

    def on_capture(self,hwnd,tooltip):
        try:
            image=win.capture(hwnd,tooltip)
            if tooltip:
                self.sequence+=1;self.ocr(image,'lookup')
            else:self.review(image,auto_ocr=True)
        except Exception as exc:self.status.set(str(exc))


    def ocr(self,img,kind):
        if self.busy:return
        self.busy=True;seq=self.sequence
        self.status.set('Lendo texto da imagem localmente…')
        def work():
            try:self.jobs.put(('ocr',seq,kind,win.recognize(img),None))
            except Exception as exc:self.jobs.put(('ocr',seq,kind,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def review(self,image,auto_ocr=False):
        if image.width*image.height>av.MAX_PIXELS:
            raise ValueError('Imagem acima de 32 megapixels.')
        if self.pending is not None and not messagebox.askyesno('Captura pendente','Descartar o print ainda não salvo?',parent=self.window):
            return
        self.sequence+=1
        self.pending=image.convert('RGB');self.image=self.pending;self.capture_name=''
        self.title.set('Revisar captura • confirme o nome antes de salvar')
        self.detail.set('O print ainda não foi salvo. Confira se o mapa está aberto e se não há informações privadas na imagem.')
        self.draw();self.status.set('Captura em memória. Digite o nome em Salvar captura.')
        if auto_ocr:self.ocr(self.pending,'capture')

    def import_file(self):
        path=filedialog.askopenfilename(parent=self.window,title='Selecionar print de mapa',filetypes=[('Imagens','*.png *.jpg *.jpeg *.webp *.bmp')])
        if path:
            try:self.review(av.safe_image(path),auto_ocr=win.IS_WINDOWS)
            except Exception as exc:messagebox.showerror('Avalon',str(exc),parent=self.window)

    def paste(self):
        try:
            data=ImageGrab.grabclipboard()
            if isinstance(data,Image.Image):self.review(data,auto_ocr=win.IS_WINDOWS)
            elif isinstance(data,list) and len(data)==1:self.review(av.safe_image(data[0]),auto_ocr=win.IS_WINDOWS)
            else:self.status.set('Copie um print de mapa para a área de transferência primeiro.')
        except Exception as exc:self.status.set(str(exc))

    def save_capture(self):
        if self.pending is None:
            self.status.set('Capture, importe ou cole uma imagem primeiro.');return
        name=simpledialog.askstring('Catalogar print','Confira ou informe o nome exato do mapa:',initialvalue=self.capture_name,parent=self.window)
        if name is None:return
        try:
            name=av.valid_name(name);key=av.name_key(name);known=self.records.get(key)
            if known:name=known['name']
            if self.archive.has(key) and not messagebox.askyesno('Substituir print?',f'Substituir a imagem local de {name}?',parent=self.window):return
            tier=known.get('tier') if known else '?'
            key=self.archive.update(name,tier=tier,image=self.pending)
            self.pending=None;self.clear_filters();self.selected=key;self.refresh();self.tree.see(key);self.load_selected()
            self.status.set('Print salvo localmente. A imagem original foi preservada em PNG.')
        except Exception as exc:messagebox.showerror('Não foi possível salvar',str(exc),parent=self.window)

    def discard_capture(self):
        if self.pending is not None:self.pending=None;self.sequence+=1;self.load_selected()

    def notes(self):
        if self.selected not in self.records:return
        row=self.records[self.selected];old=self.archive.local.get(self.selected,{})
        note=simpledialog.askstring('Anotações e tiers','Registre tiers de recursos, pontos ou observações do mapa:',initialvalue=old.get('notes',''),parent=self.window)
        if note is None:return
        tier=row.get('tier','?')
        if self.selected not in self.base:
            supplied=simpledialog.askstring('Tier','Tier do mapa (T4 a T8, ou ? se desconhecido):',initialvalue=tier,parent=self.window)
            if supplied is None:return
            tier=supplied.upper().strip()
            if tier not in ('T4','T5','T6','T7','T8','?'):
                messagebox.showerror('Avalon','Tier inválido.',parent=self.window);return
        try:
            self.archive.update(row['name'],tier=tier,notes=note)
            self.refresh();self.load_selected()
        except Exception as exc:messagebox.showerror('Avalon',str(exc),parent=self.window)

    def open_source(self):
        if self.selected in self.base:
            webbrowser.open(av.MAP_URL+self.base[self.selected]['name'].lower()+'.webp')
        else:webbrowser.open(av.DETAIL_SOURCE)
