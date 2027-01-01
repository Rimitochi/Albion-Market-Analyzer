"""Janela independente de mapas estáticos e imagens próprias."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import webbrowser
import weakref
from urllib.error import HTTPError

from PIL import Image, ImageTk, ImageGrab
import avalon as av
import avalon_windows as win
import avalon_vision as vision
import avalon_preview as portal_art
from avalon_details import MapInfo, IconBank, ActionBar
from avalon_auto import HoverGate, Calibration, Drafts

class AvalonPanel:
    def __init__(self,app,side,root):
        self.app=app
        self.root=Path(root)
        self.window=None
        self.busy=False;self.active_capture_kind=None
        self.jobs=queue.Queue()
        self.sequence=0
        self.image=None
        self.image_is_reference=False
        self.original_window=None
        self.pending=None
        self.selected=None
        self.last_keys=(False,False)
        self.capture_due=None
        self.map_epoch=0;self.map_cancel=threading.Event()
        self.cache={}
        self.tick_id=None
        self.preview_job=None
        self.resize_job=None
        self.filter_job=None
        self.hover_gate=HoverGate()
        self.ocr_session=win.OCRSession()
        self.ocr_generation=0
        self.reviewing=False
        self.review_window=None
        self.draft_key=None
        self.library_cancel=threading.Event()
        self.library_running=False
        self.blue_sort=False
        self._suspend_refresh=False
        self.current_map=None
        self.automation_preferences=(win.IS_WINDOWS,win.IS_WINDOWS,win.IS_WINDOWS)
        self.display_source=None
        self.display_image=None
        self.monitor_checked=False
        self.second_monitor=False
        self.portal_preview=None
        self.portal_preview_timer=None
        self.portal_preview_key=None
        self.portal_context=None
        self.portal_render_busy=False
        self.portal_render_pending=None
        self.catalog_render_pending=None
        self.render_active=None
        self.catalog_render_failed=None
        self.portal_card_cache={}
        self.image_retry_sequence=None
        self.button=ttk.Button(side,text='Mapas • Avalon',style='Nav.TButton',command=self.open)
        categories=getattr(app,'catnav',None)
        if categories is not None and categories.master==side and categories.winfo_manager()=='pack':
            self.button.pack(fill='x',pady=2,before=categories)
        else:self.button.pack(fill='x',pady=2)

    def open(self):
        if self.window is not None:
            was_hidden=self.window.state()=='withdrawn'
            self.window.deiconify()
            self.window.lift()
            if was_hidden:
                self.capture_enabled.set(self.automation_preferences[0]);self.hover_enabled.set(self.automation_preferences[1]);self.auto_save.set(self.automation_preferences[2])
            self.refresh()
            self.draw()
            self.start_tick()
            return
        try:
            self.base=av.read_catalog()
            self.archive=av.Archive(self.root)
            self.calibration=Calibration.load(self.root)
            self.drafts=Drafts(self.root)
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
            box.pack(fill='x');var.trace_add('write',lambda *_:self.schedule_filter() if values is None else self.refresh())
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
        ttk.Button(tools,text='Revisar prints',command=self.review_draft).pack(side='left',padx=4)
        ttk.Button(tools,text='Calibrar mapa',command=self.calibrate).pack(side='left')
        self.library_button=ttk.Button(tools,text='Baixar biblioteca (400)',command=self.library_toggle)
        self.library_button.pack(side='left',padx=4)
        self.library_status=tk.StringVar(master=w)
        ttk.Label(shell,textvariable=self.library_status,wraplength=1000).pack(fill='x')
        options=ttk.Frame(shell);options.pack(fill='x',pady=(0,5))
        self.capture_enabled=tk.BooleanVar(master=w,value=self.automation_preferences[0])
        self.hover_enabled=tk.BooleanVar(master=w,value=self.automation_preferences[1])
        self.auto_save=tk.BooleanVar(master=w,value=self.automation_preferences[2])
        self.other_monitor=tk.BooleanVar(master=w,value=True)
        self.floating=tk.BooleanVar(master=w,value=win.IS_WINDOWS)
        for label,var,callback in (
            ('N / Ctrl+Shift+M',self.capture_enabled,self.toggle_hotkeys),
            ('Portal ao parar/clicar',self.hover_enabled,self.toggle_hover),
            ('Salvar N automaticamente',self.auto_save,self.toggle_save),
            ('Outro monitor',self.other_monitor,lambda:setattr(self,'monitor_checked',False)),
            ('Prévia flutuante',self.floating,self.close_portal_preview),
        ):
            check=ttk.Checkbutton(options,text=label,variable=var,command=callback)
            check.pack(side='left',padx=(0,10))
            if not win.IS_WINDOWS:check.state(['disabled'])
        ttk.Button(options,text='Só baús azuis',command=self.blue_only).pack(side='right')
        self.count=tk.StringVar(master=w);ttk.Label(shell,textvariable=self.count).pack(anchor='w')
        body=ttk.Panedwindow(shell,orient='horizontal');body.pack(fill='both',expand=True)
        left=ttk.Frame(body,padding=(0,4,6,4));right=ttk.Frame(body,padding=(6,4,0,4));body.add(left,weight=1);body.add(right,weight=3)
        self.tree=ttk.Treeview(left,columns=('tier','blue','big','small','local'),show='tree headings',selectmode='browse')
        for col,label,width in (('#0','Mapa',155),('tier','Tier',45),('blue','Azuis',50),('big','G',36),('small','P',36),('local','Print',55)):
            self.tree.heading(col,text=label);self.tree.column(col,width=width,minwidth=30,stretch=col=='#0',anchor='w' if col=='#0' else 'center')
        self.tree.heading('blue',command=self.sort_blue)
        scroll=ttk.Scrollbar(left,command=self.tree.yview);scroll.pack(side='right',fill='y')
        self.tree.configure(yscrollcommand=scroll.set);self.tree.pack(side='left',fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.choose)
        self.tree.bind('<Double-1>',lambda e:self.return_catalog() if self.selected is not None else None)
        self.title=tk.StringVar(master=w,value='Selecione um mapa')
        self.detail=tk.StringVar(master=w,value='')
        self.map_background=ttk.Style(w).lookup('TFrame','background') or '#d8b995'
        self.detail_icons=IconBank(w)
        self.info=MapInfo(right,self.detail_icons,self.map_background)
        self.info.pack(fill='x',anchor='w',pady=(0,4))
        self.info.show()
        self.action_bar=ActionBar(right,self.detail_icons,self.open_original,(
            ('online','Fonte online',self.open_source),
            ('notes','Notas e tiers',self.notes),
            ('back','Catálogo',self.return_catalog),
            ('trash','Descartar print',self.discard_capture),
        ))
        self.action_bar.pack(fill='x',pady=(0,3))
        preview=ttk.Frame(right);preview.pack(fill='both',expand=True)
        self.canvas=tk.Canvas(preview,bg=self.map_background,highlightthickness=0,borderwidth=0,relief='flat')
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',self.schedule_draw)
        self.status=tk.StringVar(master=w,value='N: leitura automática do nome abaixo do minimapa • passe o mouse ou clique no portal • prints ficam apenas no computador.' if win.IS_WINDOWS else 'Catálogo de referência • prints ficam apenas no computador.')
        ttk.Label(shell,textvariable=self.status,wraplength=1080,justify='left').pack(fill='x',pady=(5,0))
        ttk.Label(shell,text='Fontes: Avalon Atlas (MIT) e All Things Albion. Dados estáticos; não representam conexões de portais ou recursos disponíveis agora.',wraplength=1080).pack(fill='x')
        self.refresh();self.start_tick()

    def hide(self):
        self.close_original()
        if self.filter_job is not None:self.window.after_cancel(self.filter_job);self.filter_job=None
        if self.review_window is not None and self.review_window.winfo_exists():self.review_window.destroy()
        self.close_portal_preview();self.portal_preview_key=None;self.catalog_render_pending=None
        self.automation_preferences=(self.capture_enabled.get(),self.hover_enabled.get(),self.auto_save.get())
        self.capture_enabled.set(False);self.hover_enabled.set(False);self.auto_save.set(False)
        self.capture_due=None;self.map_cancel.set();self.map_epoch+=1;self.hover_gate.reset()
        self.ocr_generation+=1;self.busy=False
        self.ocr_session.close();self.ocr_session=win.OCRSession()
        if self.tick_id is not None:
            self.window.after_cancel(self.tick_id);self.tick_id=None
        self.window.withdraw()

    def toggle_hotkeys(self):
        self.last_keys=win.read_keys()
        self.capture_due=None;self.map_cancel.set();self.map_epoch+=1;self.monitor_checked=False;self.close_portal_preview()
        if self.capture_enabled.get():
            self.status.set('Atalhos ativos. N: captura do mapa aberto. Ctrl+Shift+M: consultar nome sob o mouse. Use em modo janela e confira as regras do jogo.')
        else:
            self.auto_save.set(False)
            self.status.set('Atalhos desligados. Importar/colar e pesquisar continuam disponíveis.')

    def toggle_hover(self):
        self.hover_gate.reset();self.monitor_checked=False;self.close_portal_preview()
        if self.hover_enabled.get():
            self.status.set('Consulta automática de nomes visíveis. Mantenha o mouse sobre um portal por meio segundo; janela externa, sem interação com o jogo. Confira as regras do Albion.')
        else:self.status.set('Consulta automática desligada.')

    def toggle_save(self):
        if self.auto_save.get():
            self.capture_enabled.set(True);self.toggle_hotkeys()
            self.status.set('N: aguarda o mapa estabilizar, lê o nome e salva somente se ainda não catalogado. Nomes incertos ficam pendentes.')
        else:self.status.set('N continua disponível para revisão manual.')

    def blue_only(self):
        self.blue_sort=True;self.clear_filters(refresh=False)
        self.content.set('Baú Azul')

    def sort_blue(self):
        self.blue_sort=not self.blue_sort;self.refresh()

    def clear_filters(self,refresh=True):
        self._suspend_refresh=True
        try:
            self.search.set('');self.tier.set('Todos');self.resource.set('Todos');self.size.set('Todos');self.content.set('Todos')
        finally:self._suspend_refresh=False
        if refresh:self.refresh()

    def schedule_filter(self):
        if self._suspend_refresh:return
        if self.filter_job is not None:self.window.after_cancel(self.filter_job)
        self.filter_job=self.window.after(180,self.refresh)

    def refresh(self):
        if self.filter_job is not None:self.window.after_cancel(self.filter_job);self.filter_job=None
        if self._suspend_refresh or not hasattr(self,'tree'):
            return
        records=self.archive.records(self.base)
        self.records=records
        target=self.selected
        existing=self.tree.get_children()
        if existing:self.tree.delete(*existing)
        total=0
        def ordering(item):
            row=item[1]
            return (-row.get('chests',{}).get('blue',0) if self.blue_sort else 0,row['name'].casefold())
        try:local_files={p.name for p in self.archive.root.iterdir() if p.suffix=='.png' and p.is_file()}
        except OSError:local_files=set()
        local_count=0
        for k,row in sorted(records.items(),key=ordering):
            local=self.archive.path(k).name in local_files;local_count+=int(local)
            if not av.matches(row,self.search.get(),self.tier.get(),self.resource_options[self.resource.get()],
                              self.size.get(),self.content_options[self.content.get()],local):
                continue
            s=row.get('spots',{})
            self.tree.insert('','end',iid=k,text=row['name'],values=(row.get('tier','?'),row.get('chests',{}).get('blue','—'),len(s['big']) if 'big' in s else '—',
                             len(s['small']) if 'small' in s else '—','Sim' if local else '—'))
            total+=1
        if target and self.tree.exists(target):
            self.tree.selection_set(target)
        if self.review_window is not None and self.review_window.winfo_exists() and hasattr(self,'review_list_refresh'):self.review_list_refresh()
        self.count.set(f'{total} / {len(records)} mapas   •   {local_count} prints locais   •   {len(self.drafts.keys())+int(self.pending is not None and self.draft_key is None)} em revisão')
        if not self.library_running:
            try:cached={p.name for p in (self.archive.root/'referencias').iterdir() if p.suffix=='.webp' and p.is_file()}
            except OSError:cached=set()
            downloaded=sum(av.reference_path(r,self.root).name in cached for r in self.base.values())
            self.library_status.set(f'Biblioteca offline: {downloaded}/{len(self.base)} arquivos baixados • qualidade verificada ao exibir.')

    def choose(self,_event=None):
        items=self.tree.selection()
        if items and items[0]!=self.selected:
            self.portal_preview_key=None;self.close_portal_preview()
            self.selected=items[0];self.reviewing=False;self.load_selected()

    def load_selected(self):
        self.image_is_reference=False
        if self.selected not in self.records:
            self.image=None;self.title.set('Selecione um mapa');self.detail.set('')
            self.info.show();self.status.set('Nenhum mapa selecionado.');self.draw();return
        key=self.selected;row=self.records[key];self.sequence+=1;self.reviewing=False
        self.image=None;self.draw()
        self.title.set(row['name']);self.detail.set('')
        self.info.show(row,self.archive.local.get(key,{}))
        if self.preview_job is not None:
            self.window.after_cancel(self.preview_job);self.preview_job=None
        if self.archive.has(key):
            try:
                self.image=av.safe_image(self.archive.path(key));self.draw()
                self.status.set('Print local • armazenado em resolução original.')
                return
            except Exception as exc:self.status.set(f'Print local indisponível: {exc}')
        if key in self.base:
            if key in self.cache:
                self.image=self.cache[key];self.image_is_reference=True;self.status.set('Imagem de referência • Avalon Atlas.');self.draw()
            else:
                # Offline disk cache must not wait behind an unrelated remote
                # download. Reading a small local reference is immediate.
                cached=av.reference_path(row,self.root)
                if cached.is_file():
                    try:
                        self.image=av.safe_image(cached);self.image_is_reference=True
                        self.status.set('Imagem de referência • biblioteca offline.');self.draw()
                        return
                    except (OSError,ValueError):pass
                self.status.set('Carregando imagem de referência…')
                seq=self.sequence
                self.preview_job=self.window.after(1,lambda:self.request_image(seq,key,row))
        else:self.status.set('Mapa adicionado ao acervo. Importe ou cole um print para catalogar.')

    def request_image(self,seq,key,row):
        self.preview_job=None
        # Uma consulta de imagem por vez; a seleção mais nova tem prioridade.
        if seq!=self.sequence:return
        if getattr(self,'image_loading',False):
            self.preview_job=self.window.after(120,lambda:self.request_image(seq,key,row));return
        if seq!=self.sequence:return
        self.image_loading=True
        def work():
            try:self.jobs.put(('image',seq,key,av.reference_image(row,self.root,timeout=3),None))
            except Exception as exc:self.jobs.put(('image',seq,key,None,exc))
        threading.Thread(target=work,daemon=True).start()

    def schedule_draw(self,_event=None):
        if self.resize_job is not None:self.window.after_cancel(self.resize_job)
        self.resize_job=self.window.after(80,self.draw)

    def draw(self):
        self.resize_job=None
        self.canvas.delete('all')
        self.action_bar.widgets[0].configure(state='disabled')
        if self.image is None:
            self.catalog_render_pending=None
            self.canvas.create_text(12,15,text='Imagem do mapa',anchor='nw',fill='#654421')
            self.canvas.config(scrollregion=(0,0,1,1));self.photo=None
            return
        if self.reviewing:
            # Retain the unadorned, full-resolution image for reviewing or
            # inspecting it; the decorated preview never replaces the original.
            self.catalog_render_pending=None
            img=self.image
        else:
            key=self.selected;row=self.records.get(key)
            width=640
            cache_key=self.card_key(key,row,width) if row else None
            cached=self.portal_card_cache.get(cache_key)
            failed=self.catalog_render_failed
            if cached and cached[0]() is self.image:
                img=cached[1]
                if img.info.get('reference_unavailable'):
                    self.status.set('Sem mapa de referência confiável • a fonte está recortada ou fora do formato. Capture com N.')
                else:self.action_bar.widgets[0].configure(state='normal')
            elif not row or (failed and failed[0]==cache_key and failed[1]() is self.image):
                if self.image_is_reference:
                    self.canvas.create_text(max(1,self.canvas.winfo_width())//2,max(1,self.canvas.winfo_height())//2,
                                            text='Sem mapa de referência confiável',fill='#654421')
                    self.canvas.config(scrollregion=(0,0,1,1));self.photo=None
                    return
                self.action_bar.widgets[0].configure(state='normal')
                if self.display_source is not self.image:
                    self.display_source=self.image;self.display_image=vision.preview_image(self.image)
                img=self.display_image
            else:
                self.canvas.create_text(max(1,self.canvas.winfo_width())//2,max(1,self.canvas.winfo_height())//2,
                                        text='Preparando mapa…',fill='#654421')
                self.canvas.config(scrollregion=(0,0,1,1));self.photo=None
                # Render at one stable size; resizing the window only scales
                # this cached image. A portal hover always has priority.
                request=(self.sequence,key,self.image,None,cache_key,dict(row),width)
                active=self.render_active
                if not (active and active[0]==self.sequence and active[2] is self.image
                        and active[4]==cache_key):
                    self.catalog_render_pending=request
                    # The hover caller will request its own size immediately
                    # after load_selected(). Otherwise render the catalogue now.
                    if self.portal_preview_key!=key or not self.floating.get() or not self.portal_context_valid():
                        self.start_portal_render()
                return
        viewport=(max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height()))
        size,origin,area=vision.fit_layout(img.size,viewport,False)
        if size!=img.size:img=img.resize(size,Image.Resampling.LANCZOS)
        self.photo=ImageTk.PhotoImage(img,master=self.window)
        self.canvas.create_image(*origin,anchor='nw',image=self.photo)
        self.canvas.config(scrollregion=(0,0,*area));self.canvas.xview_moveto(0);self.canvas.yview_moveto(0)

    def start_tick(self):
        if self.tick_id is None:self.tick()

    def tick(self):
        self.tick_id=None
        try:self._tick()
        except Exception as exc:
            self.status.set('Acompanhamento retomado após erro: '+str(exc)[:140])
        finally:
            if self.window is not None and self.window.winfo_exists() and self.window.state()!='withdrawn':
                enabled=self.capture_enabled.get() or self.hover_enabled.get()
                delay=45 if enabled else 80 if self.portal_render_busy else 350
                self.tick_id=self.window.after(delay,self.tick)

    def _tick(self):
        enabled=self.capture_enabled.get() or self.hover_enabled.get()
        if enabled and not getattr(self.app,'_update_installing',False):
            keys=win.read_keys();hwnd=win.foreground_game()
            if hwnd and not self.monitor_checked:
                self.monitor_checked=True;self.second_monitor=False
                if self.other_monitor.get():
                    try:self.second_monitor=win.place_secondary(self.window.winfo_id(),hwnd)
                    except (OSError,RuntimeError):pass
            now=time.monotonic()
            # Track the movement before consuming OCR results. A move away and
            # back during a slow OCR must not confirm the old hover.
            cursor=win.cursor_state() if hwnd else None
            if self.hover_enabled.get():self.hover_gate.track(hwnd,cursor,now)
            if self.portal_context and not self.portal_context_valid():self.close_portal_preview()
            if hwnd and self.capture_enabled.get():
                if keys[0] and not self.last_keys[0] and not keys[1]:
                    self.map_cancel.set();self.map_epoch+=1
                    if self.busy and self.active_capture_kind in ('map_read','portal_read'):
                        # N takes priority over passive portal OCR or a previous
                        # N. Invalidated workers never apply results.
                        self.ocr_generation+=1;self.busy=False
                        self.ocr_session.close();self.ocr_session=win.OCRSession()
                    self.capture_due=(now,hwnd,False)
                    self.hover_gate.reset();self.close_portal_preview()
                elif keys[1] and not self.last_keys[1]:
                    self.capture_due=(now,hwnd,True)
        while True:
            try:kind,seq,key,result,error=self.jobs.get_nowait()
            except queue.Empty:break
            if kind=='library_progress':
                self.library_status.set(f'Biblioteca: {seq}/{key} verificadas • {result} disponíveis • {error} falhas')
            elif kind=='library_done':
                self.library_running=False;self.library_button.configure(text='Baixar biblioteca (400)')
                self.refresh()
                self.status.set(f"Biblioteca: {result['stopped']} • {result['available']} disponíveis, {result['failed']} falhas nesta execução.")
            elif kind=='image':
                self.image_loading=False
                if result is not None:
                    self.cache[key]=result
                    while len(self.cache)>6:self.cache.pop(next(iter(self.cache)))
                    if seq==self.sequence:
                        self.image=result;self.image_is_reference=True;self.status.set('Imagem de referência • Avalon Atlas • disponível offline.');self.draw()
                        if self.portal_preview_key==key:self.display_portal_preview(key)
                elif seq==self.sequence:
                    code=error.code if isinstance(error,HTTPError) else None
                    missing=code==404 or 'não possui imagem' in str(error)
                    # Network failures are not evidence that the map is absent.
                    # Retry once on this selection, without a loop or a burst.
                    if (not missing and code not in (403,429) and self.portal_preview_key==key
                            and self.portal_context_valid() and self.image_retry_sequence!=seq):
                        self.image_retry_sequence=seq
                        if self.preview_job is not None:self.window.after_cancel(self.preview_job)
                        self.preview_job=self.window.after(450,lambda seq=seq,key=key,row=self.records[key]:self.request_image(seq,key,row))
                        note='Tentando carregar a referência novamente…'
                    else:
                        note=('Mapa catalogado; imagem de referência não registrada.' if missing
                              else 'Mapa catalogado; biblioteca temporariamente indisponível.')
                    self.status.set(note)
                    if self.portal_preview_key==key:
                        self.show_portal_notice(self.records[key]['name'],note)
            elif kind=='portal_render':
                self.portal_render_busy=False;self.render_active=None
                view,key,source,context,cache_key=seq
                if result is not None:
                    self.portal_card_cache[cache_key]=(weakref.ref(source),result)
                    while len(self.portal_card_cache)>6:self.portal_card_cache.pop(next(iter(self.portal_card_cache)))
                valid=(view==self.sequence and key==self.selected and self.image is source and not self.reviewing)
                if context is None:
                    if valid:
                        if result is None:self.catalog_render_failed=(cache_key,weakref.ref(source))
                        self.draw()
                elif (valid and key==self.portal_preview_key and context==self.portal_context
                      and self.portal_context_valid()):
                    if result is not None:self.make_portal_popup(image=result)
                    elif error:self.show_portal_notice(self.records[key]['name'],'Não foi possível preparar a prévia.')
                self.start_portal_render()
            elif kind in ('map_read','portal_read'):
                generation,view_sequence,*epoch=seq
                if generation!=self.ocr_generation:continue
                self.busy=False;self.active_capture_kind=None
                # A later N press invalidates the earlier capture, even if OCR
                # was running. Never save a delayed result of a closing map.
                if kind=='map_read' and (not epoch or epoch[0]!=self.map_epoch):continue
                if error:
                    if kind=='portal_read' and result and view_sequence==self.sequence:
                        self.apply_portal_reading(None,result[1])
                    self.status.set(error);continue
                if kind=='map_read':
                    self.apply_map_reading(result)
                elif view_sequence==self.sequence and result:
                    reading,origin=result
                    self.apply_portal_reading(reading,origin)
            elif kind=='ocr':
                generation,view_sequence=seq
                if generation!=self.ocr_generation:continue
                self.busy=False;self.active_capture_kind=None
                if view_sequence!=self.sequence:continue
                if error:
                    self.status.set(error)
                    continue
                found=av.exact_names(result or '',self.records)
                if len(found)==1:
                    if key=='capture':
                        self.capture_name=self.records[found[0]]['name']
                        if self.review_window is not None and self.review_window.winfo_exists():
                            if self.review_tree.selection()==('memory',) and not self.review_name.get():self.review_name.set(self.capture_name)
                            if self.review_tree.exists('memory'):self.review_tree.item('memory',values=(self.capture_name,))
                        if self.reviewing:
                            self.title.set('Revisar captura — '+self.capture_name)
                            self.info.show(heading=self.title.get(),message=self.detail.get())
                        self.status.set('Nome sugerido pelo OCR. Confirme em Salvar captura.')
                    else:self.show_portal(found[0])
                elif key!='hover':
                    if key=='capture' and not found and self.pending is not None:
                        from avalon_auto import plausible_unknown
                        suggestion=plausible_unknown(result,self.records)
                        if suggestion:self.capture_name=suggestion
                    self.status.set('OCR: '+('vários nomes encontrados; escolha manualmente.' if found else 'nome não reconhecido; pesquise ou informe o nome.')+(' '+str(result)[:140] if result else ''))
        if enabled and not getattr(self.app,'_update_installing',False):
            if self.capture_due:
                stamp,expected,tooltip=self.capture_due
                if hwnd!=expected or now-stamp>1.75:
                    self.capture_due=None
                elif not self.busy:
                    self.capture_due=None
                    self.on_capture(hwnd,tooltip)
            if self.hover_enabled.get():
                cursor=win.cursor_state() if hwnd else None
                if self.hover_gate.feed(hwnd,cursor,now,not self.busy and self.capture_due is None):
                    self.on_capture(hwnd,True,automatic=True)
            self.last_keys=keys
        self.start_portal_render()

    def apply_portal_reading(self,reading,origin):
        hwnd,cursor,automatic,generation=origin
        if win.foreground_game()!=hwnd:return
        if automatic and (not self.hover_gate.matches(hwnd,win.cursor_state(),generation)
                          or not HoverGate.near(cursor,win.cursor_state())):return
        if not reading:
            if automatic:self.hover_gate.clear_unknown()
            else:self.status.set('Destino não identificado. Mantenha o cursor sobre o portal até aparecer o nome.')
            return
        # An unknown name is not a success on the first attempt. Verify
        # independent screenshots while the pointer stays in this hover.
        if not reading.key:
            if not automatic or not self.hover_gate.confirm_unknown(reading.name):
                if not automatic:self.status.set('Nome ainda não confirmado. Mantenha o cursor sobre o portal.')
                return
            self.portal_context=origin;self.portal_preview_key=None
            self.hover_gate.mark_success(hwnd,cursor)
            self.status.set('Mapa não registrado: '+reading.name)
            self.show_portal_notice(reading.name,'Mapa não registrado.')
            return
        self.portal_context=origin;self.portal_preview_key=reading.key
        self.hover_gate.mark_success(hwnd,cursor)
        self.show_portal(reading.key)
        # A previous reference request may have failed; a new hover rechecks
        # the image cache and disk even when the selected destination is the same.
        if self.image is None and reading.key in self.base and not self.image_loading and self.preview_job is None:
            self.load_selected()
        if self.selected==reading.key and self.image is not None:
            self.display_portal_preview(reading.key)
        elif reading.key in self.base:
            self.show_portal_notice(reading.name,'Carregando imagem do mapa…')
        else:
            self.show_portal_notice(reading.name,'Mapa sem imagem registrada.')
        self.status.set('Portal: '+reading.name+(' • sem imagem registrada.' if reading.key not in self.base and self.image is None else ''))

    def show_portal(self,key):
        if self.selected==key and not self.reviewing:return
        # Preserve filters and never focus/lift on an automatic lookup.
        self.selected=key
        if self.tree.exists(key):
            self.tree.selection_set(key);self.tree.see(key)
        else:
            self.tree.selection_remove(*self.tree.selection())
        self.load_selected()

    def portal_context_valid(self):
        if not self.portal_context:return False
        hwnd,origin,automatic,generation=self.portal_context
        if win.foreground_game()!=hwnd:return False
        if not automatic:return True
        cursor=win.cursor_state()
        return self.hover_gate.matches(hwnd,cursor,generation) and HoverGate.near(origin,cursor,16)

    def close_portal_preview(self):
        self.portal_preview_key=None;self.portal_context=None
        self.portal_render_pending=None
        self.destroy_portal_popup()

    def destroy_portal_popup(self):
        if self.portal_preview_timer is not None:
            self.window.after_cancel(self.portal_preview_timer);self.portal_preview_timer=None
        if self.portal_preview is not None:
            self.portal_preview.destroy();self.portal_preview=None

    def make_portal_popup(self, image=None, name='', notice=''):
        if not self.floating.get() or not self.portal_context_valid():return
        pos=win.preview_position(self.portal_context[0])
        if not pos:return
        self.destroy_portal_popup()
        x,y,width=pos
        if image is not None:
            img=portal_art.chroma_image(image)
            width,height=img.size
        else:height=92
        popup=self.portal_preview=tk.Toplevel(self.window)
        popup.withdraw();popup.overrideredirect(True)
        bg=portal_art.TRANSPARENT_KEY if image is not None else '#30251d'
        popup.configure(bg=bg)
        popup.geometry(f'{width}x{height}{x:+d}{y:+d}')
        if image is not None:
            popup.photo=ImageTk.PhotoImage(img,master=popup)
            tk.Label(popup,image=popup.photo,bg=bg,borderwidth=0,highlightthickness=0,padx=0,pady=0).pack()
        else:
            tk.Label(popup,text=name,bg=bg,fg='#f3d5a0',font=('Segoe UI',11,'bold'),wraplength=width-18).pack(pady=(9,3))
            tk.Label(popup,text=notice,bg=bg,fg='#ffffff',wraplength=width-18).pack()
        try:
            popup.attributes('-disabled',True)
            if image is not None:popup.attributes('-transparentcolor',portal_art.TRANSPARENT_KEY)
            popup.update_idletasks()
            if not win.prepare_preview(popup.winfo_id()):
                self.destroy_portal_popup();return
            popup.deiconify()
            win.position_preview(popup.winfo_id(),x,y,width,height)
            # A stationary hover keeps its preview until the mouse moves.
            if not self.portal_context[2]:self.portal_preview_timer=self.window.after(6000,self.close_portal_preview)
        except (tk.TclError,OSError,RuntimeError,AttributeError):
            self.destroy_portal_popup()

    def show_portal_notice(self,name,notice):
        self.make_portal_popup(name=name,notice=notice)

    @staticmethod
    def card_key(key,row,width):
        return (key,width,row.get('tier'),row['name'],portal_art.chest_counts(row),portal_art.spot_chips(row))

    def display_portal_preview(self,key):
        if (self.portal_preview_key!=key or self.selected!=key or self.reviewing or self.image is None
                or not self.floating.get() or not self.portal_context_valid()):return
        pos=win.preview_position(self.portal_context[0])
        if not pos:return
        width=pos[2];row=self.records[key];source=self.image
        cache_key=self.card_key(key,row,width)
        cached=self.portal_card_cache.get(cache_key)
        if cached and cached[0]() is source:
            self.make_portal_popup(image=cached[1]);return
        self.portal_render_pending=(self.sequence,key,source,self.portal_context,cache_key,dict(row),width)
        self.start_portal_render()

    def start_portal_render(self):
        if self.portal_render_busy:return
        # At most one pending render per surface, with hovering taking
        # precedence. Both consumers use exactly the same raster renderer.
        for field in ('portal_render_pending','catalog_render_pending'):
            request=getattr(self,field)
            setattr(self,field,None)
            if request is None:continue
            view,key,source,context,cache_key,row,width=request
            if view!=self.sequence or key!=self.selected or self.image is not source or self.reviewing:continue
            if context is not None and (key!=self.portal_preview_key or context!=self.portal_context or not self.portal_context_valid()):continue
            cached=self.portal_card_cache.get(cache_key)
            if cached and cached[0]() is source:
                if context is None:self.draw()
                else:self.make_portal_popup(image=cached[1])
                continue
            self.portal_render_busy=True
            seq=(view,key,source,context,cache_key)
            self.render_active=seq
            def work(seq=seq,key=key,source=source,row=row,width=width,reference=self.image_is_reference):
                try:self.jobs.put(('portal_render',seq,key,portal_art.render_portal_card(source,row,width,reference=reference),None))
                except Exception as exc:self.jobs.put(('portal_render',seq,key,None,str(exc)))
            threading.Thread(target=work,daemon=True).start()
            return

    def on_capture(self,hwnd,tooltip,automatic=False):
        if self.busy:return
        if not tooltip:self.close_portal_preview();self.portal_preview_key=None
        self.busy=True
        if not tooltip:
            self.map_cancel=threading.Event()
        cancel=self.map_cancel
        seq=(self.ocr_generation,self.sequence) if tooltip else (self.ocr_generation,self.sequence,self.map_epoch)
        session=self.ocr_session;records=dict(self.records);cal=self.calibration
        current=self.current_map
        origin=(hwnd,win.cursor_state(),automatic,self.hover_gate.generation) if tooltip else None
        kind='portal_read' if tooltip else 'map_read'
        self.active_capture_kind=kind
        key='hover' if automatic else 'lookup'
        if not automatic:self.status.set('Lendo portal…' if tooltip else 'Aguardando abertura do mapa com N…')
        def work():
            def read(img):
                if session.closed or (not tooltip and cancel.is_set()):raise RuntimeError('Captura cancelada.')
                if getattr(read,'failed',False):raise RuntimeError('OCR do Windows indisponível. Confira o idioma instalado.')
                try:return session.read(img)
                except RuntimeError:
                    if session.closed:raise
                    # Avoid repeatedly launching a failing fallback for every ROI.
                    try:return win.recognize(img)
                    except RuntimeError:
                        read.failed=True;raise
            try:
                if tooltip:
                    image,cursor=win.capture(hwnd,with_cursor=True)
                    result=vision.read_portal_details(image,cursor,records,read,current)
                    result=(result,origin)
                else:
                    image,before=vision.capture_stable_map(lambda:win.capture(hwnd),cancel)
                    if image is None:
                        result=vision.MapReading(None,None,'','Mapa fechado, instável ou captura cancelada. Nada foi salvo.')
                    else:result=vision.read_map(image,records,read,cal,before)
                    if cancel.is_set():result=vision.MapReading(None,None,'','Captura anterior cancelada.')
                self.jobs.put((kind,seq,key,result,None))
            except Exception as exc:self.jobs.put((kind,seq,key,(None,origin) if tooltip else None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def apply_map_reading(self,result):
        if result.image is None:
            self.status.set(result.note);return
        try:
            key=result.key
            if key and self.archive.has(key):
                self.current_map=key
                self.status.set('Mapa já catalogado: '+self.records[key]['name']+' • print original preservado.')
                if not self.reviewing and self.selected!=key:self.show_portal(key)
                return
            if result.confirmed_new:
                newkey=av.name_key(result.suggestion)
                if self.archive.has(newkey):
                    self.current_map=newkey
                    self.status.set('Mapa já catalogado: '+result.suggestion+' • print original preservado.');return
            if self.auto_save.get() and (key or result.confirmed_new):
                row=self.records.get(key,{})
                name=row.get('name',result.suggestion)
                key,created=self.archive.save_first(name,result.image,tier=row.get('tier','?'))
                self.current_map=key
                if not created:
                    self.status.set('Mapa já catalogado; print original preservado.');return
                self.refresh()
                if not self.reviewing:
                    if self.selected==key:self.load_selected()
                    else:self.show_portal(key)
                self.status.set('Novo mapa salvo automaticamente: '+name+' • '+result.note)
            else:
                _,created=self.drafts.add_unique(result.image,self.records[key]['name'] if key else result.suggestion)
                if created:
                    self.refresh();self.status.set(result.note+' • Captura guardada em Revisar pendentes.')
                else:self.status.set('Print equivalente já está nos pendentes; nenhuma duplicata criada.')
        except Exception as exc:self.status.set('Não foi possível salvar a captura: '+str(exc))

    def ocr(self,img,kind):
        if self.busy:return
        self.busy=True;self.active_capture_kind='manual';seq=(self.ocr_generation,self.sequence)
        if kind!='hover':self.status.set('Lendo texto da imagem localmente…')
        session=self.ocr_session
        def work():
            try:
                try:
                    value=vision.screenshot_name(img,self.records,session.read,self.calibration) if kind=='capture' else ''
                    if not value:value=session.read(img)
                except RuntimeError:
                    if session.closed:raise
                    value=win.recognize(img)
                self.jobs.put(('ocr',seq,kind,value,None))
            except Exception as exc:self.jobs.put(('ocr',seq,kind,None,str(exc)))
        threading.Thread(target=work,daemon=True).start()

    def review(self,image,auto_ocr=False):
        if image.width*image.height>av.MAX_PIXELS:
            raise ValueError('Imagem acima de 32 megapixels.')
        if self.pending is not None and not messagebox.askyesno('Captura pendente','Substituir a captura em memória? Prints já salvos não serão removidos.',parent=self.window):
            return
        self.pending=image.convert('RGB');self.capture_name='';self.draft_key=None
        self.show_pending()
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
            image=self.calibration.region(self.pending,'crop') if self.calibration and self.calibration.compatible(self.pending) and not self.draft_key else self.pending
            key=self.archive.update(name,tier=tier,image=image)
            if self.draft_key:self.drafts.remove(self.draft_key)
            self.draft_key=None;self.pending=None;self.reviewing=False;self.clear_filters();self.selected=key;self.refresh();self.tree.see(key);self.load_selected()
            self.status.set('Print salvo localmente. A imagem original foi preservada em PNG.')
        except Exception as exc:messagebox.showerror('Não foi possível salvar',str(exc),parent=self.window)

    def return_catalog(self):
        self.sequence+=1;self.reviewing=False;self.load_selected()

    def discard_capture(self):
        if self.pending is None:return
        if not messagebox.askyesno('Descartar captura?','Descartar o print pendente, sem alterar o mapa salvo?',parent=self.window):return
        if self.draft_key:self.drafts.remove(self.draft_key)
        self.draft_key=None;self.pending=None;self.refresh();self.return_catalog()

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

    def select_regions(self, image):
        """Seleção visual de dois retângulos, convertidos para pixels nativos."""
        w=tk.Toplevel(self.window);w.title('Calibrar área do mapa');w.transient(self.window)
        w.geometry('950x680');w.minsize(700,480)
        frame=ttk.Frame(w,padding=8);frame.pack(fill='both',expand=True)
        tip=tk.StringVar(master=w,value='1/2 — arraste um retângulo apertado somente sobre o NOME do mapa, na faixa abaixo do minimapa.')
        ttk.Label(frame,textvariable=tip,wraplength=900).pack(fill='x')
        cv=tk.Canvas(frame,bg='#212525',width=900,height=540,highlightthickness=0);cv.pack(fill='both',expand=True)
        img=image.copy();img.thumbnail((900,540),Image.Resampling.LANCZOS)
        photo=ImageTk.PhotoImage(img,master=w);cv.create_image(0,0,anchor='nw',image=photo)
        state={'start':None,'rect':None,'box':None,'title':None,'result':None}
        def coords(evt):
            return max(0,min(img.width,evt.x)),max(0,min(img.height,evt.y))
        def begin(evt):
            state['start']=coords(evt)
            if state['rect']:cv.delete(state['rect'])
            x,y=state['start'];state['rect']=cv.create_rectangle(x,y,x,y,outline='#ffd36a',width=3)
        def drag(evt):
            if state['start'] is not None:
                x,y=state['start'];a,b=coords(evt);cv.coords(state['rect'],min(x,a),min(y,b),max(x,a),max(y,b))
        def release(evt):
            drag(evt)
            if state['rect']:
                a,b,c,d=cv.coords(state['rect'])
                state['box']=(a/img.width,b/img.height,c/img.width,d/img.height)
            state['start']=None
        cv.bind('<ButtonPress-1>',begin);cv.bind('<B1-Motion>',drag);cv.bind('<ButtonRelease-1>',release)
        controls=ttk.Frame(frame);controls.pack(fill='x')
        def next_step(skip=False):
            box=(0.,0.,1.,1.) if skip else state['box']
            try:box=Calibration.rectangle(box)
            except (ValueError,TypeError):tip.set('Arraste um retângulo válido dentro da imagem.');return
            if state['title'] is None:
                state['title']=box;state['box']=None
                if state['rect']:cv.delete(state['rect']);state['rect']=None
                tip.set('2/2 — marque a área com o mapa inteiro para salvar sem barras ou use Imagem inteira.')
                ok.configure(text='Concluir');full.configure(state='normal')
            else:
                state['result']=Calibration.make(image.size,state['title'],box);w.destroy()
        ok=ttk.Button(controls,text='Confirmar nome',command=next_step);ok.pack(side='left')
        full=ttk.Button(controls,text='Imagem inteira',command=lambda:next_step(True),state='disabled');full.pack(side='left',padx=6)
        ttk.Button(controls,text='Cancelar',command=w.destroy).pack(side='right')
        w.grab_set();self.window.wait_window(w)
        return state['result']

    def calibrate(self):
        if self.pending is None or self.draft_key:
            self.status.set('Abra o mapa com N, capture/importe um print completo e então calibre.');return
        if not messagebox.askyesno('Calibrar mapa','Confirme que o print pendente mostra o mapa inteiro aberto com a tecla N. O nome deve estar na faixa do canto inferior direito, abaixo do minimapa.',parent=self.window):return
        result=self.select_regions(self.pending)
        if result is None:return
        try:
            result.save(self.root);self.calibration=result
            self.status.set('Calibração opcional salva. O recorte automático do mapa grande continua ativo.')
        except Exception as exc:messagebox.showerror('Avalon',str(exc),parent=self.window)

    def review_draft(self):
        """Independent review queue: preview, name/save one, discard selected."""
        if self.review_window is not None and self.review_window.winfo_exists():
            self.review_window.deiconify();self.review_window.lift();self.review_list_refresh();return
        w=self.review_window=tk.Toplevel(self.window);w.title('Revisar prints de Avalon')
        w.geometry('990x680');w.minsize(670,440);w.transient(self.window)
        frame=ttk.Frame(w,padding=10);frame.pack(fill='both',expand=True)
        heading=ttk.Frame(frame);heading.pack(fill='x')
        total=tk.StringVar(w);ttk.Label(heading,textvariable=total,style='Title.TLabel').pack(side='left')
        ttk.Label(heading,text='Ctrl / Shift: selecionar vários para excluir').pack(side='right')
        body=ttk.Panedwindow(frame,orient='horizontal');body.pack(fill='both',expand=True,pady=8)
        left=ttk.Frame(body);right=ttk.Frame(body,padding=(8,0,0,0));body.add(left,weight=1);body.add(right,weight=3)
        tree=ttk.Treeview(left,columns=('name',),show='headings',selectmode='extended')
        tree.heading('name',text='Print / nome sugerido');tree.column('name',width=265)
        scroll=ttk.Scrollbar(left,command=tree.yview);tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True)
        cv=tk.Canvas(right,bg=self.map_background,borderwidth=0,highlightthickness=0);cv.pack(fill='both',expand=True)
        controls=ttk.Frame(right);controls.pack(fill='x',pady=6)
        ttk.Label(controls,text='Nome do mapa').pack(anchor='w')
        name=tk.StringVar(w);entry=ttk.Combobox(controls,textvariable=name)
        entry.configure(postcommand=lambda:entry.configure(values=[r['name'] for r in self.records.values() if av.name_key(name.get()) in av.name_key(r['name'])][:200]))
        entry.pack(fill='x')
        hint=tk.StringVar(w,value='Selecione um print para conferir a imagem.')
        ttk.Label(right,textvariable=hint,wraplength=620).pack(fill='x')
        state={'key':None,'image':None,'photo':None,'size':None,'known':set()}
        def current_entries():
            values={}
            if self.pending is not None and not self.draft_key:values['memory']=self.capture_name or 'Print importado'
            for key in self.drafts.keys():
                try:values[key]=self.drafts.name(key) or 'Sem nome • '+key[:8]
                except Exception:values[key]='Print indisponível • '+key[:8]
            return values
        def refresh_list():
            entries=current_entries();selected=tree.selection()
            if set(entries)!=state['known']:
                state['known']=set(entries)
                for k in tree.get_children():
                    if k not in entries:tree.delete(k)
                for k,label in entries.items():
                    if tree.exists(k):tree.item(k,values=(label,))
                    else:tree.insert('','end',iid=k,values=(label,))
                remaining=[k for k in selected if tree.exists(k)]
                if remaining:tree.selection_set(*remaining)
                elif entries:tree.selection_set(next(iter(entries)))
            total.set(f'{len(entries)} print(s) para revisar')
        self.review_tree=tree;self.review_name=name;self.review_list_refresh=refresh_list
        def draw(event=None):
            cv.delete('all')
            if state['image'] is None:return
            img=state['image'].copy();img.thumbnail((max(1,cv.winfo_width()),max(1,cv.winfo_height())),Image.Resampling.LANCZOS)
            state['photo']=ImageTk.PhotoImage(img,master=w)
            cv.create_image(cv.winfo_width()//2,cv.winfo_height()//2,anchor='center',image=state['photo'])
        def choose(event=None):
            sel=tree.selection();save.configure(state='normal' if len(sel)==1 else 'disabled')
            delete.configure(state='normal' if sel else 'disabled')
            if len(sel)!=1:
                state.update(key=None,image=None);name.set('');draw();hint.set(f'{len(sel)} selecionados. Escolha um para nomear ou exclua os selecionados.');return
            key=sel[0]
            if state['key']==key:return
            try:
                img,suggestion=(self.pending,self.capture_name) if key=='memory' else self.drafts.load(key)
                state.update(key=key,image=vision.preview_image(img));name.set(suggestion or '');draw()
                hint.set('Confira o nome e salve ou selecione prints para excluir.')
            except Exception as exc:state.update(key=None,image=None);draw();hint.set(str(exc));save.configure(state='disabled')
        def save_one():
            key=state['key']
            if not key:return
            try:
                label=av.valid_name(name.get());map_key=av.name_key(label);known=self.records.get(map_key,{})
                label=known.get('name',label)
                if self.archive.has(map_key) and not messagebox.askyesno('Substituir print?',f'Substituir o print de {label}?',parent=w):return
                image,suggestion=(self.pending,self.capture_name) if key=='memory' else self.drafts.load(key)
                if key=='memory':
                    if self.calibration and self.calibration.compatible(image):image=self.calibration.region(image,'crop')
                    elif (box:=vision.visible_map_bounds(image)):image=image.crop(box)
                saved_key=self.archive.update(label,tier=known.get('tier','?'),image=image)
                if key!='memory':self.drafts.remove(key)
                if key=='memory' or self.draft_key==key:self.pending=None;self.draft_key=None;self.reviewing=False
                state.update(key=None,image=None);name.set('');self.refresh();self.selected=saved_key;self.clear_filters();self.refresh();self.load_selected();refresh_list();choose()
                self.status.set('Print salvo: '+label)
            except Exception as exc:messagebox.showerror('Print não salvo',str(exc),parent=w)
        def discard():
            keys=tree.selection()
            if not keys or not messagebox.askyesno('Excluir prints?',f'Excluir {len(keys)} print(s) pendente(s)? Mapas catalogados não serão removidos.',parent=w):return
            try:
                for key in keys:
                    if key!='memory':self.drafts.remove(key)
                    if key=='memory' or self.draft_key==key:self.pending=None;self.draft_key=None;self.reviewing=False
                state.update(key=None,image=None);name.set('');draw();self.refresh();refresh_list();choose()
                self.status.set(f'{len(keys)} print(s) pendente(s) excluído(s).')
            except Exception as exc:messagebox.showerror('Não foi possível excluir',str(exc),parent=w)
        buttons=ttk.Frame(frame);buttons.pack(fill='x')
        save=ttk.Button(buttons,text='Salvar com este nome',command=save_one,state='disabled');save.pack(side='left')
        delete=ttk.Button(buttons,text='Excluir selecionados',command=discard,state='disabled');delete.pack(side='left',padx=8)
        ttk.Button(buttons,text='Fechar',command=w.destroy).pack(side='right')
        self.review_choose=choose;self.review_save=save_one;self.review_delete=discard
        tree.bind('<<TreeviewSelect>>',choose);tree.bind('<Delete>',lambda e:discard());tree.bind('<Control-a>',lambda e:tree.selection_set(*tree.get_children()))
        cv.bind('<Configure>',draw);entry.bind('<Return>',lambda e:save_one() if state['key'] else None)
        refresh_list();choose()

    def show_pending(self):
        if self.pending is None:
            self.status.set('Não há captura em revisão.');return
        self.sequence+=1;self.image=self.pending;self.image_is_reference=False;self.reviewing=True
        self.title.set('Revisar captura — '+(self.capture_name or 'nome a confirmar'))
        self.detail.set('Confirme a imagem e o nome. Após salvar, ela passará a integrar seu acervo local.')
        self.info.show(heading=self.title.get(),message=self.detail.get())
        self.status.set('Captura pendente. Salve ou volte ao catálogo.')
        self.draw()

    def library_toggle(self):
        if self.library_running:
            self.library_cancel.set();self.library_status.set('Pausando download…');return
        self.library_running=True;self.library_cancel=threading.Event();cancel=self.library_cancel
        self.library_button.configure(text='Pausar biblioteca')
        self.library_status.set('Preparando biblioteca offline…')
        rows=list(self.base.values())
        def progress(i,n,done,failed):
            self.jobs.put(('library_progress',i,n,done,failed))
        def work():
            try:result=av.download_library(rows,self.root,cancel,progress)
            except Exception as exc:result={'available':0,'failed':0,'stopped':str(exc)}
            self.jobs.put(('library_done',0,None,result,None))
        threading.Thread(target=work,daemon=True).start()

    def shutdown(self):
        self.close_original()
        self.map_cancel.set();self.map_epoch+=1
        self.library_cancel.set()
        self.close_portal_preview();self.catalog_render_pending=None
        self.ocr_session.close()
        self.ocr_generation+=1
        if self.window is not None:
            for attr in ('tick_id','preview_job','resize_job','filter_job'):
                ident=getattr(self,attr,None)
                if ident is not None:
                    try:self.window.after_cancel(ident)
                    except tk.TclError:pass
                    setattr(self,attr,None)

    def close_original(self):
        win=self.original_window
        self.original_window=None
        if win is not None and win.winfo_exists():win.destroy()

    def open_original(self):
        if self.image is None:return
        self.close_original()
        source=self.image
        w=self.original_window=tk.Toplevel(self.window)
        w.title('AMA • Imagem original — '+self.title.get())
        w.geometry(f'{min(1000,w.winfo_screenwidth()-100)}x{min(800,w.winfo_screenheight()-120)}')
        w.protocol('WM_DELETE_WINDOW',self.close_original)
        native=tk.BooleanVar(w,value=False)
        frame=ttk.Frame(w,padding=6);frame.pack(fill='both',expand=True)
        controls=ttk.Frame(frame);controls.pack(fill='x')
        ttk.Label(controls,text='Imagem original, sem moldura').pack(side='left')
        canvas=tk.Canvas(frame,bg=self.map_background,highlightthickness=0)
        horizontal=ttk.Scrollbar(frame,orient='horizontal',command=canvas.xview)
        vertical=ttk.Scrollbar(frame,orient='vertical',command=canvas.yview)
        horizontal.pack(side='bottom',fill='x');vertical.pack(side='right',fill='y')
        canvas.configure(xscrollcommand=horizontal.set,yscrollcommand=vertical.set)
        canvas.pack(fill='both',expand=True)
        resize=[None]
        def draw():
            resize[0]=None
            if not w.winfo_exists():return
            size,origin,area=vision.fit_layout(source.size,(max(1,canvas.winfo_width()),max(1,canvas.winfo_height())),native.get())
            canvas.photo=ImageTk.PhotoImage(source if size==source.size else source.resize(size,Image.Resampling.LANCZOS),master=w)
            canvas.delete('all');canvas.create_image(*origin,anchor='nw',image=canvas.photo)
            canvas.configure(scrollregion=(0,0,*area));canvas.xview_moveto(0);canvas.yview_moveto(0)
        def schedule(_event=None):
            if resize[0] is not None:w.after_cancel(resize[0])
            resize[0]=w.after(90,draw)
        def cancel_pending(event):
            if event.widget is w and resize[0] is not None:
                w.after_cancel(resize[0]);resize[0]=None
        ttk.Checkbutton(controls,text='Resolução 1:1',variable=native,command=schedule).pack(side='right')
        canvas.bind('<Configure>',schedule)
        w.bind('<Destroy>',cancel_pending,add='+')
        canvas.bind('<ButtonPress-1>',lambda e:canvas.scan_mark(e.x,e.y))
        canvas.bind('<B1-Motion>',lambda e:canvas.scan_dragto(e.x,e.y,gain=1) if native.get() else None)
        schedule()

    def open_source(self):
        if self.selected in self.base:
            webbrowser.open(av.MAP_URL+self.base[self.selected]['name'].lower()+'.webp')
        else:webbrowser.open(av.DETAIL_SOURCE)
