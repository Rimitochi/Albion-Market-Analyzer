"""Regressões de navegação, canvas virtual e captura sem bloquear Tk."""
import os
import sys
import tempfile
import time
import threading
import copy
import json
from datetime import datetime,timezone
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import main as m
from viewport import row_range, columns_in_view
from testes_demanda import trade_data

class Performance(unittest.TestCase):
    def test_visible_rows(self):
        self.assertEqual(row_range(100,57,0,570),(0,12))
        self.assertEqual(row_range(100,57,5130,570),(88,100))
        self.assertEqual(row_range(0,57,100,570),(0,0))
        self.assertEqual(row_range(100,57,123,1),(0,5))

    def test_visible_columns(self):
        cols=[(str(i),str(i),100) for i in range(36)]
        left=columns_in_view(cols,0,800)
        right=columns_in_view(cols,3000,600)
        self.assertEqual(left[0],('0','0',100,0))
        self.assertEqual(right[-1],('35','35',100,3500))
        self.assertLess(len(left),12)
        self.assertLess(len(right),12)
        self.assertTrue(all(x==int(k)*100 for k,_,_,x in right))

    def test_capture_busy_does_not_wait_or_discard_changes(self):
        c=m.IntegratedCapture();c.changed={('west','T4_BAG',1),('east','T5_BAG',1)}
        with c.lock:
            self.assertIsNone(c.ui_snapshot('west'))
        frame=c.ui_snapshot('west')
        self.assertEqual(frame[10],{'T4_BAG'})
        self.assertEqual(c.changed,{('east','T5_BAG',1)})
        self.assertEqual(c.ui_snapshot('west')[10],set())

    def test_database_schema_reuse_preserves_history(self):
        with tempfile.TemporaryDirectory() as d, patch.object(m,'CACHE_DB',Path(d)/'abc.sqlite3'), patch.object(m.hist,'setup',wraps=m.hist.setup) as setup:
            with m.db_session() as db:
                db.execute("INSERT INTO ama_auto_sessions VALUES (?,?,?,?)",('one','west',1,'{}'))
            for _ in range(20):
                with m.db_session() as db:self.assertEqual(db.execute('SELECT session FROM ama_auto_sessions').fetchone(),('one',))
            self.assertEqual(setup.call_count,1)

    def test_live_merge_empty_does_not_rebuild(self):
        old={('T4_BAG','Martlock'):{}}
        with patch.object(m,'local_price_records') as query,patch.object(m,'attach_quality_prices') as attach:
            current, touched=m.live_merge(m.DEFAULT,old,set(),check_expiry=False)
            self.assertIs(current,old);self.assertFalse(touched)
            query.assert_not_called();attach.assert_not_called()

    def test_partial_analysis_same_profit_and_transitive_inputs(self):
        cfg,p,_=trade_data()
        cfg=dict(cfg,cidades_producao=['Martlock'])
        stamp=datetime.now(timezone.utc).isoformat()
        def recipe(uid,cat,mat,ref=False):
            return dict(id=uid,recipe=0,cat=cat,out=1,mats=mat,fixed={},focus=10,ref=ref,value=50,silver=0)
        recipes={'T4_BAG':[recipe('T4_BAG','bags',{'T4_CLOTH':2})],
                 'T4_CLOTH':[recipe('T4_CLOTH','CLOTH',{'T4_FIBER':2},True)],
                 'T4_FIBER':[dict(market_only=True,cat='other',ref=False)]}
        recipes.update({f'T4_TEST_{i}':[dict(market_only=True,cat='other')] for i in range(50)})
        for uid,price in [('T4_CLOTH',20),('T4_FIBER',5)]:
            p[uid,'Lymhurst']=dict(sell_price_min=price,sell_price_min_date=stamp,reference=price)
        for uid in recipes:
            if uid.startswith('T4_TEST'):p[uid,'Lymhurst']=dict(sell_price_min=3,reference=3,sell_price_min_date=stamp)
        p['T4_BAG','Martlock']['quality_quotes']={'2':dict(buy_price_max=200,buy_price_max_date=stamp,reference=200)}
        p['T4_BAG','Lymhurst']['quality_quotes']={'2':dict(sell_price_min=100,sell_price_min_date=stamp,reference=100)}
        full=m.analyze(cfg,recipes,p,{})
        with patch.object(m,'PriceGuard',wraps=m.PriceGuard) as guard:
            part=m.analyze(cfg,recipes,p,{},targets=['T4_BAG'])
        self.assertEqual(part,[r for r in full if r['uid']=='T4_BAG'])
        self.assertTrue(any(r['op'].startswith('Refinar + craft') for r in part))
        used=guard.call_args_list[0].args[0]
        self.assertEqual({uid for uid,city in used},{'T4_BAG','T4_CLOTH','T4_FIBER'})

    def test_depth_preview_is_immutable(self):
        cfg,p,preview=trade_data();before=copy.deepcopy(preview)
        book=m.OrderBooks();book['T4_BAG','Lymhurst']={'sell':[(100,200,'Lymhurst')],'buy':[]}
        book['T4_BAG','Martlock']={'sell':[(145,200,'Martlock')],'buy':[(140,80,'Martlock')]}
        actual=list(preview);expected=copy.deepcopy(preview)
        m.automatic_depth(cfg,actual,p,fetch=lambda *_:book,copy_selected=True)
        m.automatic_depth(cfg,expected,p,fetch=lambda *_:book)
        self.assertEqual(preview,before)
        self.assertEqual(actual,expected)

    def test_sqlite_read_does_not_wait_write_mutex(self):
        with tempfile.TemporaryDirectory() as d, patch.object(m,'CACHE_DB',Path(d)/'db'):
            with m.db_session() as db:db.execute('SELECT 1')
            done=threading.Event();results=[]
            def read():
                results.append(m.archive_quotes(m.DEFAULT,{'T4_BAG'},{}))
                results.append(m.local_price_records(m.DEFAULT,{'T4_BAG'}))
                done.set()
            with m._CACHE_LOCK:
                t=threading.Thread(target=read);t.start()
                self.assertTrue(done.wait(2))
            t.join(2)
            self.assertEqual(results,[{},{}])

    def test_tracking_queue_and_first_purchase_transaction(self):
        c=m.IntegratedCapture();meta=(time.time(),json.dumps({'key':'trade'}))
        with c.lock:
            c.request_tracking('a',{'T4_BAG':1},'west',meta)
            self.assertIsNone(c.actions.session)
        c.ui_snapshot('west')
        self.assertEqual(c.actions.session,'a')
        self.assertEqual(c.actions.session_meta,meta)
        with tempfile.TemporaryDirectory() as d, patch.object(m,'CACHE_DB',Path(d)/'db'):
            m.ama_store_purchase('a','one',('west','Martlock'),'T4_BAG',1,2,20000,'1',time.time(),session_meta=meta)
            with m.db_session() as db:
                self.assertEqual(db.execute('SELECT operation FROM ama_auto_sessions WHERE session=?',('a',)).fetchone(),(meta[1],))
                self.assertEqual(len(m.hist.rows(db,'west')),1)

    def test_large_filter_model_and_cancel(self):
        from testes_filtros import sample
        from filtros import Rule
        rows=[sample(i) for i in range(10000)]
        view=m.MarketView({'T4_BAG':'Bolsa'},{},{})
        params=('bolsa','Todas','Todas','Todos','Lucro lote','Todos','Todas',None,'Todas',False,False)
        base,result,_=view.filter(rows,params,{'total':Rule(None,1000000,2000000)},('qty',True))
        self.assertEqual(len(base),10000)
        self.assertEqual((len(result),result[0]['qty'],result[-1]['qty']),(1001,2000,1000))
        flag=threading.Event();flag.set()
        self.assertIsNone(view.filter(rows,params,{},None,flag))

    def test_legacy_snapshot_streaming_and_cancellation(self):
        from testes_filtros import sample
        rows=[dict(sample(i),detail='Preço cotado — produção e refino '+str(i//40),
                   flow={'counts':[None,1,2,3,4,5,6],'avg':3.12}) for i in range(2500)]
        # Normal JSON representation, previously saved by Auto18 or Auto19+.
        payload=dict(rows=rows,previous={'a':-1.23e17,'b':None,'c':0.000045},prices=[['T4_BAG','Martlock',{'a':1}]],
                     volumes=None,n=len(rows),names={'T4_BAG':'Bolsa do mestre'},cfg=m.DEFAULT)
        expected=json.loads(json.dumps(payload))
        for blob in (m.packed(payload),m.pack_snapshot(payload)):
            self.assertEqual(m.unpack_snapshot(blob,chunk_size=47),expected)
            self.assertEqual(m.unpack_snapshot(blob),expected)
        flag=threading.Event();flag.set()
        self.assertIsNone(m.unpack_snapshot(m.packed(payload),flag))
        with self.assertRaises(ValueError):m.unpack_snapshot(m.packed(payload)[:-3])

    def test_large_snapshot_preserves_values_and_metadata(self):
        from testes_filtros import sample
        rows=[dict(sample(i),uid='T4_BAG_'+str(i//50),detail='Custo e venda • '*40) for i in range(65000)]
        blob=m.pack_snapshot({'rows':rows,'previous':{'a':1},'prices':[],'volumes':None})
        loaded=m.unpack_snapshot(blob)['rows']
        self.assertEqual(len(loaded),65000)
        self.assertEqual(loaded[0],json.loads(json.dumps(rows[0])))
        self.assertEqual(loaded[-1],json.loads(json.dumps(rows[-1])))
        reps,count=m.market_ui_meta(loaded)
        self.assertEqual(reps,{'other':'T4_BAG_0'});self.assertEqual(count,0)
        self.assertIs(loaded[0]['detail'],loaded[1]['detail'])

    def test_cancel_timers_does_not_delete_child_commands(self):
        import tkinter as tk
        root=tk.Tcl()
        child=tk.Misc()
        child.tk=root.tk
        child._tclCommands=[]
        called=[]
        timer=child.after(1000,lambda:called.append(True))
        script=root.tk.splitlist(root.tk.call('after','info',timer))[0]
        m.cancel_tk_timers(root.tk)
        self.assertEqual(root.tk.splitlist(root.tk.call('after','info')),())
        self.assertIn(script,child._tclCommands)
        self.assertTrue(root.tk.call('info','commands',script))
        # Widget destruction may now delete its own command without TclError.
        child.destroy()
        self.assertFalse(root.tk.call('info','commands',script))
        self.assertFalse(called)

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_tk_recovers_delivery_and_capture_lock(self):
        with tempfile.TemporaryDirectory() as d,patch.multiple(m,ROOT=Path(d),CONFIG=Path(d)/'config.json',CACHE_DB=Path(d)/'db'),patch.object(m.App,'request_tree_icon'),patch.object(m.App,'request_icon'),patch.object(m.IntegratedCapture,'start'),patch.object(m.App,'restore_snapshot'):
            m._CANCEL.set() # simulate an already-closed previous app
            app=m.App();done=threading.Event()
            try:
                self.assertFalse(m._CANCEL.is_set())
                self.assertFalse(app.live_enabled.get()) # no full-market recalc when idle
                with patch.object(app,'apply_purchase_view',side_effect=RuntimeError('synthetic callback')):
                    app.messages.put(('purchase_view',None))
                    app.messages.put(('status','recuperado'))
                    end=time.monotonic()+3
                    while time.monotonic()<end:
                        app.update();time.sleep(.02)
                        if app.status.get()=='recuperado':break
                    self.assertEqual(app.status.get(),'recuperado')
                self.assertTrue((Path(d)/'ama_ui_errors.log').exists())
                app.capture.lock.acquire()
                try:
                    t=time.monotonic();app.pause_capture();app.toggle_capture()
                    self.assertLess(time.monotonic()-t,.5)
                    app.after(1,done.set);app.update();time.sleep(.02);app.update()
                    self.assertTrue(done.is_set())
                finally:app.capture.lock.release()
                end=time.monotonic()+3
                while app._capture_control_busy and time.monotonic()<end:
                    app.update();time.sleep(.02)
                self.assertFalse(app._capture_control_busy)
                self.assertTrue(app.capture.enabled)
            finally:app.close()

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_large_filter_latest_request_does_not_block_tk(self):
        from testes_filtros import sample
        with tempfile.TemporaryDirectory() as d,patch.multiple(m,ROOT=Path(d),CONFIG=Path(d)/'config.json',CACHE_DB=Path(d)/'db'),patch.object(m.App,'request_tree_icon'),patch.object(m.App,'request_icon'),patch.object(m.IntegratedCapture,'start'),patch.object(m.App,'restore_snapshot'):
            app=m.App();entered=threading.Event();release=threading.Event()
            original=m.MarketView.filter
            def delayed(view,*args,**kw):
                entered.set();release.wait(3)
                return original(view,*args,**kw)
            try:
                app.rows=[sample(i) for i in range(6000)]
                with patch.object(m.MarketView,'filter',delayed):
                    app.refresh()
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(app._filter_running)
                    pulses=[];app.after(1,lambda:pulses.append(1))
                    app.search.set('naoexiste');app.refresh()
                    time.sleep(.015);app.update()
                    self.assertTrue(pulses)
                    release.set()
                    end=time.monotonic()+6
                    while app._filter_running and time.monotonic()<end:
                        app.update();time.sleep(.02)
                    self.assertFalse(app._filter_running)
                    self.assertEqual(app.filtered,[])
            finally:release.set();app.close()

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_nav_and_canvas_small_window(self):
        cfg,prices,rows=trade_data()
        with tempfile.TemporaryDirectory() as d, patch.multiple(m,ROOT=Path(d),CONFIG=Path(d)/'config.json',CACHE_DB=Path(d)/'cache.db'),patch.object(m.App,'request_tree_icon'),patch.object(m.App,'request_icon'),patch.object(m.IntegratedCapture,'start'),patch.object(m.App,'restore_snapshot'):
            app=m.App()
            try:
                app.geometry('1080x640+0+0');app.deiconify();app.update()
                app.rows=rows*60
                app.last_cfg=cfg;app.last_prices=prices
                app.refresh()
                app.update();app.update_idletasks()
                button=app.avalon_panel.button
                self.assertEqual(button.winfo_manager(),'pack')
                self.assertTrue(button.winfo_ismapped(),f'root={app.winfo_ismapped()} geom={app.geometry()} side={button.master.winfo_geometry()} button={button.winfo_geometry()} order={button.master.pack_slaves()}')
                self.assertLess(button.winfo_y()+button.winfo_height(),button.master.winfo_height())
                self.assertLess(button.master.pack_slaves().index(button),button.master.pack_slaves().index(app.catnav))
                self.assertEqual(len(app.visible),100)
                self.assertLess(app._viewport_key[1]-app._viewport_key[0],30)
                left=app._viewport_key[2]
                self.assertLess(len(left),len(app.cols))
                self.assertLess(len(app.table.find_all()),1500)
                app.table.yview_moveto(1);app.update();app.update_idletasks()
                self.assertEqual(app._viewport_key[1],100)
                app.scroll_x('moveto',1);app.update();app.update_idletasks()
                self.assertNotEqual(app._viewport_key[2],left)
                self.assertIn(app.cols[-1][0],app._viewport_key[2])
                app.avalon_panel.open();app.update_idletasks()
                self.assertEqual(len(app.avalon_panel.records),400)
                self.assertEqual(len(app.avalon_panel.tree.get_children()),400)
                app.avalon_panel.hide()
            finally:app.close()

if __name__=='__main__':unittest.main()
