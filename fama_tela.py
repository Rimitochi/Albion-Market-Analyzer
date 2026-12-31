"""Leitura local de avisos de fama visíveis; captura, OCR e deduplicação limitados.
Nenhuma injeção, leitura de memória, pacote adicional ou interação com o jogo.
"""
from dataclasses import dataclass
from collections import Counter
import shutil
import os
import subprocess
import tempfile
from pathlib import Path
import queue
import re
import threading
import time
from PIL import Image, ImageChops, ImageOps, ImageFilter

MAX_GAIN=1_000_000_000
SAMPLE_SECONDS=.28
MAX_TRACKS=32
MAX_CANDIDATES=8

@dataclass
class Candidate:
    x: float
    y: float
    height: float
    crop: object
    signature: bytes
    # A number may be read only when accompanied by the red fame icon + white plus.
    # Other red effects are not enough evidence.

def _mask(image,limit=152):
    r,g,b=image.convert('RGB').split()
    high=ImageChops.lighter(ImageChops.lighter(r,g),b)
    lo=ImageChops.darker(ImageChops.darker(r,g),b)
    return ImageChops.multiply(lo.point(lambda x:255 if x>=limit else 0),
        ImageChops.subtract(high,lo).point(lambda x:255 if x<=78 else 0))

def _red_mask(image):
    r,g,b=image.convert('RGB').split()
    mask=r.point(lambda x:255 if x>=138 else 0)
    for delta,cut in ((ImageChops.subtract(r,g),55),(ImageChops.subtract(r,b),42)):
        mask=ImageChops.multiply(mask,delta.point(lambda x,c=cut:255 if x>=c else 0))
    # Very large red effects are filtered by connected-component dimensions.
    return mask.filter(ImageFilter.MaxFilter(3))

def _components(mask,minw,minh,maxw,maxh):
    """Run-length connected components; only red runs enter Python, not every pixel."""
    w,h=mask.size;raw=mask.tobytes();prev=[];parents=[];stats=[]
    def root(i):
        while parents[i]!=i:
            parents[i]=parents[parents[i]];i=parents[i]
        return i
    def merge(a,b):
        a,b=root(a),root(b)
        if a==b:return a
        parents[b]=a
        A,B=stats[a],stats[b]
        stats[a]=[min(A[0],B[0]),min(A[1],B[1]),max(A[2],B[2]),max(A[3],B[3]),A[4]+B[4]]
        return a
    for y in range(h):
        cur=[];j=0
        for match in re.finditer(rb'\xff+',raw[y*w:(y+1)*w]):
            a,b=match.span();i=len(parents);parents.append(i);stats.append([a,y,b,y+1,b-a])
            while j<len(prev) and prev[j][1]<a-1:j+=1
            k=j
            while k<len(prev) and prev[k][0]<=b+1:
                i=merge(i,prev[k][2]);k+=1
            cur.append((a,b,i))
        prev=cur
    for i,(a,y,b,d,n) in enumerate(stats):
        if parents[i]!=i:continue
        cw,ch=b-a,d-y
        if minw<=cw<=maxw and minh<=ch<=maxh and .35<=cw/ch<=2.3 and n>=cw*ch*.19:
            yield a,y,b,d

def _white_plus(white,x,y,h):
    """Check a visible small white cross immediately to the left of the icon."""
    w,hh=white.size
    l=max(0,round(x-2.2*h));r=max(l,round(x-.05*h))
    t=max(0,round(y-.65*h));b=min(hh,round(y+.65*h))
    if r-l<5 or b-t<5:return False
    p=white.crop((l,t,r,b));pix=p.load()
    # Plus may be small, blurred, or offset by 1–2 pixels.
    arm=max(2,round(h*.16))
    for cy in range(arm,p.height-arm):
        for cx in range(arm,p.width-arm):
            if not pix[cx,cy]:continue
            horizontal=sum(bool(pix[i,cy]) for i in range(cx-arm,cx+arm+1))
            vertical=sum(bool(pix[cx,i]) for i in range(cy-arm,cy+arm+1))
            if horizontal>=2*arm and vertical>=2*arm:
                if pix[cx-arm,cy] and pix[cx+arm,cy] and pix[cx,cy-arm] and pix[cx,cy+arm]:
                    # Solid areas of white are not a plus. At least two corners must be dark.
                    if sum(not pix[a,b] for a,b in ((cx-arm,cy-arm),(cx+arm,cy-arm),(cx-arm,cy+arm),(cx+arm,cy+arm)))>=2:
                        return True
    return False

