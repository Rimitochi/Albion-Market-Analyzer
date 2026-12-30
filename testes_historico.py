import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
try:
    import requests
except ImportError:
    with patch.dict(sys.modules,{'requests':Mock()}):
        import main as m
else:
    import main as m

h=m.hist
money=10000
item='T4_BAG'


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path=Path(tmp.name)
        p=patch.multiple(m,CACHE_DB=path/'db.sqlite3',CATALOG=path/'items.json',NAMES=path/'names.json')
        p.start()
        self.addCleanup(p.stop)
        w=patch.object(h,'WEIGHTS',{item:3.4})
        w.start()
        self.addCleanup(w.stop)

    def test_legacy(self):
        db=sqlite3.connect(m.CACHE_DB)
        db.execute("CREATE TABLE ama_auto_purchases(session,token,server,city,uid,quality,qty,raw,oid,seen,source,PRIMARY KEY(session,token))")
        db.execute("INSERT INTO ama_auto_purchases VALUES('old','t','west','Martlock',?,1,7,1050000,'13',10,'captura')",(item,))
        db.execute("CREATE TABLE last_quotes(server,uid,city,field,stamp,ts,price,PRIMARY KEY(server,uid,city,field))")
        db.execute("INSERT INTO last_quotes VALUES('west',?,'Martlock','sell_price_min','2024-01-01',50,123)",(item,))
        db.commit()
        db.close()
        for i in range(2):
            with m.db_session() as db:
                self.assertEqual(len(h.rows(db,'west')),1)
                self.assertEqual(h.quotes(db,'west',item,1)[0][2],123)
        m.ama_store_purchase('new','a',('west','Martlock'),item,1,3,10000,'14',30)
        m.ama_store_purchase('new','a',('west','Martlock'),item,1,3,10000,'14',30)
        m.ama_store_purchase('new','b',('west','Martlock'),item,2,3,10000,'15',32)
        m.ama_store_purchase('east','z',('east','Martlock'),item,1,3,10000,'16',33)
        with m.db_session() as db:
            found=h.purchases(db,'west',{'uid':item,'op':'Revenda','quality':1})
            self.assertEqual([r['qty'] for r in found],[3,7])

    def test_recover_missing_mirror_without_replacing_corrections(self):
        m.ama_store_purchase('a','one',('west','Martlock'),item,1,2,10000,'10',30)
        with m.db_session() as db:
            db.execute('DROP TRIGGER ama_record_trade')
            db.execute('DROP TABLE ama_finance_ready_2')
            db.execute('UPDATE ama_trades SET raw=12345 WHERE token="one"')
            db.execute("INSERT INTO ama_auto_purchases VALUES('a','two','west','Martlock',?,1,3,40000,'11',31,'captura')",(item,))
        with m.db_session() as db:
            h.reconcile_purchases(db)
            self.assertEqual({r['token']:r['raw'] for r in h.rows(db,'west','Compra')},{'one':12345,'two':40000})
            h.reconcile_purchases(db)
        m.ama_store_purchase('a','three',('west','Martlock'),item,1,4,50000,'12',32)
        with m.db_session() as db:self.assertEqual(len(h.rows(db,'west','Compra')),3)

    def test_purchase_without_open_details_and_selection_switch(self):
        tracker=m.AMAActionTracker();tracker.reset(('west','Martlock'));now=time.time()
        row=('1234',item,'Martlock',1,'offer',12.5,100,now+3600,now,'captura')
        tracker.orders[('flow','1234')]=(row,125000,now)
        req=('request',83,0,{0:1234,1:3,2:0})
        tracker.observe('flow','request1',req,now)
        tracker.track('new',{item:1},'west',(now,'{"key":"new"}'))
        tracker.observe('flow','response1',('response',83,0,{}),now+1)
        tracker.observe('flow','request2',req,now+2)
        tracker.track(None,{})
        tracker.observe('flow','response2',('response',83,0,{}),now+3)
        tracker.observe('flow','response2',('response',83,0,{}),now+3)
        tracker.observe('flow','request3',req,now+4)
        tracker.observe('flow','response3',('response',83,1,{}),now+5)
        tracker.observe('flow','unknown',('request',83,0,{0:5678,1:5,2:0}),now+6)
        tracker.observe('flow','response4',('response',83,0,{}),now+7)
        with m.db_session() as db:
            records=h.rows(db,'west','Compra')
            self.assertEqual(len(records),2)
            self.assertEqual({r['session'] for r in records},{tracker.background_session,'new'})
            self.assertEqual(sum(r['qty'] for r in records),6)
            self.assertEqual(m.totals(records)[0]['cash'],-750000)

    def test_craft(self):
        with m.db_session() as db:
            db.execute('INSERT INTO ama_auto_sessions VALUES (?,?,?,?)',('sess','west',1,json.dumps(dict(key='abc'))))
        m.ama_store_purchase('sess','a',('west','Martlock'),item,1,3,10000,'14',30)
        with m.db_session() as db:
            self.assertEqual(len(h.purchases(db,'west',dict(key='abc',op='Craft'))),1)
            self.assertFalse(h.purchases(db,'west',dict(key='other',op='Craft')))

    def test_no_price(self):
        m.ama_store_purchase('sess','c',('west','Martlock'),item,1,4,None,'',30)
        with m.db_session() as db:
            rows=h.rows(db,'west')
            self.assertEqual(m.totals(rows)[1],1)
            h.save_trade(db,'west','Compra',item,1,'Martlock',4,500*money,interest=2.5,other=10*money,edit=rows[0]['id'])
        with m.db_session() as db:
            self.assertEqual(m.totals(h.rows(db,'west'))[0]['cash'],-2060*money)

    def test_split_order(self):
        with m.db_session() as db:
            def trade(kind,q,**kw):
                return h.save_trade(db,'west',kind,item,1,'Martlock',q,100*money,**kw)
            parent=trade('Anúncio',10,fee=2.5)
            self.assertEqual(h.amounts(h.rows(db,'west')[0])['cash'],-25*money)
            trade('Venda',4,parent=parent,tax=4)
            self.assertEqual(h.rows(db,'west','Anúncio')[0]['remaining'],6)
            with self.assertRaises(ValueError):trade('Venda',7,parent=parent)
            with self.assertRaises(ValueError):trade('Venda',6,parent=parent,fee=2.5)
            trade('Venda',6,parent=parent,tax=4)
            self.assertEqual(m.totals(h.rows(db,'west'))[0]['cash'],935*money)
            with self.assertRaises(ValueError):trade('Venda',1,parent=parent)
            trade('Venda',1,tax=8)
            self.assertEqual(m.totals(h.rows(db,'west'))[0]['cash'],1027*money)

    def test_prices(self):
        for n in (1,2,2):
            m.archive_quotes(m.DEFAULT,{item},{(item,'Martlock','sell_price_min'):(n*100,f'2025-01-0{n}')})
        m.save_quality_prices(m.DEFAULT,{item},[dict(item_id=item,quality=2,city='Martlock',buy_price_max=350,buy_price_max_date='2025-01-04')])
        m.attach_quality_prices(m.DEFAULT,{},[item],[dict(item_id=item,quality=2,location='Martlock',data=[dict(timestamp='2025-01-03',avg_price=345,item_count=4)])])
        with m.db_session() as db:
            self.assertEqual([x[2] for x in h.quotes(db,'west',item,1)],[200,100])
            self.assertEqual([x[2] for x in h.quotes(db,'west',item,2)],[350,345])
            self.assertEqual(h.bookmark(db,'west',{(item,'Martlock'):{'sell_price_min':50,'quality_quotes':{'3':{'buy_price_max':500}}}}),2)
            self.assertFalse(h.quotes(db,'east',item,1))
            self.assertEqual(h.quotes(db,'west',item,3)[0][2],500)
            self.assertEqual(db.execute('SELECT price FROM last_quotes').fetchone()[0],200)

    def test_weight(self):
        m.CATALOG.write_text(json.dumps({'items':{'equipmentitem':[{'@uniquename':item,'@weight':'3.4','@showinmarketplace':'true',
                               'enchantments':{'enchantment':[{'@enchantmentlevel':1},{'@enchantmentlevel':2,'@weight':'4'}]}}]}}))
        m._catalog()
        self.assertEqual(h.WEIGHTS[item+'@1'],3.4)
        self.assertEqual(h.WEIGHTS[item+'@2'],4)
        cfg=dict(m.DEFAULT,carga_kg=34,exigir_volume=False)
        items={item:[dict(market_only=True,cat='other')]}
        prices={(item,'Bridgewatch'):dict(sell_price_min=100),(item,'Thetford'):dict(buy_price_max=130)}
        row=m.analyze(cfg,items,prices,{})[0]
        self.assertEqual(row['qty'],10)
        self.assertEqual(h.weight_cell(row,'load'),34)
        self.assertAlmostEqual(h.weight_cell(row,'profitkg'),row['profit']/3.4)
        with self.assertRaises(ValueError):m.simulate_quantity(cfg,row,11)
        self.assertEqual(h.capacity(cfg,'unknown'),0)
        self.assertEqual(h.capacity(m.DEFAULT,'unknown'),m.DEFAULT['lote_max'])

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_screen(self):
        with patch.object(m.App,'request_tree_icon',return_value=None),patch.object(m.IntegratedCapture,'start'),patch.object(m.App,'restore_snapshot'):
            app=m.App()
            self.addCleanup(app.close)
            app.cfg['servidor']='west'
            with m.db_session() as db:
                h.save_trade(db,'west','Compra',item,1,'Martlock',3,250*money)
                h.save_trade(db,'west','Compra',item,1,'Martlock',2,100*money,interest=5)
                h.save_trade(db,'west','Anúncio',item,1,'Martlock',3,350*money,fee=2.5)
            app.show_page('Histórico')
            panel=app.ledger
            def settle():
                end=time.monotonic()+5
                while panel._refresh_busy and time.monotonic()<end:
                    app.update();time.sleep(.02)
                self.assertFalse(panel._refresh_busy)
            settle()
            t=panel.tables['Compra']
            self.assertEqual(len(t.get_children()),2)
            t.selection_set(*t.get_children())
            panel.describe('Compra')
            self.assertIn('960,00',panel.details['Compra'].get())
            self.assertIn('10,00',panel.details['Compra'].get())
            self.assertEqual(app.auto_page,'Histórico')
            panel.prices()
            panel.form('Venda')
            panel.refresh()
            app.show_page('Mercado')
            app.show_page('Histórico');settle()
            self.assertEqual(len(panel.tables['Venda'].get_children()),1)
