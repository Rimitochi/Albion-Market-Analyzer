"""Cenários isolados de demanda, receita, risco e tela."""
import os
import unittest
import tempfile
import time
import json
import sys
from pathlib import Path
from unittest.mock import patch,Mock
from datetime import datetime,timezone
try:
    import requests
except ImportError:
    with patch.dict(sys.modules,{'requests':Mock()}):
        import main as m
else:
    import main as m

dm=m.dm
DAY=int(time.time()//86400)
def stamp(age):
    return datetime.fromtimestamp((DAY-age)*86400,timezone.utc).isoformat()

def activity(units,price=140):
    return dm.profile({DAY+i-7:((0,v,price),{}) for i,v in enumerate(units) if v},DAY)

def trade_data():
    cfg=dict(m.DEFAULT,cidades_venda=['Martlock'],cidades_compra=['Lymhurst'],exigir_volume=False)
    recipes={'T4_BAG':[dict(market_only=True,ref=False,cat='bags')]}
    date=datetime.now(timezone.utc).isoformat()
    prices={('T4_BAG','Martlock'):dict(sell_price_min=145,buy_price_max=140,reference=140,flow=activity([1500]*7),buy_price_max_date=date,sell_price_min_date=date),
            ('T4_BAG','Lymhurst'):dict(sell_price_min=100,reference=105,sell_price_min_date=date)}
    vol={('T4_BAG','Martlock'):1500}
    rows=m.analyze(cfg,recipes,prices,vol)
    return cfg,prices,rows

class Saida(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)
        patcher=patch.multiple(m,CACHE_DB=folder/'db',CATALOG=folder/'items',NAMES=folder/'names')
        patcher.start();self.addCleanup(patcher.stop)
        weight=patch.object(m.hist,'WEIGHTS',{})
        weight.start();self.addCleanup(weight.stop)

    def test_compatibilidade_snapshot(self):
        import zlib
        data=dict(rows=[dict(item='Poção',qty=i) for i in range(513)],prices=[],cfg={'a':True},volumes=None)
        self.assertEqual(zlib.decompress(m.packed(data)),zlib.decompress(m.pack_snapshot(data)))

    def test_frequencia(self):
        self.assertEqual(activity([140]*7)['label'],'Alta')
        self.assertEqual(activity([1500]*7)['label'],'Muito alta')
        self.assertIsNone(activity([0]*7))
        self.assertEqual(activity([0]*6+[90000])['label'],'Poucos dados')
        self.assertEqual(activity([100]*4+[0]*3)['rate'],0)
        self.assertEqual(activity([200]*4+[50]*3)['change'],-75)
        self.assertLess(activity([10]*6+[900000])['rate'],12)

    def test_payload(self):
        def source(city,q,units):
            return dict(item_id='T4_BAG',location=city,quality=q,data=[
                dict(timestamp=stamp(i),item_count=units if i else 1000000,avg_price=100) for i in range(9)])
        h=source('Martlock',1,30)
        data=dict(prices=[],history=[h,h,source('Martlock',2,6),source('Thetford',1,240),
            dict(source('Martlock',1,99999),_display_only=True),dict(source('Martlock',2,99999),_display_only=True)])
        p,v,_=m.market_from_payload(m.DEFAULT,{'T4_BAG'},data,[])
        self.assertEqual(v['T4_BAG','Martlock'],30)
        self.assertEqual(v['T4_BAG','Thetford'],240)
        self.assertEqual(p['T4_BAG','Martlock']['quality_quotes']['2']['flow']['avg'],6)

    def test_valuation(self):
        m.CATALOG.write_text(json.dumps({'items':{'equipmentitem':[dict({'@uniquename':'T4_BAG',
            'craftingrequirements':{'@craftingfocus':'858','craftresource':[
            {'@uniquename':'T4_CLOTH','@count':'8'},{'@uniquename':'T4_LEATHER','@count':'8'}]}})],
            'simpleitem':[{'@uniquename':item,'@itemvalue':'16'} for item in ['T4_CLOTH','T4_LEATHER']]}}))
        recipe=m._catalog()[0]['T4_BAG'][0]
        self.assertEqual(recipe['value'],256)
        self.assertEqual(recipe['cat'],'bags')
        self.assertAlmostEqual(m.rrr(m.DEFAULT,recipe,'Brecilien',False),33/133)
        self.assertAlmostEqual(m.rrr(m.DEFAULT,recipe,'Brecilien',True),92/192)
        self.assertAlmostEqual(m.rrr(m.DEFAULT,dict(recipe,ref=True,cat='CLOTH'),'Lymhurst',False),58/158)

    def test_taxa_e_retorno(self):
        cfg=dict(m.DEFAULT,estacoes={'Caerleon':{'craft':500,'refino':100}})
        r=dict(id='T4_MEAL_SALAD',cat='food',ref=False,value=192,out=10,silver=4)
        self.assertAlmostEqual(dm.station(cfg,r,'Caerleon')[0],1084)
        self.assertAlmostEqual(dm.station(cfg,dict(r,ref=True),'Caerleon')[0],220)
        self.assertEqual(dm.station(cfg,dict(r,id='T2_CLOTH'),'Lymhurst')[0],4)
        self.assertEqual(dm.station(cfg,r,'Brecilien')[1],400)

    def test_classificacao(self):
        cfg,p,rows=trade_data()
        r=next(r for r in rows if r['method']=='Ordem')
        self.assertEqual(r['rating'],'Conferir')
        self.assertAlmostEqual(r['safe'],(140*.935*.97-103)*r['qty'])
        for changes in [dict(roi=200),dict(risk_notes=['Divergência']),dict(flow=activity([1]*7)),
                        dict(price_time=time.time()-86400),dict(flow=None),dict(flow=activity([0]*6+[2000]))]:
            sample=dict(r,depth_report={'qty':10},depth='Compra observada',**changes)
            dm.assess(sample,cfg,time.time())
            self.assertNotEqual(sample['rating'],'Priorizar')
        self.assertEqual(dm.allowed_units(cfg,activity([100]*7),100,1),45)
        self.assertEqual(dm.allowed_units(cfg,None,None,5),5)
        self.assertEqual(dm.allowed_units(dict(cfg,exigir_volume=True),None,None,5),0)
        self.assertEqual(dm.priority({'priority':[1,2,3]}),(1,2,3))

    def test_orderbook(self):
        cfg,p,rows=trade_data()
        date=datetime.now(timezone.utc).isoformat()
        def level(price,n):return dict(price=price,amount=n,updated_at=date)
        payload=[dict(item_id='T4_BAG',quality=1,city='Lymhurst',sell=[level(100,200)],buy=[]),
                 dict(item_id='T4_BAG',quality=1,city='Martlock',sell=[level(145,230)],buy=[level(140,80),level(80,300)])]
        book=m.parse_books(payload,{'T4_BAG'},m.CITIES,6)
        m.automatic_depth(cfg,rows,p,fetch=lambda *_:book)
        r=next(r for r in rows if r['method']=='Direta')
        self.assertEqual(r['qty'],80)
        self.assertEqual(r['rating'],'Priorizar')
        self.assertTrue(r['safe']<r['total'])
        dm.assess(r,dict(cfg,lucro_minimo=100000),time.time())
        self.assertEqual(r['rating'],'Conferir')

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_tela_saida(self):
        cfg,prices,rows=trade_data()
        with patch.object(m.App,'request_tree_icon'),patch.object(m.App,'request_icon'),patch.object(m.IntegratedCapture,'start'),patch.object(m.App,'restore_snapshot'):
            app=m.App()
            self.addCleanup(app.close)
            app.rows=rows
            app.last_cfg=cfg
            app.last_prices=prices
            app.refresh()
            self.assertEqual(len(app.filtered),2)
            app.unique_routes.set(True);app.refresh()
            self.assertEqual(len(app.filtered),1)
            r=app.filtered[0]
            self.assertEqual(app.sheet_labels(r,'demand'),('Muito alta',))
            app.open_detail(r,'demand')
            app.update_idletasks()
            self.assertEqual(app.detail_tab_label,'Saída')
            app.close_detail()
