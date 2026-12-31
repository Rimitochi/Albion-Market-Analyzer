"""Original AMA portal card. Rasterizes only the supplied map and local metadata."""
from pathlib import Path
import os
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageOps
import avalon_vision as vision

TRANSPARENT_KEY='#010203'
COLORS={'blue':('#76d7f5','#21618e'),'green':('#a4d96a','#416725'),'yellow':('#ffdc83','#9e651b')}

def chest_counts(row):
    """A missing value means unknown, not zero. Keep four-green groups separate."""
    data=row.get('chests') or {}
    def count(key):
        value=data.get(key)
        return str(value) if type(value) is int and value>=0 else '—'
    greens=count('green')
    four=count('four')
    if four not in ('0','—'):greens+=f' + {four}×4'
    return (('blue','Azuis',count('blue')),('green','Verdes',greens),('yellow','Dourados',count('yellow')))

def diamond(box,cut=.045):
    l,t,r,b=box;cx=(l+r)/2;cy=(t+b)/2
    dx=(r-l)*cut;dy=(b-t)*cut
    return [(cx-dx,t),(cx+dx,t),(r,cy-dy),(r,cy+dy),
            (cx+dx,b),(cx-dx,b),(l,cy+dy),(l,cy-dy)]

def _diamond_source(image):
    """Conservatively detect a diamond with transparent/neutral outer corners."""
    probe=image.convert('RGBA').resize((80,80),Image.Resampling.BILINEAR)
    px=probe.load()
    corners=[px[x,y] for x,y in ((1,1),(78,1),(1,78),(78,78))]
    # A dark grey/transparent background is common in imported references.
    def neutral(p):
        return p[3]<24 or max(p[:3])-min(p[:3])<=24
    if not all(neutral(p) for p in corners):return False
    def background(p):
        return p[3]<24 or (neutral(p) and any(c[3]>=24 and max(abs(a-b) for a,b in zip(p[:3],c[:3]))<=23 for c in corners))
    outside=[];inside=[]
    for y in range(80):
        for x in range(80):
            distance=abs((x+.5)/80-.5)*2+abs((y+.5)/80-.5)*2
            if distance>1.14:outside.append(background(px[x,y]))
            if distance<.78:inside.append(not background(px[x,y]))
    return sum(outside)/len(outside)>.985 and sum(inside)/len(inside)>.40

def map_art(image):
    """Remove the old screenshot frame when detected. Never modify the archive.
    Unshaped/rectangular reference art is fitted intact, not blindly clipped.
    """
    found=vision.visible_map_bounds(image,preview=True)
    if found:
        (l,t,r,b),_=found
        w,h=r-l,b-t
        return image.crop((round(l+w*.083),round(t+h*.089),
                           round(r-w*.083),round(b-h*.089))).convert('RGBA'),True
    trimmed=vision.trim_neutral_padding(image).convert('RGBA')
    return trimmed,_diamond_source(trimmed)

@lru_cache(maxsize=80)
def _font(size,bold=False,serif=False):
    size=max(8,int(size));windows=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'
    names=(['georgiab.ttf','Georgia Bold','DejaVuSerif-Bold.ttf'] if serif else
           ['segoeuib.ttf','DejaVuSans-Bold.ttf'] if bold else ['segoeui.ttf','DejaVuSans.ttf'])
    for name in names:
        for path in (windows/name,name):
            try:return ImageFont.truetype(str(path),size)
            except OSError:pass
    return ImageFont.load_default(size=size)

def _fit_font(draw,text,sz,max_width,bold=True,serif=False):
    for size in range(int(sz),7,-1):
        font=_font(size,bold,serif)
        if draw.textlength(text,font=font)<=max_width:return font
    return _font(8,bold,serif)

