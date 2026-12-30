import sqlite3
import threading
import queue
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
import tkinter as tk
from tkinter import ttk, messagebox
import re
import historico as h
from filtros import fold

def raw(text):
    v=text.strip().replace(' ','')
    if ',' in v:
        v=v.replace('.','').replace(',','.')
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,4})?',v):
        raise ValueError('Use números sem milhar, por exemplo 1234,50.')
    return int(Decimal(v)*10000)


def fmt(raw_value):
    if raw_value is None:
        return '—'
    s=f'{Decimal(raw_value)/10000:,.4f}'.rstrip('0')
    if s.endswith('.'):s+='00'
    elif len(s.rsplit('.',1)[1])==1:s+='0'
    return s.translate(str.maketrans('.,',',.'))


def entry_value(v):
    return '' if v is None else str(Decimal(v)/10000).replace('.',',')


def bar(parent):
    b=ttk.Frame(parent)
    b.pack(fill='x',pady=4)
    return b


def button(parent,text,cmd):
    ttk.Button(parent,text=text,command=cmd).pack(side='left',padx=(0,5))


def totals(records):
    result=dict(gross=0,tax=0,fee=0,interest=0,other=0,costs=0,cash=0)
    missing=0
    for r in records:
        a=h.amounts(r)
        if a is None:
            missing+=1
        else:
            for k in result:result[k]+=a[k]
    return result,missing


