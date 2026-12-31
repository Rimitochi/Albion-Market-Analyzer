"""Leitura de regiões visíveis do Albion; nenhuma leitura de memória do jogo."""
from collections import deque
from dataclasses import dataclass
import re
import time
from math import ceil
from PIL import Image, ImageOps, ImageDraw, ImageChops, ImageStat
import avalon as av

# Retângulos relativos à área do cliente, não à resolução do monitor.
# A faixa estreita exclui o tier, ícone e relógio da barra abaixo do minimapa.
TITLE_REGIONS=((.838,.948,.940,.981),(.838,.951,.935,.977),(.79,.935,.986,.995),(.80,.943,.958,.989),(.825,.940,.957,.995))
HEADER_REGION=(.237,.020,.370,.060)

def crop_rel(image,box):
    w,h=image.size
    return image.crop(tuple(round(v*d) for v,d in zip(box,(w,h,w,h))))

def title_images(image,calibration=None):
    for box in TITLE_REGIONS:
        yield crop_rel(image,box)
    if calibration is not None and calibration.compatible(image):
        yield calibration.region(image,'title')

def enhance_title(image,variant=0):
    # Texto pequeno do HUD fica escurecido ao abrir N. Ampliar antes do WinRT.
    gray=ImageOps.grayscale(image) if variant!=1 else image.convert('RGB').getchannel('R')
    gray=ImageOps.autocontrast(gray,cutoff=1)
    factor=min(4,2000/max(gray.size))
    resized=gray.resize((max(1,round(gray.width*factor)),max(1,round(gray.height*factor))),Image.Resampling.LANCZOS)
    if variant==2:resized=resized.point(lambda x:0 if x<120 else 255)
    return resized

