"""Testes locais do AMA, sem acesso ao Albion ou à rede."""
import ast
import os
import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from filtros import Filters, FilterTable, Rule, EMPTY, fold, number

# O workflow executa a suíte antes de instalar o cliente HTTP.
try:
    import requests
except ImportError:
    with patch.dict(sys.modules, {"requests": Mock()}):
        import main
else:
    import main


def sample(i):
    return dict(uid="T4_BAG", quality=1, op="Revenda", cat="other", key=str(i),
                city="Caerleon", buycities=("Bridgewatch", "Martlock"),
                prodcities=(), dest="Brecilien", status="Lucro", method="Ordem",
                qty=i, cost=50, price=1050, profit=1000, total=1000*i,
                roi=15.9, depth="Estimado")


class Mercado(unittest.TestCase):
    def setUp(self):
        self.app = a = main.App.__new__(main.App)
        a.names = {"T4_BAG":"Bolsa"}
        a.last_prices = {}
        a.previous = {}
        a.sheet = Filters(a.sheet_labels)
        source = Path(main.__file__).read_text(encoding="utf-8")
        line = next(s for s in source.splitlines() if s.strip().startswith("self.cols=[('uid'"))
        a.all_cols = ast.literal_eval(line.split("=",1)[1])
        self.f = a.sheet

    def test_todas_as_colunas(self):
        self.assertEqual(len(self.app.all_cols),36)
        data = [sample(1), sample(2)]
        for key, _, _ in self.app.all_cols:
            with self.subTest(key=key):
                values = self.f.choices(data,key)
                self.f.rules = {key:Rule(frozenset([values[0]]))}
                self.f.order = (key,True)
                self.assertTrue(self.f.sort(self.f.apply(data)))
        self.f.reset()
        self.assertFalse(self.f.order or self.f.rules)

    def test_etapas(self):
        r = sample(20)
        r["prodcities"] = ("Martlock", "Caerleon")
        self.f.rules = {"buycities":Rule({"Martlock","Thetford"}), "dest":Rule({"Brecilien"}),
                        "prodcities":Rule({"Caerleon"}), "total":Rule(None,20000,21000)}
        self.assertEqual(self.f.apply([sample(1), r, dict(r,dest="Thetford")]), [r])
        self.assertEqual(self.f.choices([r,dict(r,dest="Thetford")],"dest"),["Brecilien","Thetford"])
        self.assertEqual(self.app.sheet_labels(dict(r,dest="Black Market"),"dest"),("Mercado Negro",))

    def test_paginacao(self):
        a=self.app
        a.rows=[sample(i) for i in range(1,351)]
        for r in a.rows[150:]:
            r["dest"]="Thetford"
        a.sheet.rules={"dest":Rule({"Thetford"})}
        a.sheet.order=("qty",True)
        a.group_filter=None
        a._name_cache={}
        a._name_cache_owner=None
        a.page_index=2
        a.running=False
        for k in ("table","render_page","sheet_status","clear_sheet_button","status"):
            setattr(a,k,Mock())
        for k,v in dict(top_only=False,unique_routes=False,search="",kind="Todas",cat="Todas",result_filter="Todos",sort="Lucro lote",
                        enchant_filter="Todos",depth_filter="Todas",quality_filter="Todas").items():
            setattr(a,k,Mock(get=Mock(return_value=v)))
        a.refresh()
        self.assertEqual((len(a.filtered),a.page_count(),a.page_index,a.filtered[0]["qty"]),(200,2,0,350))
        a.sheet.rules["total"]=Rule(None,340000)
        a.refresh()
        self.assertEqual(len(a.filtered),11)

    def test_formato(self):
        self.assertEqual(number("1.000,50"),1000.50)
        self.assertEqual(number("-12,3%"),-12.3)
        self.assertEqual(fold("POÇÃO"),"pocao")
        with self.assertRaises(ValueError):
            number("11,2,3")
        self.assertTrue(Rule(None,10,11).allows(("~ 10",),"Líquido 1"))
        self.assertFalse(Rule(None,0).allows((EMPTY,),"qty"))
        self.assertTrue(Rule(None,60,120).allows(("1.5 h",),"age"))

    def test_ordem(self):
        self.f.order=("profit",True)
        data=[dict(sample(1),profit=n) for n in (None,2,100,-5,10)]
        self.assertEqual([r["profit"] for r in self.f.sort(data)],[100,10,2,-5,None])


@unittest.skipUnless(sys.platform=="win32" or os.getenv("DISPLAY"),"Requer desktop Tk")
class Tabela(unittest.TestCase):
    def test_busca_popup(self):
        root=tk.Tk()
        self.addCleanup(root.destroy)
        root.update()
        f=Filters(lambda row,key:(row,))
        done=Mock()
        f.popup(root,"dest","Vender",["Brecilien","Martlock"],50,50,done)
        root.update()
        dialog=next(c for c in root.winfo_children() if isinstance(c,tk.Toplevel))
        def descendants(w):
            for child in w.winfo_children():
                yield child
                yield from descendants(child)
        widgets=list(descendants(dialog))
        next(w for w in widgets if w.winfo_class()=="TEntry").insert(0,"BREC")
        next(w for w in widgets if w.winfo_class()=="TButton" and w.cget("text")=="Aplicar").invoke()
        self.assertEqual(f.apply(["Brecilien","Martlock"]),["Brecilien"])
        done.assert_called_once()

    def test_selecao_e_recarga(self):
        root=tk.Tk()
        self.addCleanup(root.destroy)
        table=FilterTable(root,columns=("Cidade","Qtd."),show="headings")
        table.pack()
        for k in table["columns"]:
            table.heading(k,text=k)
        table.enable_filters()
        table.insert("","end","a",values=("Martlock","100"))
        table.insert("","end","b",values=("Brecilien","50"))
        table.filters.rules["Cidade"]=Rule({"Brecilien"})
        table.refilter()
        self.assertEqual(table.get_children(),("b",))
        table.clear_rows()
        table.insert("","end","a",values=("Martlock","100"))
        table.refilter()
        self.assertEqual(table.get_children(),())
        table.filters.reset()
        table.refilter()
        self.assertEqual(table.get_children(),("a",))

if __name__ == "__main__":
    unittest.main()