class History:
    def __init__(self,app,api,side):
        self.app,self.api=app,api
        self.tables={};self.byid={};self.details={};self.summaries={}
        self._refresh_busy=False;self._refresh_pending=False;self._refresh_generation=0
        self._refresh_queue=queue.Queue();self._select_after=None
        for kind,page_name,title_text in [('Compra','Histórico','Histórico de compras'),('Venda','Vendas','Vendas e anúncios')]:
            page=app.pages[page_name]=ttk.Frame(app.host,padding=10)
            nav=app.navbuttons[page_name]=ttk.Button(side,text=page_name,style='Nav.TButton',
                command=lambda n=page_name:app.show_page(n))
            nav.pack(fill='x',pady=2,before=app.navbuttons['Configurações'])
            title=bar(page)
            ttk.Label(title,text=title_text,style='Title.TLabel').pack(side='left',padx=(0,18))
            button(title,'Atualizar lista',self.refresh)
            if kind=='Compra':
                button(title,'Preços salvos',self.prices)
                self.pin=ttk.Button(title,text='Guardar preços atuais',command=self.bookmark)
                self.pin.pack(side='left')
            self.summaries[kind]=tk.StringVar(value='Carregando registros…')
            ttk.Label(page,textvariable=self.summaries[kind],wraplength=960,font=(api.UI_FONT,11,'bold')).pack(anchor='w',pady=6)
            row=bar(page)
            button(row,'Registrar '+kind.lower(),lambda k=kind:self.form(k))
            if kind=='Venda':
                button(row,'Novo anúncio',lambda:self.form('Anúncio'))
                button(row,'Registrar venda parcial ou total',self.fill)
            else:
                button(row,'Vender este item',self.resell)
            button(row,'Ajustar valores',self.edit)
            self.details[kind]=tk.StringVar()
            ttk.Label(page,textvariable=self.details[kind],wraplength=950,justify='left',anchor='w',
                      font=(api.UI_FONT,11,'bold')).pack(side='bottom',fill='x',pady=7)
            if kind=='Compra':
                cols=('Data e hora','Item','Qtd.','Preço/un.','Total gasto','Cidade','Qualidade','Taxas','Juros','Extras','Origem','ID')
                widths=(153,235,75,100,125,120,105,95,90,90,320,80)
            else:
                cols=('Data e hora','Item','Qtd.','Preço/un.','Caixa','Cidade','Tipo','Qualidade','Taxas','Juros','Extras','Origem','ID')
                widths=(153,235,75,100,110,120,195,105,95,90,90,320,80)
            tree=app.auto_table(page,cols,widths)
            tree.configure(selectmode='extended')
            tree.filters.numeric.update(set(cols)&{'Total gasto','Caixa','Taxas','Juros','Extras','ID'})
            self.tables[kind]=tree
            tree.bind('<<TreeviewSelect>>',lambda e,k=kind:self.describe(k))
            def select_all(event,t=tree):
                t.selection_set(*t.get_children());return 'break'
            tree.bind('<Control-a>',select_all)
            if kind=='Compra':tree.bind('<Double-1>',lambda e,t=tree:self.prices() if t.identify_row(e.y) else None)
        self.summary=self.summaries['Compra']

    def bookmark(self):
        app=self.app
        if app.running or app.local_running or not getattr(app,'last_prices',None) or getattr(app,'last_cfg',{}).get('servidor')!=app.cfg['servidor']:
            messagebox.showinfo('Preços','Aguarde ou atualize o mercado do servidor selecionado antes de guardar os preços.')
            return
        current,server=app.last_prices,app.cfg['servidor']
        feedback=queue.Queue()
        def work():
            try:
                with self.api.db_session() as db:n=h.bookmark(db,server,current)
                feedback.put((True,f'{n} cotações guardadas. Veja Preços salvos para reutilizá-las.'))
            except Exception as exc:feedback.put((False,str(exc)))
        def poll():
            try:ok,text=feedback.get_nowait()
            except queue.Empty:
                app.after(120,poll)
                return
            self.pin.configure(state='normal',text='Guardar preços atuais')
            (messagebox.showinfo if ok else messagebox.showerror)('Histórico de preços',text)
        self.pin.configure(state='disabled',text='Guardando preços…')
        threading.Thread(target=work,daemon=True).start()
        app.after(120,poll)

    def item(self,uid):
        return self.api.display_name(uid,self.app.names)

    def selected(self):
        kind='Venda' if self.app.auto_page=='Vendas' else 'Compra'
        return [self.byid[i] for i in self.tables[kind].selection() if i in self.byid]

    def one(self):
        r=self.selected()
        if len(r)==1:return r[0]
        messagebox.showinfo('Histórico','Selecione uma única operação.')

    def resell(self):
        r=self.one()
        if r:self.form('Venda',seed=r)

    def edit(self):
        r=self.one()
        if r:self.form(r['kind'],seed=r,edit=True)

    def fill(self):
        r=self.one()
        if not r:return
        if r['kind']!='Anúncio' or not r['remaining']:
            messagebox.showinfo('Venda','Selecione um anúncio com saldo disponível.')
            return
        self.form('Venda',seed=r,fill=True)

    def refresh(self):
        self._refresh_generation+=1
        self._refresh_pending=True
        self._start_refresh()

    def _start_refresh(self):
        if self._refresh_busy or not self._refresh_pending:return
        self._refresh_pending=False;self._refresh_busy=True
        gen=self._refresh_generation;server=self.app.cfg['servidor'];names=self.app.names
        api=self.api
        def work():
            try:
                with api.db_session() as db:data=h.rows(db,server)
                spent=income=0;missing={'Compra':0,'Venda':0};tables={'Compra':[],'Venda':[]};quantities=0
                for r in data:
                    kind='Compra' if r['kind']=='Compra' else 'Venda'
                    a=h.amounts(r);cash=a['cash'] if a else None
                    if kind=='Compra':quantities+=r['qty']
                    if cash is None:missing[kind]+=1
                    elif kind=='Compra':spent-=cash
                    else:income+=cash
                    label=r['method']
                    if r['kind']=='Anúncio':label=f"Anúncio • restam {r['remaining']}" if r['remaining'] else 'Anúncio concluído'
                    if r['parent']:label=f"Venda do anúncio #{r['parent']}"
                    cells=(datetime.fromtimestamp(r['seen']).strftime('%d/%m/%Y %H:%M:%S'),
                        api.display_name(r['uid'],names),api.money(r['qty']),fmt(r['raw']),
                        fmt(-cash if kind=='Compra' and cash is not None else cash),
                        api.CITY_LABEL.get(r['city'],r['city']),label,api.QUALITY_LABELS.get(r['quality']),
                        fmt(a['tax']+a['fee'] if a else None),fmt(a['interest'] if a else None),
                        fmt(r['other']),r['origin'],r['id'])
                    if kind=='Compra':cells=cells[:6]+cells[7:]
                    tables[kind].append((str(r['id']),cells,('odd' if r['id']%2 else 'even',)))
                summary={'Compra':f'{server.upper()} • {len(tables["Compra"])} compras • {api.money(quantities)} unidades • Gasto registrado: {fmt(spent)} pratas',
                         'Venda':f'{server.upper()} • {len(tables["Venda"])} registros • Movimento líquido: {fmt(income)} pratas'}
                for k in summary:
                    if missing[k]:summary[k]+=f' • Parcial: {missing[k]} sem preço identificado.'
                self._refresh_queue.put((gen,server,data,tables,summary,None))
            except Exception as exc:self._refresh_queue.put((gen,server,[],{},'',str(exc)))
        self.app.start_local_ui_job(work)
        self.app.after(60,self._poll_refresh)

    def _poll_refresh(self):
        try:gen,server,data,tables,summary,error=self._refresh_queue.get_nowait()
        except queue.Empty:self.app.after(60,self._poll_refresh);return
        if gen!=self._refresh_generation or server!=self.app.cfg['servidor'] or error:
            self._refresh_busy=False
            if error and gen==self._refresh_generation:
                for var in self.summaries.values():var.set('Histórico temporariamente indisponível: '+error)
            self._start_refresh();return
        selected={kind:t.selection() for kind,t in self.tables.items()}
        self.byid={str(r['id']):r for r in data}
        for tree in self.tables.values():tree.begin_batch();tree.clear_rows()
        rows=[(kind,*row) for kind,entries in tables.items() for row in entries]
        def paint(pos=0):
            # Large histories are inserted in chunks, so scrolling and closing
            # the window still work while the remaining records are loaded.
            for kind,ident,cells,tags in rows[pos:pos+150]:
                self.tables[kind].insert('','end',iid=ident,values=cells,tags=tags)
            if pos+150<len(rows):
                self.app.after(1,lambda:paint(pos+150));return
            for kind,tree in self.tables.items():
                tree.end_batch()
                available=set(tree.get_children())
                if self._select_after and self._select_after[0]==kind and self._select_after[1] in available:
                    ident=self._select_after[1];tree.selection_set(ident);tree.see(ident);self._select_after=None
                else:tree.selection_set(*[i for i in selected[kind] if i in available])
                self.describe(kind)
            for k,var in self.summaries.items():var.set(summary[k])
            self._refresh_busy=False;self._start_refresh()
        paint()

    def describe(self,kind):
        selected=[self.byid[i] for i in self.tables[kind].selection() if i in self.byid]
        if not selected:
            self.details[kind].set('Selecione compras com Ctrl ou Shift para somar. Ctrl+A seleciona todas as linhas visíveis.' if kind=='Compra' else 'Selecione uma ou mais operações para somar.')
            return
        a,missing=totals(selected)
        text=f"{len(selected)} selecionada(s) • {self.api.money(sum(r['qty'] for r in selected))} un.   •   Bruto {fmt(a['gross'])}   •   Imposto {fmt(a['tax'])}   •   Ordem {fmt(a['fee'])}   •   Juros {fmt(a['interest'])}   •   Extras {fmt(a['other'])}"
        text+='\n'+('Total gasto '+fmt(-a['cash']) if kind=='Compra' else 'Movimento líquido '+fmt(a['cash']))
        if missing:text+=f' • Parcial, {missing} sem preço. Use Ajustar valores.'
        if len(selected)==1:
            r=selected[0]
            text+=f"  •  {r['uid']}  •  Imposto {r['tax']:g}%  |  Ordem {r['fee']:g}%  |  Juros {r['interest']:g}%"
            if r['kind']=='Anúncio':
                paid=sum(a2['cash'] for v in self.byid.values() if v['parent']==r['id'] and (a2:=h.amounts(v)) is not None)
                text+=f"\nLíquido acumulado do anúncio com vendas e custos: {fmt(paid+a['cash'])}"
        self.details[kind].set(text)

    def form(self,kind,seed=None,edit=False,fill=False):
        s=seed or {}
        cfg=self.app.cfg
        server=cfg['servidor']
        if s.get('server',server)!=server:return
        win=tk.Toplevel(self.app)
        win.title(('Ajustar ' if edit else 'Registrar ')+kind.lower())
        win.transient(self.app)
        pane=ttk.Frame(win,padding=14)
        pane.pack(fill='both',expand=True)
        vals={}
        def field(key,label,value,choices=None,locked=False):
            i=len(vals)
            ttk.Label(pane,text=label).grid(row=i,column=0,sticky='w',padx=4,pady=3)
            v=vals[key]=tk.StringVar(win,str(value))
            w=ttk.Combobox(pane,values=choices,textvariable=v,width=36,state='readonly') if choices else ttk.Entry(pane,textvariable=v,width=39)
            if locked:w.configure(state='disabled')
            w.grid(row=i,column=1,sticky='ew',pady=3)
            return w
        cities={self.api.CITY_LABEL.get(c,c):c for c in self.api.CITIES}
        qualities=self.api.QUALITY_LABELS
        locked=edit or fill
        uid=s.get('uid','')
        ids=set(self.app.names)|{r['uid'] for r in self.app.rows}|{r['uid'] for r in self.byid.values()}
        options={self.item(u)+' • '+u:u for u in sorted(ids) if u}
        item=field('uid','Item ou código',self.item(uid)+' • '+uid if uid else '', [' '],locked)
        if uid:options[vals['uid'].get()]=uid
        if not locked:
            def suggest():
                q=fold(vals['uid'].get())
                item.configure(values=[name for name in options if q in fold(name)][:180])
            item.configure(state='normal',postcommand=suggest)
        field('quality','Qualidade',qualities[s.get('quality',1)],list(qualities.values()),locked)
        c=s.get('city') or self.api.CITIES[0]
        field('city','Cidade',self.api.CITY_LABEL.get(c,c),list(cities),locked)
        field('qty','Quantidade',s.get('remaining') if fill else s.get('qty') or 1)
        field('price','Prata por unidade',entry_value(s.get('raw')) if locked or 'id' not in s else '')
        tax=cfg['imposto_premium' if cfg['premium'] else 'imposto_sem_premium']
        field('tax','Imposto (%)',s['tax'] if edit else tax if kind=='Venda' else 0,locked=kind=='Anúncio')
        field('fee','Taxa da ordem (%)',s['fee'] if edit else cfg['taxa_ordem'] if kind=='Anúncio' else 0,locked=fill or bool(s.get('parent') and edit))
        field('interest','Juros do lote (%)',s['interest'] if edit else 0)
        field('other','Outros custos (prata)',entry_value(s['other']) if edit else 0)
        field('date','Data e hora local',datetime.fromtimestamp(s['seen'] if edit else time.time()).strftime('%d/%m/%Y %H:%M:%S'),locked=edit)
        def read():
            d={k:v.get().strip() for k,v in vals.items()}
            u=options.get(d['uid'],d['uid'].upper())
            q=next(k for k,v in qualities.items() if v==d['quality'])
            if not re.fullmatch(r'[A-Z0-9_]+(?:@[1-4])?',u):raise ValueError('Digite o código ou escolha um item na lista.')
            return dict(server=server,kind=kind,uid=u,quality=q,city=cities[d['city']],qty=int(d['qty']),
                        raw=raw(d['price']),tax=raw(d['tax'])/10000,fee=raw(d['fee'])/10000,
                        interest=raw(d['interest'])/10000,other=raw(d['other']),
                        method=s['method'] if edit else 'Ordem' if fill or kind=='Anúncio' else 'Direta',
                        parent=s['id'] if fill else s.get('parent') if edit else None,
                        edit=s['id'] if edit else None,seen=s['seen'] if edit else datetime.strptime(d['date'],'%d/%m/%Y %H:%M:%S').timestamp())
        preview=tk.StringVar()
        def calc(*_):
            try:
                a=h.amounts(read())
                preview.set(f"Bruto {fmt(a['gross'])}  •  Custos {fmt(a['costs'])}  •  Caixa {fmt(a['cash'])}")
            except (ValueError,InvalidOperation,OverflowError,KeyError,StopIteration,OSError):
                preview.set('Digite parte do nome e abra a lista. Use vírgula nos decimais.')
        for v in vals.values():v.trace_add('write',calc)
        calc()
        ttk.Label(pane,textvariable=preview,wraplength=475).grid(row=12,columnspan=2,pady=6)
        def save():
            try:
                data=read()
                with self.api.db_session() as db:ident=h.save_trade(db,**data)
            except (ValueError,OverflowError,InvalidOperation,sqlite3.Error,OSError,KeyError,StopIteration) as e:
                messagebox.showerror('Confira os dados',str(e),parent=win)
                return
            win.destroy()
            self.app.auto_trade_signature=None
            self._select_after=('Compra' if kind=='Compra' else 'Venda',str(ident))
            self.app.show_page('Histórico' if kind=='Compra' else 'Vendas')
            tree=self.tables['Compra' if kind=='Compra' else 'Venda']
            if str(ident) in tree.get_children():
                tree.selection_set(str(ident))
                tree.see(str(ident))
        ttk.Button(pane,text='Salvar operação',command=save).grid(row=13,column=1,sticky='e')
        ttk.Button(pane,text='Cancelar',command=win.destroy).grid(row=13,column=0,sticky='w')
        win.grab_set()

    def prices(self,seed=None):
        s=seed or next(iter(self.selected()),{})
        cfg=self.app.cfg
        server=cfg['servidor']
        win=tk.Toplevel(self.app)
        win.title('Preços salvos • '+server.upper())
        win.geometry('960x615')
        win.transient(self.app)
        page=ttk.Frame(win,padding=12)
        page.pack(fill='both',expand=True)
        row=bar(page)
        uid=s.get('uid')
        names={self.item(uid)+' • '+uid:uid} if uid else {}
        names_folded={label:fold(label) for label in names}
        results=queue.Queue()
        api=self.api;display_names=self.app.names
        def load_items():
            try:
                with api.db_session() as db:
                    ids={r[0] for r in db.execute('SELECT DISTINCT uid FROM ama_prices WHERE server=? UNION SELECT DISTINCT uid FROM ama_capture_history WHERE server=?',(server,server))}
                if uid:ids.add(uid)
                found={api.display_name(u,display_names)+' • '+u:u for u in sorted(ids)}
                results.put(('names',found,{label:fold(label) for label in found},None))
            except Exception as ex:results.put(('names',{}, {},str(ex)))
        self.app.start_local_ui_job(load_items)
        item=tk.StringVar(value=self.item(uid)+' • '+uid if uid else '')
        q=tk.StringVar(value=self.api.QUALITY_LABELS[s.get('quality',1)])
        ttk.Label(row,text='Item').pack(side='left')
        select=ttk.Combobox(row,width=42,textvariable=item)
        def search():
            term=fold(item.get())
            select.configure(values=[label for label,f in names_folded.items() if term in f][:250])
        select.configure(postcommand=search)
        select.pack(side='left',padx=6)
        quality=ttk.Combobox(row,width=14,textvariable=q,values=list(self.api.QUALITY_LABELS.values()),state='readonly')
        quality.pack(side='left')
        info=tk.StringVar()
        ttk.Label(page,textvariable=info).pack(anchor='w')
        footer=ttk.Frame(page)
        footer.pack(side='bottom',fill='x')
        tree=self.app.auto_table(page,('Data local','Cidade','Lado','Preço/un.','Origem'),(170,145,172,120,235))
        lines={}
        state={'offset':0,'key':None,'gen':0,'active':False,'pending':None}
        result=tk.StringVar()
        def show(offset=0):
            key=(names.get(item.get(),item.get().upper()),next(i for i,v in self.api.QUALITY_LABELS.items() if v==q.get()))
            if state['key']!=key:
                offset=0
                tree.filters.reset()
                tree.update_titles()
                for x in (buy,sell):x.set('')
                result.set('')
            state.update(offset=offset,key=key,gen=state['gen']+1)
            state['pending']=(state['gen'],key,offset)
            lines.clear();tree.clear_rows()
            prev.configure(state='disabled');nxt.configure(state='disabled')
            info.set('Consultando cotações salvas…')
            start_quotes()
        def start_quotes():
            if state['active'] or state['pending'] is None:return
            gen,key,offset=state['pending'];state['pending']=None;state['active']=True
            def work():
                try:
                    with api.db_session() as db:values=h.quotes(db,server,*key,offset)
                    results.put(('quotes',gen,values,None))
                except Exception as ex:results.put(('quotes',gen,[],str(ex)))
            self.app.start_local_ui_job(work)
        def apply_quotes(values):
            key=state['key'];offset=state['offset']
            lines.clear();tree.clear_rows()
            types={'sell_price_min':'Oferta de venda','buy_price_max':'Ordem de compra','history':'Média histórica'}
            for i,(city,field,price,ts,source) in enumerate(values[:300]):
                iid=tree.insert('','end',values=(datetime.fromtimestamp(ts).strftime('%d/%m/%Y %H:%M:%S'),
                    self.api.CITY_LABEL.get(city,city),types.get(field,field),fmt(round(price*10000)),source or 'Arquivo'),
                    tags=('odd' if i%2 else 'even',))
                lines[iid]=round(price*10000)
            info.set(f"Página {offset//300+1} • {key[0]} • {q.get()} • Apenas referência, sem garantia de estoque." if lines
                     else 'Digite parte do nome, abra a lista e escolha um item com cotações salvas nesta qualidade.')
            prev.configure(state='normal' if offset else 'disabled')
            nxt.configure(state='normal' if len(values)>300 else 'disabled')
        def poll_quotes():
            for _ in range(4):
                try:kind,first,second,error=results.get_nowait()
                except queue.Empty:break
                if kind=='names':
                    if not error:names.update(first);names_folded.update(second)
                    elif not state['active']:info.set('Lista de itens indisponível: '+error[:120])
                else:
                    state['active']=False
                    if first==state['gen']:
                        if error:info.set('Consulta indisponível: '+error[:120])
                        else:apply_quotes(second)
                    start_quotes()
            if win.winfo_exists():state['poll']=win.after(100,poll_quotes)
        button(row,'Consultar',show)
        prev=ttk.Button(row,text='Anterior',command=lambda:show(max(0,state['offset']-300)))
        nxt=ttk.Button(row,text='Próxima',command=lambda:show(state['offset']+300))
        for b in (prev,nxt):b.pack(side='left',padx=3)
        for w in (select,quality):w.bind('<<ComboboxSelected>>',lambda e:show())
        select.bind('<Return>',lambda e:show())
        def use(var):
            chosen=tree.selection()
            if len(chosen)==1:var.set(entry_value(lines[chosen[0]]))
            else:result.set('Selecione uma cotação na tabela.')
        tools=bar(footer)
        button(tools,'Usar como compra',lambda:use(buy))
        button(tools,'Usar como venda',lambda:use(sell))
        ttk.Label(tools,text='Simulação independente do mercado atual').pack(side='left',padx=8)
        fields=bar(footer)
        def box(label,default):
            v=tk.StringVar(value=default)
            ttk.Label(fields,text=label).pack(side='left')
            ttk.Entry(fields,textvariable=v,width=11).pack(side='left',padx=(4,10))
            return v
        buy=box('Compra/un.','')
        sell=box('Venda/un.','')
        qty=box('Qtd.',str(s.get('qty') or 1))
        method=tk.StringVar(value='Direta')
        ttk.Combobox(fields,textvariable=method,values=['Direta','Ordem'],width=10,state='readonly').pack(side='left')
        def simulate():
            try:
                n=int(qty.get())
                b,p=raw(buy.get()),raw(sell.get())
                if min(n,b,p)<=0:raise ValueError()
                uid,level=state['key']
                if item.get() not in names or names[item.get()]!=uid or self.api.QUALITY_LABELS[level]!=q.get():
                    raise ValueError()
                tax=cfg['imposto_premium' if cfg['premium'] else 'imposto_sem_premium']
                fee=cfg['taxa_ordem'] if method.get()=='Ordem' else 0
                net=h.amounts(dict(raw=p,qty=n,kind='Venda',tax=tax,fee=fee,interest=0,other=0))['cash']
                cost=n*(b+round(cfg['transporte_un']*10000))
                w=h.WEIGHTS.get(uid)
                cargo=f'{self.api.money(n*w,3)} kg' if w else 'Peso desconhecido'
                if cfg.get('carga_kg') and w:
                    per=int(Decimal(str(cfg['carga_kg']))//Decimal(str(w)))
                    cargo+=' • '+(f'{(n+per-1)//per} viagem(ns)' if per else 'Não cabe na carga')
                result.set(f'Custo com transporte {fmt(cost)} • Venda líquida {fmt(net)} • Lucro {fmt(net-cost)} • {cargo}')
            except (ValueError,InvalidOperation,OverflowError,TypeError):
                result.set('Consulte um item e informe preços e quantidade positivos.')
        button(fields,'Calcular',simulate)
        ttk.Label(footer,textvariable=result,wraplength=895,font=(self.api.UI_FONT,11,'bold')).pack(anchor='w')
        show()
        if uid and s.get('raw'): (buy if s.get('kind')=='Compra' else sell).set(entry_value(s['raw']))
        state['poll']=win.after(100,poll_quotes)
        def close_prices():
            if state.get('poll'):win.after_cancel(state['poll'])
            win.destroy()
        win.protocol('WM_DELETE_WINDOW',close_prices)
