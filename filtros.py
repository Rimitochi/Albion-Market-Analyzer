"""Filtros de coluna para o mercado e as tabelas auxiliares do AMA."""
import math
import re
import tkinter as tk
import unicodedata
from dataclasses import dataclass
from tkinter import ttk

EMPTY = "(Vazios)"
NUMERIC = set("safe trend turnover active_days kg load profitkg qty capital cost price raw_quote reference profit total roi focus spf volume delta".split())
AGES = {"age", "raw_age", "Idade anúncio", "Idade compra"}


def fold(value):
    normalized=str(value).casefold()
    if normalized.isascii():return normalized
    return "".join(c for c in unicodedata.normalize("NFKD",normalized) if not unicodedata.combining(c))


def number(text):
    s = str(text).strip().removesuffix("%").strip()
    if not s:
        return None
    if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?", s):
        raise ValueError("Use números como 1.500 ou 12,5.")
    value = float(s.replace(".", "").replace(",", "."))
    if not math.isfinite(value):
        raise ValueError("Número fora do intervalo.")
    return value


def comparable(key, label, numeric):
    if label == EMPTY:
        return None
    if key in AGES:
        parts = label.split()
        if len(parts) < 2 or parts[1] not in ("min", "h", "dias"):
            return None
        return float(parts[0].replace(",", ".")) * {"min": 1, "h": 60, "dias": 1440}[parts[1]]
    if numeric:
        try:
            return number(label.removeprefix("~ "))
        except ValueError:
            return None
    return fold(label)


@dataclass(frozen=True)
class Rule:
    chosen: object = None
    low: float = None
    high: float = None

    def allows(self, labels, key):
        if self.chosen is not None and self.chosen.isdisjoint(labels):
            return False
        if self.low is None and self.high is None:
            return True
        n = comparable(key, labels[0], True)
        return (n is not None and (self.low is None or n >= self.low)
                and (self.high is None or n <= self.high))