def find_candidates(image,scale=1.):
    """Find only compact red icons adjacent to a white plus and light digits.
    Input is the playfield, never the user's whole desktop. Coordinates stay
    in pixels of that playfield, including when Windows UI scaling changes.
    """
    w,h=image.size
    if w<80 or h<30:return []
    scale=max(.58,min(2.5,float(scale)))
    white=_mask(image);red=_red_mask(image)
    result=[]
    for l,t,r,b in _components(red,max(5,round(6*scale)),max(6,round(7*scale)),round(35*scale),round(35*scale)):
        ch=b-t;cy=(t+b)/2
        if not _white_plus(white,l,cy,ch):continue
        # Keep the first numeric text beside the icon: bonuses farther to the
        # right remain distinguishable by their parenthesis or color.
        x0=max(0,r-1);x1=min(w,round(r+ch*11.5))
        y0=max(0,round(cy-ch*.65));y1=min(h,round(cy+ch*.70))
        if x1-x0<5 or y1-y0<6:continue
        crop=image.crop((x0,y0,x1,y1));light=white.crop((x0,y0,x1,y1))
        # Do not submit an icon without readable foreground on its right.
        first=light.crop((0,0,min(light.width,round(ch*2.5)),light.height))
        if sum(first.histogram()[220:])<max(6,ch*.4):continue
        sig=light.crop((0,0,min(light.width,round(ch*7.5)),light.height)).resize((36,10),Image.Resampling.BILINEAR).tobytes()
        result.append(Candidate((l+r)/2,cy,ch,crop,sig))
    # Avoid processing large effect storms in the UI or creating unlimited OCR jobs.
    return sorted(result,key=lambda c:(c.y,c.x))[:MAX_CANDIDATES]

def parse_gain(text):
    """Only the first integer; never add premium/bonus figures or a percentage."""
    line=str(text or '').strip().splitlines()
    if not line:return None
    s=line[0].strip().lstrip('+').strip()
    # WinRT may split thousands with a space or the regional decimal separator.
    # Reject ambiguous OCR instead of silently guessing missing digits.
    m=re.match(r'^([0-9]{1,3}(?:(?:\s*[.,]\s*|\s+)[0-9]{3})+|[0-9]{1,10})(?=$|\s|\()',s)
    if not m:return None
    digits=re.sub(r'[.,\s]','',m.group(1))
    n=int(digits)
    if len(digits)>10 or not 0<n<=MAX_GAIN:return None
    # A malformed separator is not permission to accept a truncated prefix.
    if re.match(r'^\s*(?:%|[.,])',s[m.end():]):return None
    return n

def read_candidate(candidate,read):
    """Confirm the primary amount from two independently enhanced images.

    A valid-looking OCR result is not sufficient: 57 can be read as 97 by
    thresholding, for example. A third variant resolves disagreements; if no
    two agree, a later visible frame can be tried instead of guessing a gain.
    """
    crop=candidate.crop
    gray=ImageOps.autocontrast(ImageOps.grayscale(crop))
    def variants():
        # Preserve anti-aliasing first. Never alter or invent glyphs.
        yield ImageOps.expand(gray.resize((gray.width*3,gray.height*3),Image.Resampling.LANCZOS),border=8,fill=0)
        light=_mask(crop,145)
        bw=ImageOps.invert(light)
        yield ImageOps.expand(bw.resize((bw.width*3,bw.height*3),Image.Resampling.LANCZOS),border=12,fill=255)
        # Different contrast and scale for genuinely ambiguous OCR.
        light=_mask(crop,123)
        bw=ImageOps.invert(light)
        yield ImageOps.expand(bw.resize((bw.width*4,bw.height*4),Image.Resampling.BICUBIC),border=16,fill=255)
    votes=Counter();reads=[]
    for image in variants():
        raw=str(read(image) or '')[:150]
        reads.append(raw.replace('\n',' '))
        value=parse_gain(raw)
        if value is None:continue
        votes[value]+=1
        if votes[value]>=2:return value,' | '.join(reads)[:340]
    return None,'Leitura incerta: '+' | '.join(reads)[:320]