def render_portal_card(image,row,width=420):
    """A new brass/ink cartographic frame, independent of any game UI asset.
    The map keeps orientation; transparency surrounds the silhouette.
    """
    width=max(224,min(520,int(width)));scale=2;W=width*scale
    art,shaped=map_art(image)
    # Keep the original terrain aspect ratio for recognized diamonds.
    ratio=art.height/art.width
    map_h=round(width*max(.52,min(.79,ratio if shaped else .68)))
    head=max(38,round(width*.116));foot=max(47,round(width*.145))
    height=head+map_h+foot-4;H=height*scale
    im=Image.new('RGBA',(W,H),(0,0,0,0));d=ImageDraw.Draw(im)
    cx=W/2;top=(head-3)*scale;bottom=(head+map_h-3)*scale
    outer=(2*scale,top,W-2*scale,bottom)
    inset=max(6,round(width*.021))*scale
    inner=(outer[0]+inset,outer[1]+inset*.72,outer[2]-inset,outer[3]-inset*.72)
    # Dark contour, bevel, antique brass line, recessed map bed.
    d.polygon(diamond(outer),fill='#211b1a')
    d.polygon(diamond((outer[0]+2,outer[1]+2,outer[2]-2,outer[3]-2)),fill='#b98b4f')
    d.polygon(diamond((outer[0]+5,outer[1]+4,outer[2]-5,outer[3]-4)),fill='#4b3628')
    d.polygon(diamond((inner[0]-2,inner[1]-2,inner[2]+2,inner[3]+2)),fill='#e2bd75')
    d.polygon(diamond(inner),fill='#302a3b')
    iw,ih=round(inner[2]-inner[0]),round(inner[3]-inner[1])
    if shaped:
        # Contain without distortion. A slight difference in crop ratio gets
        # filled with the dark terrain bed, never gray or screen pixels.
        resized=ImageOps.contain(art,(iw,ih),Image.Resampling.LANCZOS)
        mask=Image.new('L',resized.size)
        ImageDraw.Draw(mask).polygon(diamond((0,0,resized.width-1,resized.height-1),.035),fill=255)
        resized.putalpha(ImageChops.multiply(resized.getchannel('A'),mask))
    else:
        factor=.94/(art.width/iw+art.height/ih)
        resized=art.resize((max(1,round(art.width*factor)),max(1,round(art.height*factor))),Image.Resampling.LANCZOS)
    im.alpha_composite(resized,(round(cx-resized.width/2),round((top+bottom-resized.height)/2)))
    # Thin metal tracing and original corner rivets.
    d=ImageDraw.Draw(im)
    d.line(diamond(inner)+[diamond(inner)[0]],fill='#d4a45d',width=2)
    for x,y in ((outer[0]+inset*.30,(top+bottom)/2),(outer[2]-inset*.30,(top+bottom)/2)):
        r=3*scale
        d.polygon([(x,y-r),(x+r,y),(x,y+r),(x-r,y)],fill='#f1d4a0',outline='#59402b')

    def plaque(y0,y1,x0,x1):
        c=7*scale
        points=[(x0+c,y0),(x1-c,y0),(x1,y0+c),(x1,y1-c),
                (x1-c,y1),(x0+c,y1),(x0,y1-c),(x0,y0+c)]
        d.polygon(points,fill='#211c21',outline='#d3a76b',width=2*scale)
        d.line((x0+c,y0+3*scale,x1-c,y0+3*scale),fill='#594332',width=scale)

    # Header: an ink panel with a separate tier cartouche, not a game banner.
    l=10*scale;r=W-10*scale
    plaque(0,(head-1)*scale,l,r)
    tier=row.get('tier') or '—'
    tier=tier if tier in ('T4','T5','T6','T7','T8') else '—'
    badge_w=max(38,round(width*.127))*scale
    badge_l=l+7*scale;badge_r=badge_l+badge_w
    d.rounded_rectangle((badge_l,7*scale,badge_r,(head-8)*scale),radius=4*scale,
                        fill='#6b442b',outline='#dcb679',width=scale)
    d.text(((badge_l+badge_r)/2,(head-1)*scale/2),tier,anchor='mm',font=_font(15*scale,True),fill='#ffe5ac')
    name=str(row.get('name') or 'Mapa sem nome')
    name_l=badge_r+8*scale;name_r=r-8*scale
    d.text(((name_l+name_r)/2,(head-1)*scale/2),name,anchor='mm',
           font=_fit_font(d,name,min(19,round(width*.049))*scale,name_r-name_l,True,True),fill='#f6dfb8')

    # Footer: three independent colored chest glyphs; unknown is not zero.
    y0=bottom-2*scale;y1=H-1
    plaque(y0,y1,l,r)
    unit=(r-l)/3
    for i,(kind,label,value) in enumerate(chest_counts(row)):
        x0=l+i*unit
        if i:d.line((x0,y0+9*scale,x0,y1-9*scale),fill='#654b35',width=scale)
        color,dark=COLORS[kind]
        icon_size=20*scale
        x=x0+7*scale;y=y0+9*scale
        # Original chest silhouette with an enamel inset and metal latch.
        d.rounded_rectangle((x,y+icon_size*.34,x+icon_size,y+icon_size*.88),radius=2*scale,
                            fill=dark,outline='#d9b782',width=scale)
        d.polygon([(x,y+icon_size*.35),(x+icon_size*.18,y+icon_size*.07),
                   (x+icon_size*.82,y+icon_size*.07),(x+icon_size,y+icon_size*.35)],
                  fill=color,outline='#e2c38f',width=scale)
        d.rectangle((x+icon_size*.42,y+icon_size*.30,x+icon_size*.59,y+icon_size*.58),
                    fill='#f2d6a5',outline='#68492c',width=scale)
        tx=x+icon_size+4*scale;avail=x0+unit-tx-4*scale
        d.text((tx,y0+7*scale),value,font=_fit_font(d,value,15*scale,avail),fill=color,anchor='lt')
        d.text((tx,y0+25*scale),label,font=_fit_font(d,label,10*scale,avail,False),fill='#e5d4bd',anchor='lt')
    return im.resize((width,height),Image.Resampling.LANCZOS)

def chroma_image(image):
    """Binary color key for Tk on Windows, no gray or magenta edge fringe."""
    return Image.composite(image.convert('RGB'),Image.new('RGB',image.size,TRANSPARENT_KEY),
                           image.getchannel('A').point(lambda value:255 if value>=110 else 0))
