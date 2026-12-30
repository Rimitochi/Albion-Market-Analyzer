"""Testes de consulta estática, calibração e biblioteca offline."""
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from threading import Event
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import os
import sys
import time
import unittest

from PIL import Image, ImageDraw, ImageFont
import avalon as av
import avalon_windows as win
import avalon_vision as vision
from avalon_auto import HoverGate, Calibration, Drafts, title_key, plausible_unknown

class AvalonAuto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=av.read_catalog()

    def test_hover_estavel_clique(self):
        a=HoverGate()
        self.assertFalse(a.feed(33,(100,300,False),0))
        self.assertFalse(a.feed(33,(104,305,False),.25))
        self.assertTrue(a.feed(33,(105,306,False),.36))
        self.assertFalse(a.feed(33,(100,300,False),.9))
        self.assertTrue(a.feed(33,(100,300,False),1.21))
        self.assertTrue(a.feed(33,(100,300,False),2.61))
        self.assertFalse(a.feed(33,(100,300,False),5))
        self.assertFalse(a.feed(33,(100,300,True),5.1))
        self.assertTrue(a.feed(33,(100,300,False),5.24))
        self.assertFalse(a.feed(33,(300,100,False),5.6))
        self.assertFalse(a.feed(33,(300,100,False),6.5,available=False))
        self.assertTrue(a.feed(33,(300,100,False),6.6))
        self.assertFalse(a.feed(None,None,8))
        self.assertFalse(a.feed(34,(300,100,False),8.1))

    def test_hover_success_and_stale_cursor(self):
        a=HoverGate()
        a.feed(5,(100,300,False),0)
        self.assertTrue(a.feed(5,(100,300,False),.4))
        a.mark_success(5,(100,300,False))
        self.assertFalse(a.feed(5,(100,300,False),3))
        self.assertFalse(a.feed(5,(200,300,False),3.2))
        self.assertFalse(a.matches(5,(100,300,False)))
        a.mark_success(5,(100,300,False))
        self.assertTrue(a.feed(5,(200,300,False),3.6))
        self.assertFalse(a.matches(6,(200,300,False)))

    def test_titulo_sem_adivinhacao(self):
        self.assertEqual(title_key('Ouyos - Aoeuam',self.base),'ouyosaoeuam')
        self.assertIsNone(title_key('Você viu Ouyos-Aoeuam agora',self.base))
        self.assertIsNone(title_key('Casitos-Alieam\nOuyos-Aoeuam',self.base))
        self.assertIsNone(title_key('Ouyos-Aoeuarn',self.base))
        self.assertEqual(plausible_unknown('Novo-Mapa',self.base),'Novo-Mapa')
        self.assertEqual(plausible_unknown('Ouyos-Aoeuam',self.base),'')

    def test_calibracao_persistida(self):
        image=Image.new('RGB',(1920,1080),(23,42,90))
        cal=Calibration.make(image.size,(.3,.8,.7,.9),(.1,.1,.9,.8))
        self.assertEqual(cal.region(image,'title').size,(768,108))
        self.assertEqual(cal.region(image,'crop').size,(1536,756))
        self.assertFalse(cal.compatible(Image.new('RGB',(1280,720))))
        with self.assertRaises(ValueError):cal.region(Image.new('RGB',(1280,720)),'title')
        with self.assertRaises(ValueError):Calibration.make(image.size,(.6,.8,.3,.9))
        with TemporaryDirectory() as d:
            cal.save(d);self.assertEqual(Calibration.load(d),cal)

    def test_imagem_maior_e_historico(self):
        with TemporaryDirectory() as d:
            a=av.Archive(d)
            key=a.update('Novo-Mapa',image=Image.new('RGB',(800,600),(255,0,0)),prefer_larger=True)
            a.update('Novo-Mapa',image=Image.new('RGB',(400,300),(0,255,0)),prefer_larger=True)
            self.assertEqual(av.safe_image(a.path(key)).size,(800,600))
            self.assertEqual(av.safe_image(a.path(key)).getpixel((0,0)),(255,0,0))
            a.update('Novo-Mapa',image=Image.new('RGB',(1000,800),(0,0,255)),prefer_larger=True)
            self.assertEqual(av.safe_image(a.path(key)).size,(1000,800))
            self.assertEqual(av.Archive(d).local[key]['captures'],3)

    def test_automatic_reopen_is_write_once(self):
        with TemporaryDirectory() as d:
            a=av.Archive(d)
            original=Image.new('RGB',(640,420),(50,60,70))
            key,created=a.save_first('Novo-Mapa',original)
            self.assertTrue(created)
            png=a.path(key).read_bytes();index=a.index.read_bytes()
            for i in range(25):
                current,replaced=a.save_first('Novo-Mapa',Image.new('RGB',(850,620),(i,0,0)))
                self.assertEqual(current,key);self.assertFalse(replaced)
            self.assertEqual(a.path(key).read_bytes(),png)
            self.assertEqual(a.index.read_bytes(),index)

    def test_draft_deduplication_and_different_name(self):
        with TemporaryDirectory() as d:
            drafts=Drafts(d);image=Image.new('RGB',(640,420),(50,60,70))
            key,created=drafts.add_unique(image,'Novo-Mapa')
            self.assertTrue(created)
            for _ in range(20):self.assertEqual(drafts.add_unique(image,'Novo-Mapa'),(key,False))
            self.assertEqual(len(drafts.keys()),1)
            self.assertTrue(drafts.add_unique(image,'Outro-Mapa')[1])
            self.assertEqual(len(drafts.keys()),2)
            self.assertFalse(drafts.add_unique(image,'')[1])

    def test_pendentes(self):
        with TemporaryDirectory() as d:
            drafts=Drafts(d)
            key=drafts.add(Image.new('RGB',(320,240),(12,13,14)),'Novo-Mapa')
            self.assertEqual(Drafts(d).keys(),[key])
            img,name=Drafts(d).load(key)
            self.assertEqual((img.size,name),((320,240),'Novo-Mapa'))
            drafts.remove(key);self.assertEqual(drafts.keys(),[])

    def test_biblioteca_400_retomavel(self):
        buf=BytesIO();Image.new('RGB',(20,15),(50,90,120)).save(buf,format='WEBP');raw=buf.getvalue()
        progress=Mock()
        def fetch(row,cache_path=None,timeout=8):
            self.assertIsNotNone(cache_path)
            av.atomic_write(cache_path,lambda p:p.write_bytes(raw))
            return av.safe_image(BytesIO(raw))
        with TemporaryDirectory() as d,patch.object(av,'remote_image',side_effect=fetch) as download:
            rows=list(self.base.values())
            result=av.download_library(rows,d,Event(),progress,interval=0)
            self.assertEqual((result['available'],result['failed'],download.call_count),(400,0,400))
            sample=av.reference_path(rows[0],d);self.assertEqual(sample.read_bytes(),raw)
            download.reset_mock()
            result=av.download_library(rows,d,Event(),progress,interval=0)
            self.assertEqual(result['available'],400);download.assert_not_called()
            self.assertEqual(av.reference_image(rows[0],d).size,(20,15))

    def test_biblioteca_retorno_429(self):
        with TemporaryDirectory() as d,patch.object(av,'remote_image',side_effect=HTTPError('https://raw.githubusercontent.com',429,'Too Many Requests',{},None)) as download:
            result=av.download_library(self.base.values(),d,Event(),Mock(),interval=0)
            self.assertEqual(download.call_count,1)
            self.assertIn('Limite',result['stopped'])

    @unittest.skipUnless(sys.platform=='win32','OCR real no Windows')
    def test_ocr_reutilizado_windows(self):
        font=ImageFont.truetype(str(Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/'arial.ttf'),54)
        one=Image.new('RGB',(800,190),'white')
        ImageDraw.Draw(one).text((20,45),'Ouyos-Aoeuam',font=font,fill='black')
        try:baseline=win.recognize(one)
        except RuntimeError as exc:self.skipTest(str(exc))
        self.assertIn('ouyosaoeuam',av.exact_names(baseline,self.base))
        session=win.OCRSession()
        try:
            start=time.perf_counter();text=session.read(one);first=time.perf_counter()-start
            self.assertEqual(title_key(text,self.base),'ouyosaoeuam')
            process=session.process
            two=Image.new('RGB',(800,190),'white')
            ImageDraw.Draw(two).text((20,45),'Casitos-Alieam',font=font,fill='black')
            start=time.perf_counter();text=session.read(two);second=time.perf_counter()-start
            self.assertEqual(title_key(text,self.base),'casitosalieam')
            self.assertIs(process,session.process)
            print(f'OCR Avalon: inicialização {first:.3f}s; consulta seguinte {second:.3f}s')
        finally:session.close()

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_consulta_e_captura_sem_perder_filtros(self):
        import tkinter as tk
        from tkinter import ttk
        from painel_avalon import AvalonPanel
        with TemporaryDirectory() as d:
            root=tk.Tk()
            p=AvalonPanel(root,ttk.Frame(root),d)
            try:
                p.open();root.update_idletasks()
                p.blue_only();self.assertEqual(len(p.tree.get_children()),222)
                # Um destino sem baú azul ainda pode ser exibido sem retirar o filtro.
                target=next(k for k,row in self.base.items() if row['chests']['blue']==0)
                p.cache[target]=Image.new('RGB',(20,20))
                p.show_portal(target)
                self.assertEqual(p.selected,target)
                self.assertEqual(p.content.get(),'Baú Azul')
                self.assertEqual(len(p.tree.get_children()),222)
                # Resultado de N sem calibração salva sem modal e mantém filtros.
                p.auto_save.set(True)
                image=Image.new('RGB',(640,420),(50,60,70))
                key='ouyosaoeuam'
                p.apply_map_reading(vision.MapReading(image,key,'','Nome confirmado'))
                self.assertTrue(p.archive.has(key))
                self.assertEqual(av.safe_image(p.archive.path(key)).size,(640,420))
                self.assertEqual(p.content.get(),'Baú Azul')
                p.apply_map_reading(vision.MapReading(image,None,'Novo-Mapa','Revisar'))
                self.assertEqual(len(p.drafts.keys()),1)
                p.review_draft()
                self.assertEqual(p.review_name.get(),'Novo-Mapa')
                p.review_save()
                self.assertTrue(p.archive.has('novomapa'))
                self.assertEqual(len(p.drafts.keys()),0)
                keys=[p.drafts.add(image,'') for _ in range(3)]
                p.review_list_refresh();p.review_tree.selection_set(*keys[:2]);p.review_choose()
                with patch('painel_avalon.messagebox.askyesno',return_value=True):p.review_delete()
                self.assertEqual(p.drafts.keys(),keys[2:])
            finally:
                p.shutdown();root.destroy()