def signature_distance(a,b):
    if len(a)!=len(b):return 255
    return sum(abs(x-y) for x,y in zip(a,b))/max(1,len(a))

class TrackGate:
    """Track a floating popup rather than count the same OCR result on every frame.
    A short missed frame does not create a new popup. Distinct popups on the
    same frame, even with equal quantities, receive different IDs.
    """
    def __init__(self):
        self.tracks={};self.serial=0;self.initial=True
    def observe(self,candidates,now,category):
        self.tracks={k:t for k,t in self.tracks.items() if now-t['seen']<=1.35}
        # Match all candidates together, not in scan order. A camera move or
        # floating animation can shift a number far away from its last x/y.
        # Strong image similarity permits a displacement; weak similarity
        # never does, and each existing track can match at most one candidate.
        edges=[]
        for i,c in enumerate(candidates):
            for k,t in self.tracks.items():
                prev=t['candidate'];dt=max(.01,now-t['seen']);h=max(c.height,prev.height,1)
                dx=abs(c.x-prev.x)/h;dy=abs(c.y-prev.y)/h
                diff=signature_distance(c.signature,prev.signature)
                nearby=dx<=2.4 and dy<=2.0+7*dt and diff<=36
                shifted=diff<=15 and dx<=18 and dy<=18 and dt<=1.35
                if nearby or shifted:
                    edges.append((dx+dy+diff/14,i,k))
        assigned={};used=set()
        for _,i,k in sorted(edges):
            if i not in assigned and k not in used:assigned[i]=k;used.add(k)
        jobs=[]
        for i,c in enumerate(candidates):
            if i in assigned:
                k=assigned[i];t=self.tracks[k]
                t.update(seen=now,candidate=c)
            else:
                self.serial+=1;k=self.serial
                t=self.tracks[k]={'candidate':c,'seen':now,'category':category,
                    'done':self.initial,'tries':0,'pending':False,'retry':now}
            if not t['done'] and not t['pending'] and t['tries']<3 and now>=t['retry']:
                jobs.append((k,c,t['category']));t['pending']=True;t['tries']+=1;t['retry']=now+.35
        self.initial=False
        if len(self.tracks)>MAX_TRACKS:
            for k in sorted(self.tracks,key=lambda k:self.tracks[k]['seen'])[:-MAX_TRACKS]:self.tracks.pop(k,None)
        return jobs
    def resume_baseline(self):
        # Switching to another app is not a new game reward.
        self.initial=True

    def result(self,k,success):
        t=self.tracks.get(k)
        if t is not None:
            t['pending']=False
            if success:t['done']=True

class LocalOCR:
    """Windows built-in OCR first; optional local Tesseract (if installed).
    No image is transmitted. Oneshot fallback is never used if unavailable.
    """
    def __init__(self,windows):
        self.windows=windows;self.closed=False
        self.tesseract=shutil.which("tesseract")
        if not self.tesseract:
            for root in (os.environ.get("ProgramFiles"),os.environ.get("ProgramFiles(x86)")):
                if root:
                    p=Path(root)/"Tesseract-OCR"/"tesseract.exe"
                    if p.is_file():self.tesseract=str(p);break
        self.retry_windows=0.
    def read(self,image):
        if self.closed:raise RuntimeError("OCR encerrado")
        if time.monotonic()>=self.retry_windows:
            try:
                text=self.windows.read(image)
                if parse_gain(text) is not None or not self.tesseract:return text
            except RuntimeError:
                if not self.tesseract:raise
                self.retry_windows=time.monotonic()+30
        if not self.tesseract:return ""
        if self.closed:raise RuntimeError("OCR encerrado")
        with tempfile.TemporaryDirectory(prefix="ama-fama-") as d:
            path=Path(d)/"numero.png";image.save(path)
            try:
                result=subprocess.run([self.tesseract,str(path),"stdout","--psm","7"],capture_output=True,
                    timeout=4,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                    encoding="utf-8",errors="replace")
            except (OSError,subprocess.TimeoutExpired) as exc:raise RuntimeError("OCR alternativo indisponível") from exc
            return result.stdout.strip() if result.returncode==0 else ""
    def close(self):
        self.closed=True;self.windows.close()

