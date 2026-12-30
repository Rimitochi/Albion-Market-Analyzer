"""Painel independente do mercado; rede em thread, estado e Tk na thread principal."""
from datetime import datetime
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

import fama as fm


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
        w.geometry("925x670")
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
        self.notebook.add(self.session_page, text="Sessão")
        self.notebook.add(self.history_page, text="Histórico")
        self.status = tk.StringVar(w, value="Informe seu personagem e inicie uma sessão.")
        self.session_ui()
        self.history_ui()
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.render_history()
                           if self.notebook.select() == str(self.history_page) else None)
        ttk.Label(frame, textvariable=self.status, wraplength=700, justify="left").pack(fill="x", pady=(5, 0))
        self.render_history()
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
        self.mode = tk.StringVar(w, value="API pública")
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
        field(row, "Personagem (nome exato)", self.name, width=24)
        field(row, "Servidor", self.region, [v[0] for v in fm.SERVERS.values()], 12)
        field(row, "Medir fama de", self.metric, list(fm.METRICS.values()), 20)
        row2 = ttk.Frame(p)
        row2.pack(fill="x", pady=(6, 4))
        field(row2, "Atividade (rótulo para o histórico)", self.activity, width=22)
        field(row2, "Fonte", self.mode, ["API pública", "Manual"], 16)
        self.start_button = ttk.Button(row2, text="Iniciar sessão", command=self.start)
        self.start_button.pack(side="left", anchor="s", padx=(0, 4))
        self.end_button = ttk.Button(row2, text="Encerrar", command=self.end)
        self.end_button.pack(side="left", anchor="s")
        self.mode.trace_add("write", lambda *_: self.controls())
        ttk.Label(p, text="API pública: diferença entre os totais do perfil; pode atrasar bastante e não é um contador em tempo real. "
                         "Manual: some a fama recebida por você; não mistura as duas fontes.",
                  wraplength=680, justify="left").pack(anchor="w", pady=4)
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

    def history_ui(self):
        p = self.history_page
        bar = ttk.Frame(p)
        bar.pack(fill="x")
        ttk.Label(bar, text="Sessões guardadas neste computador").pack(side="left")
        ttk.Button(bar, text="Recarregar", command=self.render_history).pack(side="right")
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
                    s["activity"], "API" if s["mode"] == "api" else "Manual",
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
        blocked = self.busy or self.active is not None
        for widget, normal in self.fields:
            widget.configure(state="disabled" if blocked else normal)
        self.start_button.configure(state="disabled" if blocked else "normal")
        self.end_button.configure(state="normal" if self.active is not None and not self.busy else "disabled")
        manual = self.active is not None and self.active["mode"] == "manual" and not self.busy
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
        self.freshness.set(
            ("Último lançamento: " + date(s["last"])) if s["mode"] == "manual" else
            "Última consulta aceita: " + date(s["last"]) + " | Atualização informada pelo perfil: " +
            date(s["stamp"]) + (" | " + s["last_note"] if s["last_note"] else ""))
        for key, label in fm.METRICS.items():
            self.breakdown.item(key, values=(label, number(fm.gain(s, key)), number(s["latest"].get(key))))

    def persist(self, session, active=True):
        # Persist first. UI never claims a change was saved if the DB write fails.
        self.store.save(session)
        self.active = session if active else None
        self.displayed = session
        self.render_history()
        self.render()

    def start(self):
        if self.busy or self.active is not None or getattr(self.app, "_update_installing", False):
            return
        server = next(k for k, v in fm.SERVERS.items() if v[0] == self.region.get())
        metric = next(k for k, v in fm.METRICS.items() if v == self.metric.get())
        name, activity = self.name.get().strip(), self.activity.get().strip()
        if not name or len(name) > 80:
            self.status.set("Informe o nome do personagem.")
            return
        if self.mode.get() == "Manual":
            try:
                self.persist(fm.new_session(server, name, metric, activity))
                self.status.set("Sessão manual ativa. Digite a fama recebida e clique em Somar. Não são feitas consultas.")
                self.amount_entry.focus_set()
            except Exception as exc:
                self.status.set(f"Não foi possível iniciar: {exc}")
            return
        if time.monotonic() < self.earliest:
            self.status.set("Aguarde alguns segundos antes de consultar novamente.")
            return
        def job():
            snap = self.api.find(server, name)
            return fm.new_session(server, name, metric, activity, snap)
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
        if not self.active or self.active["mode"] != "manual" or getattr(self.app, "_update_installing", False):
            return
        try:
            self.persist(fm.add_manual(self.active, self.amount.get()))
            self.amount.set("")
            self.status.set("Fama adicionada e salva no histórico.")
        except Exception as exc:
            self.status.set(str(exc))

    def end(self):
        if self.busy or not self.active or getattr(self.app, "_update_installing", False):
            return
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

    def tick(self):
        self.tick_id = None
        if self.closed:
            return
        try:
            stage, session, error = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            if error:
                self.status.set("Consulta indisponível: " + error + (" | Sessão preservada." if self.active else ""))
            else:
                try:
                    self.persist(session)
                    self.status.set("Sessão ativa • consulta automática a cada 2 minutos; somente diferenças observadas na API.")
                except Exception as exc:
                    self.status.set(f"Não foi possível salvar a leitura: {exc}")
            # Intervalo contado a partir da conclusão, inclusive em falhas.
            self.next_due = time.monotonic() + fm.POLL_SECONDS
            self.earliest = time.monotonic() + fm.MIN_QUERY_SECONDS
        if self.active is not None and self.active["mode"] == "api" and time.monotonic() >= self.next_due:
            self.refresh_now()
        self.controls()
        if self.active is not None and self.window.state() != "withdrawn":
            self.rate_var.set(number(fm.hourly(self.active, time.time())))
            self.clock_var.set(elapsed(fm.duration(self.active, time.time())))
        self.tick_id = self.app.after(1000, self.tick)

    def shutdown(self):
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
