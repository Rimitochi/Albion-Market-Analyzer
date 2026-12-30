from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont
import avalon as av
import avalon_windows as win

class Avalon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=av.read_catalog()

    def test_catalogo_400(self):
        self.assertEqual(len(self.base),400)
        self.assertEqual(Counter(r['tier'] for r in self.base.values()),{'T4':96,'T6':274,'T8':30})
        self.assertEqual(sum(bool(r['spots']['big']) for r in self.base.values()),248)
        self.assertEqual(sum(bool(r['spots']['small']) for r in self.base.values()),350)
        self.assertEqual(sum(bool(r['chests']['green']) for r in self.base.values()),368)
        self.assertEqual(sum(bool(r['chests']['yellow']) for r in self.base.values()),112)
        self.assertEqual(sum(bool(r['dungeons']['raid']) for r in self.base.values()),6)
        self.assertEqual(sum(bool(r['brecilien']) for r in self.base.values()),10)
        self.assertTrue(all(set(r['spots']['big']+r['spots']['small'])<=set(av.RESOURCES) for r in self.base.values()))
        self.assertTrue((av.ASSETS/'AVALON_ATLAS_LICENSE.txt').is_file())

    def test_filtros(self):
        row=self.base[av.name_key('Casitos-Alieam')]
        self.assertTrue(av.matches(row,'alieam','T4','fiber','Grandes','blue'))
        self.assertFalse(av.matches(row,'alieam','T4','ore','Grandes'))
        self.assertTrue(av.matches(row,'casitos','T4','ore','Pequenos'))
        self.assertFalse(av.matches(row,'casitos','T6'))
        self.assertFalse(av.matches(row,content='Com imagem local',saved=False))
        self.assertTrue(av.matches(row,content='Com imagem local',saved=True))

    def test_ocr_exato(self):
        a=av.name_key('Ouyos-Aoeuam');b=av.name_key('Casitos-Alieam')
        self.assertEqual(av.exact_names('Portal\nOuyos - Aoeuam\nT4',self.base),[a])
        self.assertEqual(av.exact_names('Ouyos',self.base),[])
        self.assertEqual(set(av.exact_names('Ouyos-Aoeuam Casitos Alieam',self.base)),{a,b})
        self.assertEqual(av.exact_names('Ouyos-Aoeuarn',self.base),[])
        self.assertEqual(av.exact_names('Quaent Al Vynsum',self.base),[av.name_key('Quaent-Al-Vynsum')])

    def test_acervo_local(self):
        with TemporaryDirectory() as d:
            image=Image.new('RGB',(1920,1080),(10,80,150))
            a=av.Archive(d)
            key=a.update('Ouyos-Aoeuam',tier='T4',notes='T5 madeira',image=image)
            self.assertEqual(a.path(key).suffix,'.png')
            self.assertEqual(a.path(key).parent,Path(d)/'avalon')
            loaded=av.Archive(d)
            self.assertEqual(loaded.local[key]['notes'],'T5 madeira')
            img=av.safe_image(loaded.path(key));self.assertEqual(img.size,(1920,1080));self.assertEqual(img.getpixel((100,100)),(10,80,150))
            unknown=a.update('Exemplo-Novo',tier='T8',image=image)
            self.assertEqual(len(a.records(self.base)),401)
            self.assertEqual(a.records(self.base)[unknown]['tier'],'T8')
            self.assertEqual(av.spot_summary(a.records(self.base)[unknown],'big'),'Desconhecidos')
            with self.assertRaises(ValueError):a.update('../arquivo',image=image)

    def test_url_e_imagem(self):
        buf=BytesIO();Image.new('RGB',(40,30)).save(buf,format='WEBP')
        response=Mock()
        response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        response.geturl.return_value=av.MAP_URL+'ouyos-aoeuam.webp'
        response.read.return_value=buf.getvalue()
        with patch.object(av,'urlopen',return_value=response) as fetch:
            self.assertEqual(av.remote_image(self.base['ouyosaoeuam']).size,(40,30))
            self.assertEqual(fetch.call_args.args[0].full_url,response.geturl.return_value)
            response.geturl.return_value='https://example.com/test.webp'
            with self.assertRaises(ValueError):av.remote_image(self.base['ouyosaoeuam'])
        with self.assertRaises(Exception):av.safe_image(BytesIO(b'not an image'))

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_janela(self):
        import tkinter as tk
        from tkinter import ttk
        from painel_avalon import AvalonPanel
        with TemporaryDirectory() as d:
            root=tk.Tk()
            try:
                panel=AvalonPanel(root,ttk.Frame(root),d)
                panel.open()
                root.update_idletasks()
                self.assertEqual(len(panel.tree.get_children()),400)
                self.assertEqual(panel.capture_enabled.get(),win.IS_WINDOWS)
                self.assertEqual(panel.auto_save.get(),win.IS_WINDOWS)
                self.assertEqual(panel.hover_enabled.get(),win.IS_WINDOWS)
                panel.tier.set('T8')
                self.assertEqual(len(panel.tree.get_children()),30)
                panel.clear_filters()
                panel.review(Image.new('RGB',(200,120),(90,70,40)))
                with patch('painel_avalon.simpledialog.askstring',return_value='Novo-Mapa'):
                    panel.save_capture()
                self.assertTrue(panel.archive.has('novomapa'))
                self.assertEqual(len(panel.tree.get_children()),401)
                self.assertEqual(panel.image.size,(200,120))
                panel.hide();self.assertFalse(panel.capture_enabled.get())
                self.assertIsNone(panel.tick_id)
            finally:
                root.destroy()

    def test_ocr_local_contrato(self):
        image=Image.new('RGB',(80,50))
        with patch.object(win,'IS_WINDOWS',True),patch.object(win.subprocess,'CREATE_NO_WINDOW',0,create=True),patch.object(win.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=b'Ouyos-Aoeuam',stderr=b'')) as run:
            self.assertEqual(win.recognize(image),'Ouyos-Aoeuam')
            args=run.call_args
            self.assertEqual(args.kwargs['timeout'],20)
            self.assertIn('-EncodedCommand',args.args[0])
            self.assertIn('AMA_OCR_IMAGE',args.kwargs['env'])
            self.assertFalse(Path(args.kwargs['env']['AMA_OCR_IMAGE']).exists())

    @unittest.skipUnless(sys.platform=='win32','OCR nativo do Windows')
    def test_ocr_windows(self):
        img=Image.new('RGB',(760,180),'white')
        font=ImageFont.truetype(str(Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/'arial.ttf'),54)
        ImageDraw.Draw(img).text((20,40),'Ouyos-Aoeuam',fill='black',font=font)
        try:result=win.recognize(img)
        except RuntimeError as exc:
            # Windows Server de CI pode não ter capacidade de OCR de idioma.
            # É uma capacidade opcional; a importação/busca manual continua disponível.
            self.skipTest(str(exc))
        self.assertIn('ouyosaoeuam',av.exact_names(result,self.base))
