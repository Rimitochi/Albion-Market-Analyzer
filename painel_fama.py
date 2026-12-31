"""Painel independente do mercado; rede em thread, estado e Tk na thread principal."""
from datetime import datetime
import queue
import threading
import time
from uuid import uuid4
import tkinter as tk
from tkinter import ttk, messagebox

import fama as fm
import avalon_windows as win
import fama_tela as screen


def number(value):
    return "—" if value is None else f"{value:,}".replace(",", ".")


def elapsed(seconds):
    h, rem = divmod(int(max(0, seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def date(value):
    return datetime.fromtimestamp(value).strftime("%d/%m/%Y %H:%M:%S") if value is not None else "não informado"


class FamePanel:
    def __init__(self, app, side, root):
        self.app = app
        self.root = root
        self.window = None
        self.active = None
        self.displayed = None
        self.busy = False
        self.closed = False
        self.tick_id = None
        self.next_due = 0.0
        self.earliest = 0.0
        self.results = queue.Queue()
        self.api = fm.ProfileAPI()
        self.monitor=None;self.screen_id=None;self.screen_seen=set();self.screen_test_until=0.;self.screen_pending=[]
        self.button = ttk.Button(side, text="Fama • sessões", style="Nav.TButton", command=self.open)
        self.button.pack(fill="x", pady=2, before=app.catnav)

    def open(self):
        if self.window is not None:
            self.window.deiconify()
            self.window.lift()
            self.render_history()
            return
        try:
            self.store = fm.FameStore(self.root)
        except Exception as exc:
            messagebox.showerror("Fama", f"Não foi possível abrir o histórico: {exc}", parent=self.app)
            return
        w = self.window = tk.Toplevel(self.app)
        w.title("AMA • Acompanhamento de fama")
        w.geometry("990x760")
        w.minsize(740, 530)
        w.protocol("WM_DELETE_WINDOW", w.withdraw)
        frame = ttk.Frame(w, padding=12)
        frame.pack(fill="both", expand=True)
        title = ttk.Frame(frame)
        title.pack(fill="x")
        ttk.Label(title, text="Acompanhamento de fama", style="Title.TLabel").pack(side="left")
        pin = tk.BooleanVar(w, value=False)
        ttk.Checkbutton(title, text="Fixar janela", variable=pin,
                        command=lambda: w.attributes("-topmost", pin.get())).pack(side="right")
        self.notebook = ttk.Notebook(frame)
        self.notebook.pack(fill="both", expand=True, pady=(8, 0))
        self.session_page = ttk.Frame(self.notebook, padding=10)
        self.history_page = ttk.Frame(self.notebook, padding=10)
        self.readings_page = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.session_page, text="Sessão")
        self.notebook.add(self.history_page, text="Histórico")
        self.notebook.add(self.readings_page,text="Leituras da tela")
        self.status = tk.StringVar(w, value="Inicie uma sessão. No modo Tela, o personagem é opcional.")
        self.session_ui()
        self.history_ui()
        self.readings_ui()
        self.notebook.bind("<<NotebookTabChanged>>", self.tab_changed)
        ttk.Label(frame, textvariable=self.status, wraplength=700, justify="left").pack(fill="x", pady=(5, 0))
        self.render_history()
        self.render_readings()
        if self.history_rows:
            recent=next(iter(self.history_rows.values()))
            if recent.get("name")!="Sessão local":self.name.set(recent.get("name",""))
        self.render()
        self.tick()

    def session_ui(self):
        p = self.session_page
        w = self.window
        self.name = tk.StringVar(w)
        default = self.app.cfg.get("servidor", "west")
        self.region = tk.StringVar(w, value=fm.SERVERS.get(default, fm.SERVERS["west"])[0])
        self.metric = tk.StringVar(w, value=fm.METRICS["pve"])
        self.activity = tk.StringVar(w, value="Avalon")
        self.mode = tk.StringVar(w, value="Tela (ao vivo)" if win.IS_WINDOWS else "API pública")
        self.manual_metric=tk.StringVar(w,value=fm.METRICS["pve"])
        self.fallback=tk.StringVar(w,value=fm.METRICS["pve"])
        self.fields = []
        row = ttk.Frame(p)
        row.pack(fill="x")
        def field(parent, label, var, values=None, width=16):
            f = ttk.Frame(parent)
            f.pack(side="left", padx=(0, 8), fill="x", expand=True)
            ttk.Label(f, text=label).pack(anchor="w")
            widget = (ttk.Entry(f, textvariable=var, width=width) if values is None else
                      ttk.Combobox(f, textvariable=var, values=values, width=width, state="readonly"))
            widget.pack(fill="x")
            self.fields.append((widget, "normal" if values is None else "readonly"))
            return widget
        field(row, "Personagem (obrigatório na API)", self.name, width=24)
        field(row, "Servidor", self.region, [v[0] for v in fm.SERVERS.values()], 12)
        field(row, "Medir fama de", self.metric, list(fm.METRICS.values()), 20)
        row2 = ttk.Frame(p)
        row2.pack(fill="x", pady=(6, 4))
        field(row2, "Atividade (rótulo para o histórico)", self.activity, width=22)
        field(row2, "Fonte", self.mode, (["API pública", "Tela (ao vivo)", "Manual"] if win.IS_WINDOWS else ["API pública", "Manual"]), 20)
        self.start_button = ttk.Button(row2, text="Iniciar sessão", command=self.start)
        self.start_button.pack(side="left", anchor="s", padx=(0, 4))
        self.end_button = ttk.Button(row2, text="Encerrar", command=self.end)
        self.end_button.pack(side="left", anchor="s")
        self.mode.trace_add("write", lambda *_: self.controls())
        ttk.Label(p, text="Tela: lê o número principal ao lado do ícone vermelho de fama, sem somar os bônus. Duas leituras precisam concordar. "
                         "Escolha Combate ou Coleta conforme sua atividade. API: separa categorias pelos totais do perfil, mas pode atrasar.",
                  wraplength=850, justify="left").pack(anchor="w", pady=4)
        line=ttk.Frame(p);line.pack(fill="x",pady=4)
        ttk.Label(line,text="Atividade atual para ícone de fama (modo Tela):").pack(side="left")
        self.fallback_box=ttk.Combobox(line,textvariable=self.fallback,state="readonly",
            values=["Não classificar",fm.METRICS["pve"],fm.METRICS["gathering"]],width=24)
        self.fallback_box.pack(side="left",padx=6)
        self.fallback.trace_add("write",lambda *_:self.change_activity())
        self.screen_test_button=ttk.Button(line,text="Testar leitura (15 s)",command=self.test_screen)
        if win.IS_WINDOWS:self.screen_test_button.pack(side="left",padx=4)
        self.screen_debug=tk.StringVar(w,value="")
        self.screen_diag=tk.StringVar(w,value="")
        ttk.Label(p,textvariable=self.screen_debug,wraplength=850,justify="left").pack(anchor="w")
        ttk.Label(p,textvariable=self.screen_diag,wraplength=850,justify="left").pack(anchor="w")
        overview=ttk.Frame(p);overview.pack(fill="x",pady=(4,2))
        self.category_gains={};self.category_rates={}
        for i,key in enumerate(("pve","gathering")):
            card=ttk.LabelFrame(overview,text=fm.METRICS[key],padding=8);card.grid(row=0,column=i,sticky="nsew",padx=3)
            overview.columnconfigure(i,weight=1)
            self.category_gains[key]=tk.StringVar(w,value="—");self.category_rates[key]=tk.StringVar(w,value="— / h")
            ttk.Label(card,textvariable=self.category_gains[key],style="Title.TLabel").pack(anchor="w")
            ttk.Label(card,textvariable=self.category_rates[key]).pack(anchor="w")
        cards = ttk.Frame(p)
        cards.pack(fill="x", pady=(8, 6))
        self.metric_heading = tk.StringVar(w, value="Fama da sessão")
        self.gain_var, self.rate_var, self.clock_var = [tk.StringVar(w, value="—") for _ in range(3)]
        for i, (label, var) in enumerate(((self.metric_heading, self.gain_var),
                                          ("Fama/hora", self.rate_var), ("Tempo de sessão", self.clock_var))):
            card = ttk.LabelFrame(cards, padding=(10, 8))
            card.grid(row=0, column=i, sticky="nsew", padx=(0, 4))
            cards.columnconfigure(i, weight=1)
            if isinstance(label, tk.StringVar):
                ttk.Label(card, textvariable=label).pack(anchor="w")
            else:
                ttk.Label(card, text=label).pack(anchor="w")
            ttk.Label(card, textvariable=var, style="Title.TLabel").pack(anchor="w")
        bar = ttk.Frame(p)
        bar.pack(fill="x", pady=(2, 4))
        self.refresh_button = ttk.Button(bar, text="Consultar API agora", command=self.refresh_now)
        self.refresh_button.pack(side="left", padx=(0, 8))
        self.manual_box=ttk.Combobox(bar,textvariable=self.manual_metric,values=list(fm.METRICS.values()),width=20,state="readonly")
        self.manual_box.pack(side="left",padx=(0,4))
        self.amount = tk.StringVar(w)
        self.amount_entry = ttk.Entry(bar, textvariable=self.amount, width=15)
        self.amount_entry.pack(side="left")
        self.amount_entry.bind("<Return>", lambda e: self.add())
        self.add_button = ttk.Button(bar, text="Somar fama recebida", command=self.add)
        self.add_button.pack(side="left", padx=4)
        self.freshness = tk.StringVar(w, value="")
        ttk.Label(p, textvariable=self.freshness, wraplength=680, justify="left").pack(fill="x", pady=(0, 3))
        self.breakdown = ttk.Treeview(p, columns=("category", "gain", "total"), show="headings", height=7)
        for col, heading, width in (("category", "Categoria", 235), ("gain", "Fama ganha", 140),
                                    ("total", "Total do perfil / lançamento", 205)):
            self.breakdown.heading(col, text=heading)
            self.breakdown.column(col, width=width, minwidth=90, anchor="w" if col == "category" else "e")
        self.breakdown.pack(fill="both", expand=True)
        for key, label in fm.METRICS.items():
            self.breakdown.insert("", "end", iid=key, values=(label, "—", "—"))
        ttk.Label(p, text="Avalon é parte do PvE total; os valores não são somados entre si. "
                         "— = sem dados. Fama/h após 1 minuto. Fechar esta janela mantém a sessão ativa; fechar o AMA encerra.",
                  wraplength=680, justify="left").pack(fill="x", pady=4)

    def tab_changed(self,event=None):
        selected=self.notebook.select()
        if selected==str(self.history_page):self.render_history()
        elif selected==str(self.readings_page):self.render_readings()

    def readings_ui(self):
        p=self.readings_page
        ttk.Label(p,text="Últimas 200 leituras confirmadas da sessão. Confira os valores individuais e retire os lançamentos incorretos.",wraplength=800).pack(fill="x",pady=(0,6))
        frame=ttk.Frame(p);frame.pack(fill="both",expand=True)
        cols=("time","category","amount","state","raw")
        self.readings_tree=ttk.Treeview(frame,columns=cols,show="headings",selectmode="browse")
        for key,label,width in zip(cols,("Horário","Categoria","Fama","Estado","OCR (duas ou três leituras)"),(85,140,100,90,420)):
            self.readings_tree.heading(key,text=label)
            self.readings_tree.column(key,width=width,minwidth=65,anchor="e" if key=="amount" else "w")
        sy=ttk.Scrollbar(frame,orient="vertical",command=self.readings_tree.yview)
        self.readings_tree.configure(yscrollcommand=sy.set)
        self.readings_tree.pack(side="left",fill="both",expand=True);sy.pack(side="right",fill="y")
        self.readings_note=tk.StringVar(self.window,value="Sem leituras.")
        ttk.Label(p,textvariable=self.readings_note,wraplength=800).pack(fill="x",pady=4)
        self.undo_button=ttk.Button(p,text="Retirar lançamento selecionado",command=self.undo_reading,state="disabled")
        self.undo_button.pack(anchor="w")
        self.readings_tree.bind("<<TreeviewSelect>>",lambda e:self.reading_controls())
        self.reading_source=None

    def render_readings(self):
        if not hasattr(self,"readings_tree"):return
        source=self.reading_source if self.reading_source and not self.active else self.displayed
        rows=source.get("screen_log",[]) if source and source.get("mode")=="ocr" else []
        sig=(source["id"] if source else None,tuple((r["id"],r.get("undone",False)) for r in rows))
        if sig!=getattr(self,"_readings_signature",None):
            sel=self.readings_tree.selection()
            self.readings_tree.delete(*self.readings_tree.get_children())
            for r in reversed(rows):
                self.readings_tree.insert("","end",iid=str(r["id"]),values=(datetime.fromtimestamp(r["stamp"]).strftime("%H:%M:%S"),fm.METRICS[r["metric"]],number(r["amount"]),"Retirado" if r.get("undone") else "Confirmado",r["raw"]))
            if sel and self.readings_tree.exists(sel[0]):self.readings_tree.selection_set(sel[0])
            self._readings_signature=sig
        self.readings_note.set(f"{len(rows)} lançamento(s) recentes • leituras divergentes não somadas." if rows else "Nenhuma leitura individual nesta sessão. Sessões antigas não têm este detalhamento.")
        self.reading_controls()

    def reading_controls(self):
        sel=self.readings_tree.selection()
        rows=self.active.get("screen_log",[]) if self.active and self.active["mode"]=="ocr" else []
        self.undo_button.configure(state="normal" if sel and any(str(r["id"])==sel[0] and not r.get("undone") for r in rows) else "disabled")

    def undo_reading(self):
        sel=self.readings_tree.selection()
        if not sel or not self.active or self.active["mode"]!="ocr":return
        try:
            if not messagebox.askyesno("Corrigir fama","Retirar somente esta leitura da sessão? O registro ficará marcado como retirado.",parent=self.window):return
            self.persist(fm.undo_screen_event(self.active,int(sel[0])),live=True)
            self.status.set("Lançamento retirado; total corrigido.")
        except Exception as exc:self.status.set("Não foi possível corrigir: "+str(exc)[:180])

    def open_history_readings(self):
        sel=self.history_tree.selection()
        if not sel:return
        if self.active:
            self.status.set("Encerre a sessão atual antes de examinar as leituras de outra sessão.");return
        self.reading_source=self.history_rows.get(sel[0])
        self.notebook.select(self.readings_page)
        self.render_readings()

    def history_ui(self):
        p = self.history_page
        bar = ttk.Frame(p)
        bar.pack(fill="x")
        ttk.Label(bar, text="Sessões guardadas neste computador").pack(side="left")
        ttk.Button(bar, text="Recarregar", command=self.render_history).pack(side="right")
        ttk.Button(bar,text="Ver leituras da sessão",command=self.open_history_readings).pack(side="right",padx=6)
        box = ttk.Frame(p)
        box.pack(fill="both", expand=True, pady=6)
        cols = ("date", "name", "activity", "source", "metric", "gain", "rate", "time", "state")
        self.history_tree = ttk.Treeview(box, columns=cols, show="headings", selectmode="browse")
        for key, label, width in zip(cols,
                ["Início", "Personagem / servidor", "Atividade", "Fonte", "Categoria", "Fama", "Fama/h", "Tempo", "Estado"],
                [140, 155, 95, 75, 140, 100, 100, 80, 115]):
            self.history_tree.heading(key, text=label)
            self.history_tree.column(key, width=width, minwidth=65, stretch=False,
                                     anchor="e" if key in ("gain", "rate") else "w")
        sy = ttk.Scrollbar(box, orient="vertical", command=self.history_tree.yview)
        sx = ttk.Scrollbar(box, orient="horizontal", command=self.history_tree.xview)
        self.history_tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.history_tree.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        self.history_note = tk.StringVar(self.window, value="Selecione uma sessão para ver o detalhamento.")
        ttk.Label(p, textvariable=self.history_note, justify="left", wraplength=680).pack(fill="x")
        self.history_tree.bind("<<TreeviewSelect>>", self.history_detail)
        self.history_rows = {}

    def history_detail(self, event=None):
        sel = self.history_tree.selection()
        s = self.history_rows.get(sel[0]) if sel else None
        if not s:
            self.history_note.set("Selecione uma sessão para ver o detalhamento.")
            return
        breakdown = " | ".join(f"{label}: {number(fm.gain(s, key))}" for key, label in fm.METRICS.items())
        self.history_note.set(breakdown + "\nÚltima leitura/lançamento: " + date(s["last"]) +
                              (" | Atualização informada pelo perfil: " + date(s["stamp"]) if s["mode"] == "api" else "") +
                              ("\n" + s["last_note"] if s["last_note"] else ""))

    def render_history(self):
        if self.window is None or not hasattr(self, "history_tree"):
            return
        try:
            rows = self.store.history()
            selected = self.history_tree.selection()
            self.history_rows = {s["id"]: s for s in rows}
            self.history_tree.delete(*self.history_tree.get_children())
            for s in rows:
                active_here = self.active is not None and s["id"] == self.active["id"]
                state = "Encerrada" if s["end"] is not None else ("Ativa" if active_here else "Não encerrada")
                self.history_tree.insert("", "end", iid=s["id"], values=(
                    date(s["start"]), s["name"] + " / " + fm.SERVERS[s["server"]][0],
                    s["activity"], {"api":"API","ocr":"Tela","manual":"Manual"}.get(s["mode"],s["mode"]),
                    fm.METRICS[s["metric"]], number(fm.gain(s)), number(fm.hourly(s)),
                    elapsed(fm.duration(s)), state))
            if selected and selected[0] in self.history_rows:
                self.history_tree.selection_set(selected[0])
            self.history_detail()
        except Exception as exc:
            self.status.set(f"Histórico indisponível: {exc}")

    def controls(self):
        if not hasattr(self, "add_button"):
            return
        blocked = self.busy or self.active is not None or self.screen_test_until>0
        # Hidden or idle windows need no periodic Tcl state writes.
        signature=(self.busy,self.active is not None,self.active["mode"] if self.active else None,
                   self.mode.get(),time.monotonic()>=self.earliest,self.screen_test_until>0)
        if signature==getattr(self,'_controls_signature',None):return
        self._controls_signature=signature
        for widget, normal in self.fields:
            widget.configure(state="disabled" if blocked else normal)
        self.start_button.configure(state="disabled" if blocked else "normal")
        self.screen_test_button.configure(state="disabled" if blocked or not win.IS_WINDOWS else "normal")
        self.end_button.configure(state="normal" if self.active is not None and not self.busy else "disabled")
        manual = self.active is not None and self.active["mode"] in ("manual","ocr") and not self.busy
        self.manual_box.configure(state="readonly" if manual else "disabled")
        self.fallback_box.configure(state="readonly" if self.mode.get()=="Tela (ao vivo)" else "disabled")
        self.amount_entry.configure(state="normal" if manual else "disabled")
        self.add_button.configure(state="normal" if manual else "disabled")
        can_refresh = self.active is not None and self.active["mode"] == "api" and not self.busy and time.monotonic() >= self.earliest
        self.refresh_button.configure(state="normal" if can_refresh else "disabled")

    def render(self):
        self.controls()
        s = self.displayed
        if not s:
            return
        now = time.time() if self.active is not None else None
        self.metric_heading.set(fm.METRICS[s["metric"]] + " • ganha")
        self.gain_var.set(number(fm.gain(s)))
        self.rate_var.set(number(fm.hourly(s, now)))
        self.clock_var.set(elapsed(fm.duration(s, now)))
        for key in self.category_gains:
            self.category_gains[key].set(number(fm.gain(s,key)))
            self.category_rates[key].set(number(fm.hourly(s,now,key))+" / h")
        self.freshness.set(
            ("Último lançamento: " + date(s["last"])) if s["mode"] != "api" else
            "Última consulta aceita: " + date(s["last"]) + " | Atualização informada pelo perfil: " +
            date(s["stamp"]) + (" | " + s["last_note"] if s["last_note"] else ""))
        for key, label in fm.METRICS.items():
            self.breakdown.item(key, values=(label, number(fm.gain(s, key)), number(s["latest"].get(key))))

    def persist(self, session, active=True, live=False):
        # Persist first. UI never claims a change was saved if the DB write fails.
        self.store.save(session,timeout=.15 if live else 3)
        self.active = session if active else None
        self.displayed = session
        self.reading_source=None
        if not live or self.notebook.select()==str(self.history_page):self.render_history()
        self.render()
        if self.notebook.select()==str(self.readings_page):self.render_readings()

    def start(self):
        if self.busy or self.active is not None or self.screen_test_until or getattr(self.app, "_update_installing", False):
            return
        server = next(k for k, v in fm.SERVERS.items() if v[0] == self.region.get())
        metric = next(k for k, v in fm.METRICS.items() if v == self.metric.get())
        name, activity = self.name.get().strip(), self.activity.get().strip()
        if len(name)>80 or (not name and self.mode.get()=="API pública"):
            self.status.set("Informe o nome exato do personagem para a API.")
            return
        if not name:name="Sessão local"
        if self.mode.get() != "API pública":
            try:
                local=self.mode.get()=="Tela (ao vivo)"
                if local and not win.IS_WINDOWS:raise RuntimeError("Captura de tela disponível no Windows.")
                if local and metric in ("pve","gathering"):self.fallback.set(fm.METRICS[metric])
                self.manual_metric.set(fm.METRICS[metric])
                self.persist(fm.new_session(server, name, metric, activity, multi=True,mode="ocr" if local else "manual"))
                if local:self.start_monitor(self.active["id"])
                self.status.set("Tela ativa: volte ao Albion e deixe os avisos de fama visíveis na região central." if local else
                                "Sessão manual ativa. Selecione a categoria e some a fama recebida.")
                if not local:self.amount_entry.focus_set()
            except Exception as exc:
                self.status.set(f"Não foi possível iniciar: {exc}")
            return
        if time.monotonic() < self.earliest:
            self.status.set("Aguarde alguns segundos antes de consultar novamente.")
            return
        def job():
            snap = self.api.find(server, name)
            return fm.new_session(server, name, metric, activity, snap,multi=True)
        self.work("start", job, "Buscando personagem e definindo a linha de base…")

    def work(self, stage, fn, status):
        if self.busy:
            return
        self.busy = True
        self.earliest = time.monotonic() + fm.MIN_QUERY_SECONDS
        self.next_due = time.monotonic() + fm.POLL_SECONDS
        self.status.set(status)
        self.controls()
        def worker():
            try:
                self.results.put((stage, fn(), None))
            except Exception as exc:
                self.results.put((stage, None, str(exc)[:220]))
        threading.Thread(target=worker, name="AMA-Fama", daemon=True).start()

    def refresh_now(self):
        if (self.busy or not self.active or self.active["mode"] != "api"
                or time.monotonic() < self.earliest or getattr(self.app, "_update_installing", False)):
            return
        s = self.active
        self.work("refresh", lambda: fm.observe(s, self.api.fetch(s["server"], s["player_id"])),
                  "Consultando os totais públicos…")

    def add(self):
        if not self.active or self.active["mode"] not in ("manual","ocr") or getattr(self.app, "_update_installing", False):
            return
        try:
            self.persist(fm.add_manual(self.active, self.amount.get(),metric=next(k for k,v in fm.METRICS.items() if v==self.manual_metric.get())))
            self.amount.set("")
            self.status.set("Fama adicionada e salva no histórico.")
        except Exception as exc:
            self.status.set(str(exc))

    def end(self):
        if self.busy or not self.active or getattr(self.app, "_update_installing", False):
            return
        if self.active["mode"]=="ocr":
            # Commit already detected popups before finalizing.
            self.poll_screen()
            if self.screen_pending:
                self.status.set("Há lançamentos aguardando gravação. Tente encerrar novamente.");return
            self.stop_monitor()
        s = self.active
        if s["mode"] == "api" and not messagebox.askyesno(
                "Encerrar sessão", "Guardar a sessão com a última consulta aceita?\n"
                "A API pode ainda não ter recebido toda a fama. Você pode aguardar e consultar novamente antes de encerrar.",
                parent=self.window):
            return
        try:
            self.persist(fm.finish(s), active=False)
            self.status.set("Sessão encerrada e guardada no histórico.")
        except Exception as exc:
            self.status.set(f"Não foi possível encerrar: {exc}")

    def activity_key(self):
        return next((k for k in ("pve","gathering") if self.fallback.get()==fm.METRICS[k]),None)

    def change_activity(self):
        if self.monitor:self.monitor.category=self.activity_key()

    def start_monitor(self,ident):
        self.stop_monitor();self.screen_id=ident;self.screen_seen=set();self.screen_pending=[]
        out=self.results
        def emit(kind,data):out.put(("screen",(ident,kind,data),None))
        self.monitor=screen.Monitor(win.foreground_game,win.capture,screen.LocalOCR(win.OCRSession()),emit,self.activity_key())
        if ident.startswith("test:"):self.monitor.gate.initial=False
        self.monitor.start()

    def stop_monitor(self):
        if self.monitor:self.monitor.close();self.monitor=None
        self.screen_id=None;self.screen_test_until=0.

    def test_screen(self):
        if self.busy or self.active or not win.IS_WINDOWS:return
        self.start_monitor("test:"+uuid4().hex);self.screen_test_until=time.monotonic()+15
        self.screen_debug.set("Teste ativo por 15 s. Volte ao Albion e obtenha fama; a leitura não será somada.")
        self.controls()

    def handle_screen(self,session):
        ident,kind,data=session
        if ident!=self.screen_id:return
        if kind=="state":self.status.set(data)
        elif kind=="diagnostic":
            self.screen_health=data
            self.screen_diag.set(f"Captura: {data['frames']} • ícones candidatos: {data.get('candidatos',0)} • fila OCR: {data['fila']} • descartes: {data['descartes']}")
        elif kind=="read":
            self.screen_debug.set("Não somada: "+str(data))
        elif kind=="gain":
            serial,category,amount,raw=data
            if serial in self.screen_seen:return
            self.screen_seen.add(serial)
            if len(self.screen_seen)>4096:self.screen_seen=set(sorted(self.screen_seen)[-2048:])
            detail=f"Última leitura: +{number(amount)} • {fm.METRICS.get(category,'não classificada')}"
            self.screen_debug.set(detail)
            if not ident.startswith("test:") and category in fm.METRICS:self.screen_pending.append((serial,category,amount,raw,time.time()))
            if ident.startswith("test:"):self.status.set("Teste: valor identificado; nenhuma fama registrada.")

    def flush_screen(self):
        if not self.screen_pending or not self.active or self.active["mode"]!="ocr":return
        pending=list(self.screen_pending[:80])
        try:
            # One durable write per UI tick, not one query/redraw per popup.
            updated=fm.apply_screen_batch(self.active,pending)
            self.persist(updated,live=True)
            del self.screen_pending[:len(pending)]
            self.status.set("Fama visível registrada e salva.")
        except Exception as exc:self.status.set("Aguardando gravação da fama: "+str(exc)[:150])

    def poll_screen(self):
        for _ in range(40):
            try:stage,session,error=self.results.get_nowait()
            except queue.Empty:break
            if stage=="screen":self.handle_screen(session)
            else:
                # API messages are normally processed by tick, not in OCR mode.
                self.results.put((stage,session,error));break
        self.flush_screen()

    def tick(self):
        self.tick_id=None
        if self.closed:return
        try:
            for _ in range(40):
                try:stage,session,error=self.results.get_nowait()
                except queue.Empty:break
                if stage=="screen":
                    self.handle_screen(session);continue
                self.busy=False
                if error:self.status.set("Consulta indisponível: "+error+(" | Sessão preservada." if self.active else ""))
                else:
                    try:
                        self.persist(session)
                        stamp=session.get("stamp")
                        stale=stamp is None or time.time()-stamp>fm.POLL_SECONDS*2
                        note=" Perfil sem atualização recente; não equivale à fama em tempo real." if stale else ""
                        missing=[fm.METRICS[k] for k in ("pve","gathering") if session["latest"].get(k) is None]
                        if missing:note+=" Sem dados: "+", ".join(missing)+"."
                        self.status.set("API ativa • consulta a cada 2 minutos."+note)
                    except Exception as exc:self.status.set("Não foi possível salvar a leitura: "+str(exc))
                self.next_due=time.monotonic()+fm.POLL_SECONDS
                self.earliest=time.monotonic()+fm.MIN_QUERY_SECONDS
            self.flush_screen()
            if self.screen_test_until and time.monotonic()>=self.screen_test_until:
                self.stop_monitor();self.status.set("Teste encerrado. Confira a última leitura de tela acima.")
            if self.active and self.active["mode"]=="api" and time.monotonic()>=self.next_due:self.refresh_now()
            self.controls()
            if self.active and self.window.state()!="withdrawn":
                self.rate_var.set(number(fm.hourly(self.active,time.time())))
                self.clock_var.set(elapsed(fm.duration(self.active,time.time())))
                for key in self.category_rates:self.category_rates[key].set(number(fm.hourly(self.active,time.time(),key))+" / h")
        except Exception as exc:self.status.set("Acompanhamento temporariamente indisponível: "+str(exc)[:150])
        finally:
            if not self.closed:self.tick_id=self.app.after(300 if self.monitor else 1000,self.tick)

    def shutdown(self):
        if self.active and self.active["mode"]=="ocr":self.poll_screen()
        self.stop_monitor()
        self.closed = True
        if self.tick_id is not None:
            self.app.after_cancel(self.tick_id)
            self.tick_id = None
        # In-flight response not needed: last accepted snapshot is already durable.
        if self.active is not None:
            try:
                self.store.save(fm.finish(self.active))
            except Exception:
                # Last successfully saved row stays in history ("Não encerrada").
                pass
            self.active = None
