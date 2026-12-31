"""Synthetic notification fixtures, with real local OCR when installed."""
import os
import sys
import time
import unittest
import threading
from unittest.mock import Mock
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import fama_tela as ft

def notification(amount='761,618',size=(497,210),xy=(78,74),icon=True,plus=True):
    image=Image.new('RGB',size,(40,49,82))
    draw=ImageDraw.Draw(image);x,y=xy
    if plus:
        draw.line((x-24,y,x-12,y),fill=(240,240,240),width=2)
        draw.line((x-18,y-6,x-18,y+6),fill=(240,240,240),width=2)
    if icon:draw.ellipse((x-7,y-7,x+7,y+7),fill=(210,40,35))
    path=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/'arial.ttf' if sys.platform=='win32' else Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
    try:font=ImageFont.truetype(str(path),20)
    except OSError:font=ImageFont.load_default()
    draw.text((x+10,y),amount+' (350,169',font=font,fill=(245,245,245),anchor='lm')
    return image

class FameScreen(unittest.TestCase):
    def test_detect_red_icon_and_plus(self):
        image=notification()
        candidates=ft.find_candidates(image)
        self.assertEqual(len(candidates),1)
        self.assertFalse(ft.find_candidates(notification(icon=False)))
        self.assertFalse(ft.find_candidates(notification(plus=False)))
        c=candidates[0]
        self.assertEqual(ft.read_candidate(c,Mock(return_value='761,618 (350,169 +20%)'))[0],761618)
        self.assertEqual(ft.read_candidate(c,Mock(side_effect=['?', '761.618 (350.169)', '761,618 (350,169)']))[0],761618)

    def test_confirmation_rejects_single_bad_value(self):
        c=ft.find_candidates(notification("57"))[0]
        self.assertEqual(ft.read_candidate(c,Mock(side_effect=['57 (30)', '97 (30)', '57 (30)']))[0],57)
        self.assertIsNone(ft.read_candidate(c,Mock(side_effect=['57 (30)', '97 (30)', '87 (30)']))[0])
        self.assertIsNone(ft.read_candidate(c,Mock(side_effect=['57', '?', 'garbage']))[0])

    def test_camera_motion_and_resume_dont_repeat(self):
        c=ft.find_candidates(notification())[0]
        def move(x,y):return ft.Candidate(x,y,c.height,c.crop,c.signature)
        g=ft.TrackGate();g.observe([],0,'pve')
        k=g.observe([c],.28,'pve')[0][0];g.result(k,True)
        self.assertFalse(g.observe([move(c.x+90,c.y+80)],.56,'pve'))
        self.assertFalse(g.observe([move(c.x+140,c.y-60)],.84,'pve'))
        # Two identical notifications simultaneously are still two rewards.
        jobs=g.observe([move(c.x+140,c.y-60),move(c.x+140,c.y+35)],1.12,'pve')
        self.assertEqual(len(jobs),1)
        g.result(jobs[0][0],True)
        g.resume_baseline()
        self.assertFalse(g.observe([c],5,'pve'))

    def test_amount_parser(self):
        for text,value in [('761,618 (350,169 253,872 +20%)',761618),('1.462(162)',1462),
                           ('761 ,618 (350,',761618),('761 , 618 (350,169)',761618),('1 234 567',1234567),('42',42),('1 000',1000),(' + 35 ',35),('1234 20%',1234)]:
            self.assertEqual(ft.parse_gain(text),value,text)
        for text in ('+20%','+ 20 %','350,16','350 ,16','350 ,','0','1,2','1.2','fama 200','1O0','123456789012345','', '-10'):
            self.assertIsNone(ft.parse_gain(text),text)

    def test_track_movement_flicker_and_same_amount_twice(self):
        c=ft.find_candidates(notification())[0]
        def at(x,y):return ft.Candidate(x,y,c.height,c.crop,c.signature)
        gate=ft.TrackGate()
        self.assertEqual(gate.observe([],0,'pve'),[])
        first=gate.observe([c],.28,'pve')
        self.assertEqual(len(first),1)
        k=first[0][0];gate.result(k,True)
        self.assertFalse(gate.observe([at(c.x+1,c.y-8)],.56,'gathering'))
        self.assertFalse(gate.observe([], .84,'gathering'))
        self.assertFalse(gate.observe([at(c.x,c.y-12)],1.12,'gathering'))
        new=gate.observe([at(c.x,c.y-16),at(c.x,c.y+19)],1.40,'gathering')
        self.assertEqual(len(new),1);self.assertNotEqual(new[0][0],k)
        self.assertEqual(new[0][2],'gathering')
        gate.result(new[0][0],True)
        gate.observe([],3,'gathering')
        self.assertEqual(len(gate.observe([c],3.1,'gathering')),1)

    def test_initial_frame_and_retry(self):
        c=ft.find_candidates(notification())[0]
        gate=ft.TrackGate()
        self.assertFalse(gate.observe([c],0,'pve')) # visible before start, baseline
        self.assertFalse(gate.observe([c],.3,'pve'))
        gate.observe([],2,'pve')
        job=gate.observe([c],2.1,'pve')[0]
        gate.result(job[0],False)
        self.assertFalse(gate.observe([c],2.3,'pve'))
        retry=gate.observe([c],2.6,'gathering')[0]
        self.assertEqual((retry[0],retry[2]),(job[0],'pve'))

    def test_monitor_uses_bounded_worker_and_emits_once(self):
        active=threading.Event();events=[];counter=[0]
        image=notification(size=(960,540),xy=(470,240))
        blank=Image.new('RGB',image.size,(40,49,82))
        def grab(_):
            counter[0]+=1
            return blank if counter[0]==1 else image
        ocr=Mock();ocr.read.return_value='761,618 (350,169)'
        def emit(kind,data):
            events.append((kind,data))
            if kind=='gain':active.set()
        monitor=ft.Monitor(lambda:1,grab,ocr,emit,'pve')
        monitor.start()
        try:
            self.assertTrue(active.wait(4))
            time.sleep(.75)
            gains=[d for k,d in events if k=='gain']
            self.assertEqual(len(gains),1)
            self.assertEqual(gains[0][1:3],('pve',761618))
            self.assertLessEqual(monitor.jobs.qsize(),12)
        finally:
            monitor.close()
            for t in monitor.threads:t.join(2)
        self.assertFalse(any(t.is_alive() for t in monitor.threads))

    def test_optional_real_ocr(self):
        import avalon_windows as win
        candidate=ft.find_candidates(notification())[0]
        if win.IS_WINDOWS:
            ocr=ft.LocalOCR(win.OCRSession())
        else:
            ocr=ft.LocalOCR(Mock(read=Mock(side_effect=RuntimeError('Windows OCR unavailable'))))
            if not ocr.tesseract:self.skipTest('OCR local não disponível neste ambiente')
        try:
            try:value,raw=ft.read_candidate(candidate,ocr.read)
            except RuntimeError as exc:self.skipTest(str(exc))
            self.assertEqual(value,761618,raw)
        finally:ocr.close()

if __name__=='__main__':unittest.main()
