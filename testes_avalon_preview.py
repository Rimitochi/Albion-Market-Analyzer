"""Regressions for hover confirmations and original non-rectangular cards."""
import os
import sys
import time
import unittest
from unittest.mock import Mock, patch
from PIL import Image, ImageDraw
import avalon as av
import avalon_vision as vision
import avalon_preview as art
from avalon_auto import HoverGate

class PortalPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog=av.read_catalog()
        cls.row=cls.catalog['tebitosodoxlum']

    def test_known_wider_roi_overrides_unknown_compact(self):
        image=Image.new('RGB',(960,540))
        read=Mock(side_effect=['Portal para Zzznovatus-Mappum','Portal para Tebitos-Odoxlum'])
        result=vision.read_portal_details(image,(480,250),self.catalog,read)
        self.assertEqual(result.key,'tebitosodoxlum')
        self.assertEqual(read.call_count,2)

    def test_ocr_typo_gets_alt_contrast_and_never_missing(self):
        image=Image.new('RGB',(960,540))
        read=Mock(side_effect=['Portal para Tebitos-OdoxIum','Portal para Tebitos-OdoxIum','Portal para Tebitos-Odoxlum'])
        result=vision.read_portal_details(image,(480,250),self.catalog,read)
        self.assertEqual(result.key,'tebitosodoxlum')
        read=Mock(return_value='Portal para Tebitos-OdoxIum')
        self.assertIsNone(vision.read_portal_details(image,(480,250),self.catalog,read))
        self.assertEqual(read.call_count,3)

    def test_conflicting_unknowns_are_not_a_result(self):
        image=Image.new('RGB',(960,540))
        read=Mock(side_effect=['Portal para Zzznovatus-Mappum','Portal para Xxxnovatus-Mappum'])
        self.assertIsNone(vision.read_portal_details(image,(480,250),self.catalog,read))

    def test_three_attempts_and_two_consecutive_observations(self):
        gate=HoverGate();cursor=(100,200,False)
        gate.feed(1,cursor,0)
        for now in (.4,1.3,2.7):
            self.assertTrue(gate.feed(1,cursor,now))
            self.assertEqual(gate.confirm_unknown('Zzznovatus-Mappum'),now==2.7)
        gate.mark_success(1,cursor)
        self.assertFalse(gate.feed(1,cursor,5))
        gate.reset();gate.feed(1,cursor,6)
        gate.feed(1,cursor,6.4);self.assertFalse(gate.confirm_unknown('Zzznovatus-Mappum'))
        gate.feed(1,cursor,7.3);self.assertFalse(gate.confirm_unknown('Xxxnovatus-Mappum'))
        gate.feed(1,cursor,8.7);self.assertFalse(gate.confirm_unknown('Zzznovatus-Mappum'))

    def test_movement_and_return_invalidates_old_ocr(self):
        gate=HoverGate();cursor=(100,200,False)
        gate.feed(1,cursor,0);gate.feed(1,cursor,.4)
        token=gate.generation;gate.confirm_unknown('Zzznovatus-Mappum')
        gate.track(1,(260,300,False),.6)
        gate.track(1,cursor,.7)
        self.assertFalse(gate.matches(1,cursor,token))
        self.assertEqual(gate.unknown_count,0)
        gate.feed(1,cursor,1.2)
        self.assertFalse(gate.confirm_unknown('Zzznovatus-Mappum'))

    def test_panel_does_not_report_unknown_before_retry(self):
        from painel_avalon import AvalonPanel
        panel=object.__new__(AvalonPanel)
        panel.hover_gate=HoverGate();panel.status=Mock()
        panel.show_portal_notice=Mock();panel.show_portal=Mock();panel.display_portal_preview=Mock()
        panel.portal_preview_key=None;panel.portal_context=None
        panel.base=self.catalog;panel.selected='tebitosodoxlum';panel.image=Image.new('RGB',(20,20))
        cursor=(100,200,False);gate=panel.hover_gate
        gate.feed(1,cursor,0)
        with patch('painel_avalon.win.foreground_game',return_value=1),patch('painel_avalon.win.cursor_state',return_value=cursor):
            gate.feed(1,cursor,.4)
            origin=(1,cursor,True,gate.generation)
            panel.apply_portal_reading(vision.PortalReading(None,'Zzznovatus-Mappum'),origin)
            panel.show_portal_notice.assert_not_called()
            gate.feed(1,cursor,1.3)
            panel.apply_portal_reading(vision.PortalReading('tebitosodoxlum','Tebitos-Odoxlum'),origin)
            panel.show_portal.assert_called_once_with('tebitosodoxlum')
            panel.display_portal_preview.assert_called_once_with('tebitosodoxlum')
            panel.show_portal_notice.assert_not_called()
            gate.track(1,(300,310,False),1.5);gate.track(1,cursor,1.6)
            panel.apply_portal_reading(vision.PortalReading('tebitosodoxlum','Tebitos-Odoxlum'),origin)
            self.assertEqual(panel.show_portal.call_count,1)

    def test_counts_are_exact_and_unknown_is_not_zero(self):
        self.assertEqual([c[2] for c in art.chest_counts(self.row)],['1','1','2'])
        self.assertEqual([c[2] for c in art.chest_counts({})],['—','—','—'])
        self.assertEqual([c[2] for c in art.chest_counts({'chests':{'blue':0,'green':2,'four':1,'yellow':3}})],['0','2 + 1×4','3'])

    def test_spot_legend_keeps_resource_size_and_quantity_separate(self):
        self.assertEqual(art.spot_chips(self.catalog['soritosavamsum']),(('wood','G'),('hide','P')))
        self.assertEqual(art.spot_chips(self.catalog['fieitesunavtum']),(('fiber','G'),('ore','P×2')))
        self.assertEqual(art.spot_chips(self.row),(('fiber','G'),('wood','P'),('fiber','P')))
        self.assertEqual(art.spot_chips({'spots':{'big':[],'small':[]}}),(('empty','Nenhum spot'),))
        self.assertEqual(art.spot_chips({}),(('unknown','G —'),('unknown','P —')))
        self.assertEqual(art.spot_chips({'spots':{'big':['hide'],'small':['hide','hide']}}),
                         (('hide','G'),('hide','P×2')))

    def test_spot_counts_match_all_catalogue_maps(self):
        from collections import Counter
        for row in self.catalog.values():
            for size,counts in av.spot_counts(row):
                self.assertEqual(dict(counts),dict(Counter(row['spots']['big' if size=='G' else 'small'])),row['name'])

    def test_spot_legend_wraps_and_preserves_every_chip(self):
        row={'name':'Teste','tier':'T6','spots':{'big':list(av.RESOURCES)*3,'small':list(av.RESOURCES)*2}}
        for width in (224,320,420,640):
            rows,font,icon,gap,line,extra=art._spot_layout(row,width)
            self.assertEqual(tuple((kind,label) for group in rows for kind,label,_ in group),art.spot_chips(row))
            avail=width*2-2*round(width*2*.055)-14*2
            for group in rows:
                self.assertLessEqual(sum(w for _,_,w in group)+gap*(len(group)-1),avail)
            original=self.frame()
            output=art.render_portal_card(original,row,width)
            self.assertEqual(output.width,width)
            self.assertEqual(output.getpixel((0,output.height-3))[3],0)

    def test_spot_cache_key_changes_when_spots_change(self):
        from painel_avalon import AvalonPanel
        row=dict(self.row);updated=dict(row,spots={'big':['hide'],'small':['ore']})
        self.assertNotEqual(AvalonPanel.card_key('test',row,420),AvalonPanel.card_key('test',updated,420))

    def frame(self):
        im=Image.new('RGB',(960,540),(22,31,40))
        d=ImageDraw.Draw(im)
        d.polygon([(480,70),(830,270),(480,470),(130,270)],fill=(225,178,117))
        d.polygon([(480,105),(770,270),(480,435),(190,270)],fill=(58,46,70))
        d.rectangle((465,255,495,285),fill=(10,210,220))
        return im

    def test_framed_map_transparency_and_original_unchanged(self):
        image=self.frame();original=image.tobytes()
        for width in (240,420):
            card=art.render_portal_card(image,self.row,width)
            self.assertEqual(card.width,width)
            self.assertEqual(card.mode,'RGBA')
            self.assertEqual(card.getpixel((0,card.height//4))[3],0)
            self.assertEqual(card.getpixel((width-1,card.height//4))[3],0)
            self.assertGreater(card.getpixel((width//2,card.height//2))[3],240)
            rgb=art.chroma_image(card)
            self.assertEqual(rgb.getpixel((0,card.height//4)),(1,2,3))
            self.assertNotEqual(rgb.getpixel((width//2,card.height//2)),(1,2,3))
        self.assertEqual(image.tobytes(),original)

    def test_rectangular_reference_does_not_drop_corner_markers(self):
        img=Image.new('RGB',(360,240),(60,70,99));d=ImageDraw.Draw(img)
        d.rectangle((0,0,52,42),fill=(255,0,255));d.rectangle((308,198,359,239),fill=(0,255,255))
        source,shaped=art.map_art(img)
        self.assertFalse(shaped);self.assertEqual(source.size,img.size)
        card=art.render_portal_card(img,self.row,420)
        self.assertGreater(sum(1 for r,g,b,a in card.getdata() if r>210 and b>210 and g<40 and a>200),20)
        self.assertGreater(sum(1 for r,g,b,a in card.getdata() if g>210 and b>210 and r<40 and a>200),20)

    def test_gray_bands_and_diamond_reference(self):
        img=Image.new('RGB',(860,440),(130,130,130))
        ImageDraw.Draw(img).polygon([(430,5),(725,220),(430,435),(135,220)],fill=(60,46,80))
        source,shaped=art.map_art(img)
        self.assertTrue(shaped)
        self.assertLess(source.width,610)
        card=art.render_portal_card(img,self.row,420)
        self.assertEqual(card.getpixel((3,90))[3],0)

    def test_one_footer_and_open_top_corners(self):
        source=self.frame()
        for width in (224,420,640):
            card=art.render_portal_card(source,self.row,width)
            self.assertEqual(card.width,width)
            # No rectangular name panel above the map.
            self.assertEqual(card.getpixel((width//5,3))[3],0)
            self.assertEqual(card.getpixel((width*4//5,3))[3],0)
            # The footer and map centre are opaque.
            self.assertGreater(card.getpixel((width//2,card.height-9))[3],240)
            self.assertGreater(card.getpixel((width//2,card.height//2))[3],240)

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_catalog_uses_shared_card_and_can_restore_original(self):
        import tkinter as tk
        from tkinter import ttk
        from tempfile import TemporaryDirectory
        from painel_avalon import AvalonPanel
        with TemporaryDirectory() as folder:
            root=tk.Tk();panel=AvalonPanel(root,ttk.Frame(root),folder)
            try:
                panel.open();panel.capture_enabled.set(False);panel.hover_enabled.set(False)
                panel.selected='tebitosodoxlum';panel.sequence+=1
                source=self.frame();panel.image=source
                panel.draw()
                cache_key=panel.card_key(panel.selected,self.row,640)
                deadline=time.monotonic()+8
                while cache_key not in panel.portal_card_cache and time.monotonic()<deadline:
                    root.update();panel._tick();time.sleep(.02)
                self.assertIn(cache_key,panel.portal_card_cache)
                cached=panel.portal_card_cache[cache_key]
                self.assertIs(cached[0](),source)
                self.assertEqual(cached[1].size,art.render_portal_card(source,self.row,640).size)
                self.assertIsNotNone(panel.photo)
                # Redimensioning uses the same cached render.
                panel.draw()
                self.assertIs(panel.portal_card_cache[cache_key][1],cached[1])
                self.assertFalse(panel.portal_render_busy)
                panel.actual.set(True);panel.draw()
                self.assertEqual((panel.photo.width(),panel.photo.height()),source.size)
                self.assertIs(panel.image,source)
                # Returning to the card reuses its cache.
                panel.actual.set(False);panel.draw()
                self.assertFalse(panel.portal_render_busy)
                self.assertIs(panel.portal_card_cache[cache_key][1],cached[1])
            finally:panel.shutdown();root.destroy()

    @unittest.skipUnless(sys.platform=='win32','Janela transparente Windows')
    def test_windows_popup_color_key_and_noactivate(self):
        import tkinter as tk
        from tkinter import ttk
        from tempfile import TemporaryDirectory
        from painel_avalon import AvalonPanel
        from avalon_windows import IS_WINDOWS
        self.assertTrue(IS_WINDOWS)
        with TemporaryDirectory() as folder:
            root=tk.Tk();p=AvalonPanel(root,ttk.Frame(root),folder)
            try:
                p.open();p.capture_enabled.set(False);p.hover_enabled.set(False);p.floating.set(True)
                p.portal_context=(123,(100,200,False),False,0)
                card=art.render_portal_card(self.frame(),self.row,320)
                with patch('painel_avalon.win.foreground_game',return_value=123),patch('painel_avalon.win.preview_position',return_value=(20,20,320)):
                    p.make_portal_popup(image=card)
                    self.assertIsNotNone(p.portal_preview)
                    self.assertEqual(str(p.portal_preview.attributes('-transparentcolor')),art.TRANSPARENT_KEY)
                    self.assertTrue(p.portal_preview.overrideredirect())
                    self.assertEqual((p.portal_preview.photo.width(),p.portal_preview.photo.height()),card.size)
                    p.close_portal_preview()
                    self.assertIsNone(p.portal_preview)
            finally:p.shutdown();root.destroy()

if __name__=='__main__':unittest.main()