class Monitor:
    """One capture worker and one OCR worker per active session, bounded queues.
    No Tk calls here. Frames are released after segmentation; only tiny crops
    are retained, and successful reads are emitted once for each popup ID.
    """
    def __init__(self,foreground,grab,ocr,emit,category='pve',roi=(.12,.10,.91,.88)):
        self.foreground=foreground;self.grab=grab;self.ocr=ocr;self.emit=emit
        self.category=category;self.roi=roi;self.stop=threading.Event()
        self.jobs=queue.Queue(maxsize=12);self.results=queue.Queue(maxsize=16)
        self.gate=TrackGate();self.threads=[];self.last_state=None
    def start(self):
        for fn in (self._capture_loop,self._ocr_loop):
            t=threading.Thread(target=fn,name='AMA-Fama-Tela',daemon=True);t.start();self.threads.append(t)
    def close(self):
        self.stop.set()
        # OCRSession.close terminates the local worker process, releasing a
        # pending read. No join or blocking in the main UI.
        self.ocr.close()
    def state(self,text):
        if text!=self.last_state:self.last_state=text;self.emit('state',text)
    def _capture_loop(self):
        next_debug=0.;drops=0
        while not self.stop.is_set():
            started=time.monotonic()
            try:
                while True:
                    try:k,ok=self.results.get_nowait();self.gate.result(k,ok)
                    except queue.Empty:break
                hwnd=self.foreground()
                if not hwnd:
                    self.gate.resume_baseline()
                    self.state('Aguardando Albion em primeiro plano…');self.stop.wait(.60);continue
                im=self.grab(hwnd);w,h=im.size
                box=tuple(round(v*d) for v,d in zip(self.roi,(w,h,w,h)))
                roi=im.crop(box);del im
                # Limit resolution for OCR sampling on 1440p/4K monitors.
                factor=min(1.,1400/roi.width,900/roi.height)
                if factor<1:roi=roi.resize((round(roi.width*factor),round(roi.height*factor)),Image.Resampling.BILINEAR)
                candidates=find_candidates(roi,h/1080*factor)
                n_candidates=len(candidates)
                self.state('Monitorando o Albion • ícone vermelho + número principal.')
                for job in self.gate.observe(candidates,time.monotonic(),self.category):
                    try:self.jobs.put_nowait(job)
                    except queue.Full:
                        drops+=1;self.gate.result(job[0],False)
                del roi,candidates
                if started>=next_debug:
                    self.emit('diagnostic',{'frames':'ativo','fila':self.jobs.qsize(),'descartes':drops,'candidatos':n_candidates})
                    next_debug=started+3
            except Exception as exc:
                self.state('Captura indisponível: '+str(exc)[:180]);self.stop.wait(1)
            self.stop.wait(max(.08,SAMPLE_SECONDS-(time.monotonic()-started)))
    def _ocr_loop(self):
        while not self.stop.is_set():
            try:k,c,category=self.jobs.get(timeout=.3)
            except queue.Empty:continue
            try:
                # Activity is latched when the popup first appears.
                amount,raw=read_candidate(c,self.ocr.read)
                if self.stop.is_set():return
                self.results.put_nowait((k,amount is not None))
                if amount is not None:self.emit('gain',(k,category,amount,raw))
                else:self.emit('read',raw or 'Número não legível')
            except Exception as exc:
                if self.stop.is_set():return
                try:self.results.put_nowait((k,False))
                except queue.Full:pass
                self.emit('read','OCR indisponível: '+str(exc)[:150])
                self.stop.wait(.8)
