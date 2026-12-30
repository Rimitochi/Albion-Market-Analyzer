"""Regressão de recorte, OCR e centralização com imagens geométricas sintéticas."""
import unittest
from unittest.mock import Mock
from PIL import Image, ImageDraw
import avalon as av
import avalon_vision as v

class VisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=av.read_catalog()

    def frame(self,opened=True,size=(960,540)):
        w,h=size
        im=Image.new('RGB',size,(22,31,40))
        draw=ImageDraw.Draw(im)
        # Generic quadrilateral to exercise the shape detector, not a game asset.
        if opened:
            outer=[(.53,.19),(.81,.52),(.53,.87),(.26,.52)]
            inner=[(.53,.25),(.76,.52),(.53,.81),(.31,.52)]
            draw.polygon([(x*w,y*h) for x,y in outer],fill=(225,178,117))
            draw.polygon([(x*w,y*h) for x,y in inner],fill=(58,46,70))
        draw.rectangle((int(w*.83),int(h*.80),int(w*.96),int(h*.92)),fill=(230,180,120))
        return im

    def test_large_map_only(self):
        for size in ((960,540),(1920,1080),(1280,720)):
            frame=self.frame(size=size)
            box=v.visible_map_bounds(frame)
            self.assertIsNotNone(box)
            self.assertGreater(box[0],size[0]*.20)
            self.assertLess(box[2],size[0]*.86)
            self.assertIsNone(v.visible_map_bounds(self.frame(False,size)))
        r=v.read_map(self.frame(False),self.records,Mock(side_effect=AssertionError('no OCR')))
        self.assertIsNone(r.image)

    def test_title_roi_exact_and_crop(self):
        read=Mock(return_value='VI Tebitos-Odoxlum 01:09')
        frame=self.frame()
        result=v.read_map(frame,self.records,read)
        self.assertEqual(result.key,'tebitosodoxlum')
        self.assertLess(result.image.width,frame.width)
        read.assert_called_once()

    def test_dimmed_title_with_independent_header(self):
        read=Mock(side_effect=['Te bitos-OdoXI Un','Tebitas-Odoxiium','','','','bitos-Odoxlum'])
        result=v.read_map(self.frame(),self.records,read)
        self.assertEqual(result.key,'tebitosodoxlum')
        self.assertFalse(result.confirmed_new)

    def test_uncertain_title_retains_crop(self):
        read=Mock(return_value='')
        result=v.read_map(self.frame(),self.records,read)
        self.assertIsNotNone(result.image)
        self.assertIsNone(result.key)
        self.assertFalse(result.confirmed_new)

    def test_two_regions_new_name(self):
        read=Mock(return_value='Novatus-Mappum')
        r=v.read_map(self.frame(),self.records,read)
        self.assertTrue(r.confirmed_new)
        self.assertEqual(r.suggestion,'Novatus-Mappum')

    def test_portal_ignores_current_map(self):
        current='tebitosodoxlum'
        destination='ouyosaoeuam'
        self.assertEqual(v.portal_key('Tebitos-Odoxlum\nRoad of Avalon to\nOuyos-Aoeuam',self.records,current),destination)
        self.assertEqual(v.portal_key('Estrada de Avalon para Ouyos-Aoeuam',self.records,current),destination)
        self.assertIsNone(v.portal_key('Tebitos-Odoxlum',self.records,current))
        self.assertIsNone(v.portal_key('Ouyos-Aoeuam\nCasitos-Alieam',self.records,current))
        self.assertEqual(v.read_portal(self.frame(),(890,470),self.records,Mock(side_effect=['Tebitos-Odoxlum','Ouyos-Aoeuam'])),destination)
        self.assertEqual(v.read_portal(self.frame(),(500,260),self.records,Mock(return_value='Ouyos-Aoeuam'),current),destination)

    def test_center_and_padding(self):
        im=Image.new('RGB',(600,400),(128,128,128))
        ImageDraw.Draw(im).rectangle((120,0,599,399),fill=(60,75,95))
        trimmed=v.trim_neutral_padding(im)
        self.assertLess(trimmed.width,490)
        self.assertGreaterEqual(trimmed.width,480)
        self.assertEqual(trimmed.height,400)
        self.assertEqual(v.fit_layout((640,320),(800,600)),((800,400),(0,100),(800,600)))
        self.assertEqual(v.fit_layout((320,640),(800,600)),((300,600),(250,0),(800,600)))
        self.assertEqual(v.fit_layout((1200,300),(800,600),True),((1200,300),(0,150),(1200,600)))

    def test_wide_gray_bands_and_transparency(self):
        image=Image.new('RGB',(1000,400),(120,120,120))
        ImageDraw.Draw(image).rectangle((401,0,649,399),fill=(60,77,95))
        cropped=v.trim_neutral_padding(image)
        self.assertGreater(cropped.width,240)
        self.assertLess(cropped.width,270)
        alpha=Image.new('RGBA',(500,400),(0,0,0,0))
        ImageDraw.Draw(alpha).rectangle((100,50,399,349),fill=(60,77,95,255))
        self.assertEqual(v.trim_neutral_padding(alpha).size,(300,300))
        frame=v.preview_image(self.frame(size=(1920,1080)))
        self.assertEqual(frame.mode,'RGBA')
        self.assertEqual(frame.getpixel((0,0))[3],0)
        self.assertEqual(frame.getpixel((frame.width//2,frame.height//2))[3],255)

    def test_screenshot_hud_ocr(self):
        self.assertEqual(v.screenshot_name(self.frame(),self.records,Mock(return_value='VI Tebitos-Odoxlum 01:09')),'Tebitos-Odoxlum')

if __name__=='__main__':unittest.main()