class Filters:
    def __init__(self, labels, numeric=NUMERIC):
        self.labels = labels
        self.numeric = numeric
        self.rules = {}
        self.order = None

    def apply(self, rows, skip=None):
        rules = [(k, rule) for k, rule in self.rules.items() if k != skip]
        if not rules:
            return rows
        return [r for r in rows if all(rule.allows(self.labels(r, k), k) for k, rule in rules)]

    def choices(self, rows, key):
        options = set(self.rules.get(key, Rule()).chosen or ())
        for row in self.apply(rows, skip=key):
            options.update(self.labels(row, key))
        def rank(label):
            val = comparable(key, label, key in self.numeric)
            return (val is None, val, label)
        return sorted(options, key=rank)

    def sort(self, rows):
        if not self.order:
            return rows
        key, desc = self.order
        filled, missing = [], []
        for r in rows:
            labels = self.labels(r, key)
            value = comparable(key, ", ".join(labels), key in self.numeric)
            if value is None:
                missing.append(r)
            else:
                filled.append((value, r))
        filled.sort(key=lambda pair: pair[0], reverse=desc)
        return [r for _, r in filled] + missing

    def mark(self, key):
        arrow = ("↓" if self.order[1] else "↑") if self.order and self.order[0] == key else ""
        return arrow + ("●" if key in self.rules else "▾")

    def reset(self):
        self.rules.clear()
        self.order = None

    def popup(self, parent, key, title, rows, x, y, update, options=None):
        if options is None:options = self.choices(rows, key)
        old = self.rules.get(key, Rule())
        numeric = key in self.numeric or key in AGES
        win = tk.Toplevel(parent)
        win.withdraw()
        win.title("Filtrar • " + title)
        win.transient(parent.winfo_toplevel())
        box = ttk.Frame(win, padding=10)
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)
        box.rowconfigure(5, weight=1)

        def finish():
            win.destroy()
            update()

        def order(reverse):
            self.order = (key, reverse)
            finish()

        def clear():
            self.rules.pop(key, None)
            finish()

        def reset_all():
            self.reset()
            finish()

        def line(i):
            f = ttk.Frame(box)
            f.grid(row=i, column=0, sticky="ew", pady=3)
            return f

        bar = line(0)
        for rev, text in enumerate(("↑ Menor primeiro", "↓ Maior primeiro") if numeric else ("↑ A a Z", "↓ Z a A")):
            ttk.Button(bar, text=text, command=lambda d=bool(rev): order(d)).pack(side="left", expand=True, fill="x")
        if numeric:
            limits = line(1)
            def field(label, value):
                ttk.Label(limits, text=label).pack(side="left")
                var = tk.StringVar(win, "" if value is None else str(value).replace(".", ","))
                ttk.Entry(limits, textvariable=var, width=10).pack(side="left", padx=4, fill="x", expand=True)
                return var
            low = field("Mín. (min)" if key in AGES else "Mín.", old.low)
            high = field("Máx. (min)" if key in AGES else "Máx.", old.high)
        search = tk.StringVar(win)
        row = line(2)
        ttk.Label(row, text="Buscar").pack(side="left", padx=(0,6))
        entry = ttk.Entry(row, textvariable=search)
        entry.pack(fill="x", expand=True)
        actions = line(3)
        msg = tk.StringVar(win)
        ttk.Label(box, textvariable=msg).grid(row=4, column=0, sticky="w", pady=(1,5))
        panel = line(5)
        panel.grid(sticky="nsew")
        values = tk.StringVar(win)
        items = tk.Listbox(panel, listvariable=values, height=10, width=40, activestyle="none",
                           bg="#fffaf0", fg="#382719", selectbackground="#29624d",
                           exportselection=False, relief="flat", font=("Segoe UI", 10))
        scroll = ttk.Scrollbar(panel, command=items.yview)
        scroll.pack(side="right", fill="y")
        items.configure(yscrollcommand=scroll.set)
        items.pack(fill="both", expand=True)
        lookup = [(v, fold(v)) for v in options]
        shown = []
        page_size=500;offset=0
        picked = set(options if old.chosen is None else old.chosen)
        dirty = False
        single = False

        def label(v):
            return ("  ☑   " if v in picked else "  ☐   ") + v

        def summary():
            msg.set(f"{len(picked)} de {len(options)} marcados • {len(shown)} na busca" if shown else "Nenhum valor encontrado")
            prev.configure(state="normal" if offset else "disabled")
            nxt.configure(state="normal" if offset+page_size<len(shown) else "disabled")
            page_text.set(f"{offset+1}–{min(offset+page_size,len(shown))} / {len(shown)}" if shown else "0 resultados")

        def render():
            values.set(tuple(label(v) for v in shown[offset:offset+page_size]))
            summary()

        def find(*_):
            nonlocal picked,offset
            offset=0
            q = fold(search.get().strip())
            shown[:] = [v for v, text in lookup if q in text]
            if not dirty:
                picked = set(shown if q or old.chosen is None else old.chosen)
            render()
            items.yview_moveto(0)

        def select(yes):
            nonlocal dirty
            dirty = True
            (picked.update if yes else picked.difference_update)(shown)
            render()

        def toggle(index):
            nonlocal dirty
            if 0 <= index < min(page_size,len(shown)-offset):
                dirty = True
                v = shown[offset+index]
                picked.symmetric_difference_update([v])
                items.delete(index)
                items.insert(index, label(v))
                items.selection_clear(0, "end")
                items.selection_set(index)
                items.activate(index)
                items.focus_set()
                summary()
            return "break"

        def only(e):
            nonlocal single
            if shown:
                i = items.nearest(e.y)
                area = items.bbox(i)
                if area and area[1] <= e.y < area[1]+area[3]:
                    single = True
                    picked.clear()
                    picked.add(shown[offset+i])
                    apply()
            return "break"

        def click(e):
            i = items.nearest(e.y)
            area = items.bbox(i) if shown else None
            if area and area[1] <= e.y < area[1]+area[3]:
                return toggle(i)
            return "break"

        def apply(event=None):
            if not picked and options:
                msg.set("Marque pelo menos um valor.")
                return
            try:
                a, b = (number(low.get()), number(high.get())) if numeric else (None, None)
                if a is not None and b is not None and a > b:
                    raise ValueError("O mínimo deve ser menor ou igual ao máximo.")
            except ValueError as ex:
                msg.set(str(ex))
                return
            chosen = None if not single and len(picked) == len(options) and not search.get().strip() and (dirty or old.chosen is None) else frozenset(picked)
            if not options:
                chosen = None
            rule = Rule(chosen, a, b)
            if rule == Rule():
                self.rules.pop(key, None)
            else:
                self.rules[key] = rule
            finish()

        for text, yes in (("Marcar visíveis", True), ("Desmarcar visíveis", False)):
            ttk.Button(actions, text=text, command=lambda flag=yes: select(flag)).pack(side="left", expand=True, fill="x")
        footer = line(6)
        page_text=tk.StringVar(win)
        def move(step):
            nonlocal offset
            offset=max(0,min(offset+step*page_size,max(0,(len(shown)-1)//page_size)*page_size))
            render();items.yview_moveto(0)
        prev=ttk.Button(footer,text="Anterior",command=lambda:move(-1));prev.pack(side="left")
        ttk.Label(footer,textvariable=page_text).pack(side="left",expand=True)
        nxt=ttk.Button(footer,text="Próximo",command=lambda:move(1));nxt.pack(side="right")
        if len(options)<=page_size:footer.grid_remove()
        bottom = line(7)
        ttk.Button(bottom, text="Limpar filtro", command=clear).pack(side="left")
        ttk.Button(bottom, text="Aplicar", command=apply).pack(side="right")
        ttk.Button(bottom, text="Cancelar", command=win.destroy).pack(side="right", padx=4)
        ttk.Label(line(8),text="Duplo clique filtra somente o valor escolhido.").pack(anchor="w")
        extra = line(9)
        ttk.Button(extra, text="Limpar filtros e ordenação desta tabela", command=reset_all).pack(fill="x")
        search.trace_add("write", find)
        items.bind("<Button-1>", click)
        items.bind("<Double-Button-1>", only)
        items.bind("<space>", lambda e: toggle(items.index("active")))
        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<Return>", apply)
        find()
        win.update_idletasks()
        width = max(385, win.winfo_reqwidth())
        height = min(win.winfo_screenheight()-95, max(435, win.winfo_reqheight()))
        left = max(0, min(x, win.winfo_screenwidth()-width-12))
        top = max(0, min(y, win.winfo_screenheight()-height-75))
        win.geometry(f"{width}x{height}+{left}+{top}")
        win.deiconify()
        def focus():
            if win.winfo_viewable():
                win.grab_set()
                entry.focus_set()
            else:
                win.after(30, focus)
        win.after_idle(focus)

class FilterTable(ttk.Treeview):
    """Mantém a ordem original e os IDs das linhas durante as filtragens."""
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.data = {}
        self.titles = {}
        self.filters = Filters(self.labels, set())
        self.pending = None
        self.batch=False
        self.bind("<Button-3>", self.reset_menu)

    def labels(self, iid, key):
        v = self.data[iid][key]
        if "destino" in key:
            v = v.removesuffix(" *")
        return (v if v and v != "—" else EMPTY,)

    def enable_filters(self):
        self.titles = {key: self.heading(key, "text") for key in self["columns"]}
        for key, title in self.titles.items():
            if title.startswith(("Qtd.", "Líquido", "Preço/", "Gasto", "Menor anúncio",
                                 "Maior compra", "Histórico real", "Bônus de produção")):
                self.filters.numeric.add(key)
            self.heading(key, command=lambda k=key: self.open_filter(k))
            self.column(key, width=max(self.column(key, "width"), 42+len(title)*8))
        self.update_titles()

    def update_titles(self):
        for k, title in self.titles.items():
            self.heading(k, text=title+"  "+self.filters.mark(k))

    def insert(self, parent, index, iid=None, **kw):
        ident = super().insert(parent, index, iid, **kw)
        self.data[ident] = dict(zip(self["columns"], map(str, kw["values"])))
        if not self.batch and (self.filters.rules or self.filters.order) and self.pending is None:
            self.pending = self.after_idle(self.refilter)
        return ident

    def begin_batch(self):
        self.batch=True
        if self.pending is not None:self.after_cancel(self.pending);self.pending=None

    def end_batch(self):
        self.batch=False;self.refilter()

    def clear_rows(self):
        if self.data:
            super().delete(*self.data)
        self.data.clear()

    def refilter(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        rows = self.filters.sort(self.filters.apply(list(self.data)))
        visible=set(rows)
        lost = [i for i in self.selection() if i not in visible]
        if lost:
            self.selection_remove(*lost)
        self.set_children("", *rows)
        self.update_titles()
        self.yview_moveto(0)

    def open_filter(self, key):
        if self.batch:return
        self.filters.popup(self, key, self.titles[key], list(self.data),
                           self.winfo_pointerx(), self.winfo_pointery()+12, self.refilter)

    def reset_menu(self, event):
        if self.identify_region(event.x,event.y) != "heading":
            return
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="Limpar filtros e ordenação", command=lambda: (self.filters.reset(), self.refilter()))
        try:
            menu.tk_popup(event.x_root,event.y_root)
        finally:
            menu.destroy()