def visible_map_bounds(image, preview=False):
    """Uma moldura losangular dourada de grande porte, com interior escuro.

    O minimapa pequeno nunca satisfaz as dimensões. Coordenadas correspondem ao
    print original; não existe estimativa de rota nem leitura de posição.
    """
    W,H=image.size
    if W<320 or H<240:return None
    scale=min(1,480/max(W,H))
    im=image.convert('RGB').resize((max(1,round(W*scale)),max(1,round(H*scale))),Image.Resampling.BILINEAR)
    w,h=im.size
    px=list(im.getdata())
    # Moldura visível: dourado claro; exclui o cenário escurecido.
    mask=bytearray(r>=145 and g>=105 and r-g>=12 and g-b>=10 and r-b>=28 and b>=48
                   and r-g<=85 and g-b<=90 for r,g,b in px)
    # Limita busca à parte central, fora do minimapa, HUD e cabeçalho.
    x0,x1=round(w*.10),round(w*.94);y0,y1=round(h*.11),round(h*.93)
    if preview:x0,x1,y0,y1=0,w,0,h
    seen=bytearray(w*h);best=None
    for y in range(y0,y1):
        for x in range(x0,x1):
            idx=y*w+x
            if not mask[idx] or seen[idx]:continue
            seen[idx]=1;todo=deque([idx]);points=[];a=b=x;c=d=y
            while todo:
                i=todo.popleft();yy,xx=divmod(i,w);points.append((xx,yy))
                a=min(a,xx);b=max(b,xx);c=min(c,yy);d=max(d,yy)
                for nx,ny in ((xx-1,yy),(xx+1,yy),(xx,yy-1),(xx,yy+1)):
                    if x0<=nx<x1 and y0<=ny<y1:
                        ni=ny*w+nx
                        if mask[ni] and not seen[ni]:seen[ni]=1;todo.append(ni)
            bw,bh=b-a+1,d-c+1
            if bw<w*.34 or bh<h*.40 or not .95<=bw/bh<=2.4:continue
            fill=len(points)/(bw*bh)
            if not .018<=fill<=.32:continue
            # A moldura toca os quatro extremos próximos ao meio de cada lado.
            edge=.12
            sides=[sum(1 for xx,yy in points if yy<=c+bh*edge and abs((xx-a)/bw-.5)<=.28),
                   sum(1 for xx,yy in points if yy>=d-bh*edge and abs((xx-a)/bw-.5)<=.28),
                   sum(1 for xx,yy in points if xx<=a+bw*edge and abs((yy-c)/bh-.5)<=.28),
                   sum(1 for xx,yy in points if xx>=b-bw*edge and abs((yy-c)/bh-.5)<=.28)]
            if min(sides)<max(5,len(points)*.025):continue
            # Terreno do mapa de Avalon é escuro/púrpura; verificar a parte central.
            inner=[px[yy*w+xx] for yy in range(c+bh//4,d-bh//4+1,2) for xx in range(a+bw//4,b-bw//4+1,2)]
            if not inner:continue
            dark=sum(max(rgb)<145 and rgb[2]>=rgb[1]-6 and rgb[0]>=rgb[1]-9 for rgb in inner)/len(inner)
            if dark<.42:continue
            score=bw*bh
            if best is None or score>best[0]:best=(score,a,c,b+1,d+1,points if preview else None)
    if best is None:return None
    _,a,c,b,d,points=best
    # Margem de dois pixels na miniatura, para não cortar a borda.
    box=(max(0,int((a-2)*W/w)),max(0,int((c-2)*H/h)),
            min(W,ceil((b+2)*W/w)),min(H,ceil((d+2)*H/h)))
    if not preview:return box
    # Convex hull of the confirmed outer frame; only display is altered.
    pts=sorted(set(points))
    def cross(o,a,b):return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    lower=[];upper=[]
    for pt in pts:
        while len(lower)>=2 and cross(lower[-2],lower[-1],pt)<=0:lower.pop()
        lower.append(pt)
    for pt in reversed(pts):
        while len(upper)>=2 and cross(upper[-2],upper[-1],pt)<=0:upper.pop()
        upper.append(pt)
    cx=(a+b)/2;cy=(c+d)/2
    hull=[((cx+(x-cx)*1.025)*W/w-box[0],(cy+(y-cy)*1.025)*H/h-box[1]) for x,y in lower[:-1]+upper[:-1]]
    return box,hull

def trim_neutral_padding(image):
    """Crop neutral/transparent padding from all four sides for display only."""
    if 'A' in image.getbands():
        alpha=image.getchannel('A');box=alpha.getbbox()
        if box and box!=(0,0,*image.size):image=image.crop(box)
    w,h=image.size
    # Analyse small previews; tolerate softly graduated or slightly compressed
    # gray margins, not colored terrain. Match each side to its own edge profile.
    probe=image.convert('RGB').resize((min(w,480),min(h,480)),Image.Resampling.BILINEAR)
    pw,ph=probe.size;pixels=probe.load()
    def neutral(values):
        return sum(max(v)-min(v)<=20 for v in values)>=len(values)*.97
    def uniform(values):
        if not neutral(values):return False
        levels=sorted(sum(v)//3 for v in values);med=levels[len(levels)//2]
        return sum(abs(v-med)<=13 for v in levels)>=len(levels)*.97
    def count(n,scan,reverse=False):
        indices=range(n-1,-1,-1) if reverse else range(n)
        edge=scan(n-1 if reverse else 0)
        if not neutral(edge):return 0
        k=0
        for i in indices:
            v=scan(i)
            matches=neutral(v) and sum(max(abs(a-b) for a,b in zip(x,y))<=15 for x,y in zip(v,edge))>=len(v)*.97
            if not (uniform(v) or matches):break
            k+=1
            if k>=n*.75:return 0
        return k
    l=count(pw,lambda x:[pixels[x,y] for y in range(ph)])
    r=count(pw,lambda x:[pixels[x,y] for y in range(ph)],True)
    t=count(ph,lambda y:[pixels[x,y] for x in range(pw)])
    b=count(ph,lambda y:[pixels[x,y] for x in range(pw)],True)
    if not any((l,r,t,b)):return image
    box=(max(0,round(l*w/pw)),max(0,round(t*h/ph)),
         min(w,round((pw-r)*w/pw)),min(h,round((ph-b)*h/ph)))
    if box[2]-box[0]<w*.15 or box[3]-box[1]<h*.15:return image
    return image.crop(box)

def fit_layout(size,viewport,original=False):
    w,h=size;vw,vh=(max(1,v) for v in viewport)
    k=1 if original else min(vw/w,vh/h)
    dw,dh=max(1,round(w*k)),max(1,round(h*k))
    sx,sy=max(dw,vw),max(dh,vh)
    return (dw,dh),((sx-dw)//2,(sy-dh)//2),(sx,sy)

def edit_distance(a,b):
    # Bounded edit distance for visible OCR only (no arbitrary fuzzy auto-save).
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        cur=[i]
        for j,y in enumerate(b,1):cur.append(min(cur[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
        prev=cur
    return prev[-1]

def name_candidates(text,records):
    return set(av.exact_names(str(text or ''),records))

def title_exact(text,records):
    """A faixa tem tier/relógio, então aceita o nome completo como palavra inteira."""
    exact=name_candidates(text,records)
    return next(iter(exact)) if len(exact)==1 else None

def title_support(text,records,header=False):
    """Retorna uma aproximação única, apenas para corroborar outra região."""
    exact=title_exact(text,records)
    if exact:return exact
    for line in str(text or '').splitlines():
        # Só texto com forma de nome, não uma frase ou vários nomes.
        m=re.search(r'[A-Za-z]{3,24}(?:\s*[-–]\s*[A-Za-z]{2,24}){1,3}',line)
        if not m:continue
        token=av.name_key(m.group())
        if len(token)<9:continue
        if header:
            suffix=[key for key in records if key.endswith(token) and len(key)-len(token)<=4]
            if len(suffix)==1:return suffix[0]
        ranked=sorted((edit_distance(token,key),key) for key in records if abs(len(key)-len(token))<=3)
        if ranked and ranked[0][0]<=max(1,min(3,len(token)//5)) and (len(ranked)==1 or ranked[1][0]>=ranked[0][0]+2):
            return ranked[0][1]
    return None

def map_signature(image,box=None):
    # Ignore the game world outside the diamond. Same stable map interior
    # should remain nearly identical while opening/closing animations differ.
    im=image.crop(box) if box is not None else image
    w,h=im.size
    im=im.crop((round(w*.29),round(h*.27),round(w*.71),round(h*.73)))
    return im.convert("RGB").resize((48,36),Image.Resampling.BILINEAR).tobytes()

def map_signature_distance(a,b):
    if len(a)!=len(b) or not a:return 255.
    return sum(abs(x-y) for x,y in zip(a,b))/len(a)

def stable_bounds(a,b,image_size):
    if a is None or b is None:return False
    w,h=image_size
    return all(abs(x-y)<=max(5,.012*d) for x,y,d in zip(a,b,(w,h,w,h)))

def capture_stable_map(grab,cancel=None,clock=time.monotonic,sleep=time.sleep,timeout=1.8):
    """Wait after the N press, then require two stable large-map frames.
    A close, a second N press, changed window or an animation never produces
    a saved frame. First image is used only to corroborate the map's name.
    """
    start=clock()
    before=grab()
    previous=None
    sleep(.48)
    while clock()-start<=timeout:
        if cancel is not None and cancel.is_set():return None,None
        frame=grab()
        if frame.size!=before.size:return None,None
        box=visible_map_bounds(frame)
        if box is not None:
            sig=map_signature(frame,box)
            if previous and stable_bounds(previous[0],box,frame.size) and map_signature_distance(previous[1],sig)<=5.5:
                # Two full frames separated by a delay. On close, the final
                # frame no longer contains the complete border.
                if cancel is not None and cancel.is_set():return None,None
                return frame,before
            previous=(box,sig)
        else:previous=None
        sleep(.20)
    return None,None

@dataclass
class MapReading:
    image: object
    key: str|None
    suggestion: str
    note: str
    confirmed_new: bool=False

def read_map(image,records,read,calibration=None,before=None):
    """N: só salvar um frame com o mapa grande confirmado, títulos corroborados."""
    box=visible_map_bounds(image)
    if box is None:return MapReading(None,None,'','Mapa grande não identificado; ao fechar N, nada é salvo.')
    cropped=image.crop(box)
    # Preferir o retângulo identificado quando calibração antiga é de tela inteira.
    texts=[];exact=set()
    def try_read(roi):
        try:return read(roi)
        except RuntimeError:return ''
    sources=list(title_images(image,calibration))
    for i,roi in enumerate(sources):
        txt=try_read(enhance_title(roi,i if i<3 else 0));texts.append(txt)
        names=name_candidates(txt,records)
        if len(names)==1:
            exact.update(names)
            if len(exact)==1 and i<2:
                # The HUD is the primary identifier; a conflicting complete
                # header name is never silently ignored.
                key=next(iter(exact))
                upper=try_read(enhance_title(crop_rel(image,(.205,.012,.388,.079)),0))
                other=title_exact(upper,records)
                if other and other!=key:return MapReading(cropped,None,records[key]['name'],'Nome do minimapa diverge do cabeçalho; revisar.')
                return MapReading(cropped,key,'','Nome confirmado abaixo do minimapa.')
        elif len(names)>1:
            continue
    # Cabeçalho superior pode estar parcialmente cortado; nunca usar aproximação
    # isolada. O nome pré-N (HUD claro) e o cabeçalho podem corroborar a faixa.
    header=try_read(enhance_title(crop_rel(image,HEADER_REGION),0))
    header_key=title_support(header,records,header=True)
    if not header_key:
        header=try_read(enhance_title(crop_rel(image,(.205,.012,.388,.079)),1))
        header_key=title_support(header,records,header=True)
    if before is not None and before.size==image.size:
        # Captura feita imediatamente após a tecla, antes da animação quando possível.
        pre=try_read(enhance_title(crop_rel(before,TITLE_REGIONS[0]),0))
        pre_key=title_exact(pre,records)
        if pre_key and (header_key==pre_key or any(title_support(t,records)==pre_key for t in texts)):
            return MapReading(cropped,pre_key,'','Nome confirmado no HUD e no mapa.')
        texts.append(pre)
    if len(exact)==1:
        key=next(iter(exact))
        if not header_key or header_key==key:return MapReading(cropped,key,'','Nome confirmado abaixo do minimapa.')
    supported={k for t in texts if (k:=title_support(t,records))}
    if header_key and supported=={header_key}:
        return MapReading(cropped,header_key,'','Nome corroborado em duas regiões do jogo.')
    # Nome desconhecido: duas regiões independentes com o mesmo nome plausível.
    from avalon_auto import plausible_unknown
    upper=plausible_unknown(header,records)
    lower=[plausible_unknown(t,records) for t in texts]
    if upper and any(av.name_key(n)==av.name_key(upper) for n in lower if n):
        return MapReading(cropped,None,upper,'Nome novo confirmado nas duas regiões.',True)
    return MapReading(cropped,None,next((n for n in lower if n),''),'Nome não confirmado; captura guardada para revisão.')

PORTAL_WORDS=re.compile(r'\b(?:portal|road\s+of\s+avalon|estrada\s+(?:de|do)\s+avalon|caminho\s+(?:de|do)\s+avalon|destino|destination)\b',re.I)
def portal_key(text,records,current=None):
    """Dá prioridade à linha do portal e não confunde o título do minimapa."""
    lines=str(text or '').splitlines()
    marked=set()
    for i,line in enumerate(lines):
        if PORTAL_WORDS.search(line):
            marked.update(name_candidates('\n'.join(lines[i:i+3]),records))
    if current:marked.discard(current)
    if len(marked)==1:return next(iter(marked))
    if len(marked)>1:return None
    names=name_candidates(text,records)
    if current:names.discard(current)
    return next(iter(names)) if len(names)==1 else None

def tooltip_regions(image,cursor):
    """Região em torno do ponteiro; na borda direita prefere texto acima/esquerda."""
    w,h=image.size; x,y=cursor
    if not (0<=x<w and 0<=y<h):return []
    scale=max(.65,min(2,h/1080))
    def box(l,t,r,b):
        return (max(0,round(x+l*scale)),max(0,round(y+t*scale)),min(w,round(x+r*scale)),min(h,round(y+b*scale)))
    # O primeiro recorte é mais largo/alto; segundo mira tooltip compacto.
    rects=[box(-470,-270,470,220),box(-300,-150,300,130)]
    # Exclude the HUD title under the minimap, and the map header above N.
    # A tooltip beside a portal on the minimap is above/beside that strip.
    if x>w*.68 and y>h*.65:
        rects=[(l,t,r,min(b,round(h*.94))) for l,t,r,b in rects]
    elif y>h*.17:
        rects=[(l,max(t,round(h*.10)),r,b) for l,t,r,b in rects]
    return [image.crop(b) for b in rects if b[2]>b[0] and b[3]>b[1]]

@dataclass(frozen=True)
class PortalReading:
    key: str|None
    name: str

def portal_details(text,records,current=None):
    from avalon_auto import plausible_unknown
    lines=str(text or '').splitlines()
    names={};marked=set()
    for i,line in enumerate(lines):
        if not PORTAL_WORDS.search(line):continue
        region='\n'.join(lines[i:i+3])
        marked.update(name_candidates(region,records))
        name=plausible_unknown(region,records)
        if name and av.name_key(name)!=current:names[av.name_key(name)]=name
    if current:marked.discard(current)
    if len(marked)==1 and not names:
        key=next(iter(marked));return PortalReading(key,records[key]['name'])
    if len(names)==1 and not marked:return PortalReading(None,next(iter(names.values())))
    if marked or names:return None
    key=portal_key(text,records,current)
    if key:return PortalReading(key,records[key]['name'])
    return None

def resembles_catalog_name(name,records):
    """Erros pequenos de OCR não são prova de que o destino não existe.
    Não seleciona automaticamente um nome aproximado."""
    token=av.name_key(name)
    if len(token)<8:return False
    # Common OCR confusions (rn/m, cl/d, I/l/1) can cost two edits.
    limit=1 if len(token)<11 else 2
    return any(abs(len(key)-len(token))<=limit and edit_distance(token,key)<=limit
               for key in records)

def read_portal_details(image,cursor,records,read,current=None):
    # Exact readings are fast. An unknown in the compact region is only
    # provisional: the wider crop may contain the complete tooltip.
    near_hud=cursor[0]>image.width*.65 and cursor[1]>image.height*.65
    unknown={};ambiguous=False
    regions=list(reversed(tooltip_regions(image,cursor)))
    def known(result,text):
        if near_hud and not PORTAL_WORDS.search(text):
            try:visible_current=title_exact(read(enhance_title(crop_rel(image,TITLE_REGIONS[0]))),records)
            except RuntimeError:visible_current=None
            if result.key==(visible_current or current):return None
        return result
    for roi in regions:
        text=read(roi)
        result=portal_details(text,records,current)
        if not result:continue
        if result.key:
            exact=known(result,text)
            if exact:return exact
            continue
        if resembles_catalog_name(result.name,records):
            ambiguous=True;continue
        unknown[av.name_key(result.name)]=result
    # An alternate contrast pass only for an apparent OCR typo, not for
    # every idle mouse position. It still requires an exact catalog match.
    if ambiguous and regions:
        text=read(enhance_title(regions[0],1))
        result=portal_details(text,records,current)
        if result and result.key:
            exact=known(result,text)
            if exact:return exact
        # If any crop looks like a known destination, do not classify it as
        # absent based on another, inconsistent crop.
        return None

    # A plausible unknown remains provisional, even if both crops agreed.
    # The hover gate confirms it across separate screenshots.
    return next(iter(unknown.values())) if len(unknown)==1 else None

def read_portal(image,cursor,records,read,current=None):
    result=read_portal_details(image,cursor,records,read,current)
    return result.key if result else None

def screenshot_name(image,records,read,calibration=None):
    """Suggest the exact visible map name below the minimap; never guess."""
    for i,roi in enumerate(title_images(image,calibration)):
        try:text=read(enhance_title(roi,i%3))
        except RuntimeError:continue
        key=title_exact(text,records)
        if key:return records[key]['name']
    return ''

def preview_image(image):
    # Old full-screen captures are cropped for display only. A previously
    # cropped image cannot pass this large-frame detection with external margins.
    found=visible_map_bounds(image,preview=True)
    if found:
        box,hull=found
        image=image.crop(box).convert('RGBA')
        if len(hull)>=3:
            mask=Image.new('L',image.size)
            ImageDraw.Draw(mask).polygon(hull,fill=255)
            image.putalpha(ImageChops.multiply(image.getchannel('A'),mask))
        return image
    return trim_neutral_padding(image)

