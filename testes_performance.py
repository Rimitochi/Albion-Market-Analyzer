"""Regressões de navegação, canvas virtual e captura sem bloquear Tk."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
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
