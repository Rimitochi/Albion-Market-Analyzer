"""Original AMA portal card. Rasterizes only the supplied map and local metadata."""
from pathlib import Path
import os
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageChops
import avalon_vision as vision
import avalon_fit as fit
import avalon as av
from avalon_details import glyph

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

def spot_chips(row):
    """Compact lookup legend, grouped by resource AND size, in fixed order.
    G = grande; P = pequeno. Show multipliers only when more than one spot.
    """
    result=[]
    for size,counts in av.spot_counts(row):
        if counts is None:
            result.append(('unknown',size+' —'))
        else:
            result.extend((kind,size+(f'×{n}' if n>1 else '')) for kind,n in counts)
    return tuple(result) or (('empty','Nenhum spot'),)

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

def map_art(image,reference=False):
    """Remove the old screenshot frame when detected. Never modify the archive.
    Unshaped/rectangular reference art is fitted intact, not blindly clipped.
    """
    geometry=fit.alpha_geometry(image) or fit.inner_geometry(image)
    if geometry is not None:
        if reference and not fit.complete_reference(image,geometry):return None,False
        return fit.aligned_art(image,geometry),True
    # A source without a verifiable outline is not a reliable reference.
    # Keep original local/imported images available for review instead.
    if reference:
        trimmed=vision.trim_neutral_padding(image).convert('RGBA')
        return (trimmed,True) if _diamond_source(trimmed) else (None,False)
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

def _spot_layout(row,width,scale=2):
    """Measure text and pack into compact rows; no spot is clipped or lost."""
    W=width*scale;panel_l=round(W*.055)
    avail=W-2*panel_l-14*scale
    icon_size=max(15,min(26,round(width*.047)))*scale
    font=_font(max(11,round(width*.033))*scale,True)
    gap=4*scale;rows=[];current=[];used=0
    for kind,label in spot_chips(row):
        chip_w=icon_size+round(font.getlength(label))+10*scale
        if current and used+gap+chip_w>avail:
            rows.append(tuple(current));current=[];used=0
        if current:used+=gap
        current.append((kind,label,chip_w));used+=chip_w
    if current:rows.append(tuple(current))
    line_h=max(icon_size+5*scale,round(width*.057)*scale)
    # Padding above/below plus one compact row per group that fits.
    return rows,font,icon_size,gap,line_h,round((len(rows)*line_h+8*scale)/scale)

def render_portal_card(image,row,width=420,reference=False):
    """Original cartographer's compass frame: wide amber rim, clear terrain
    and a single compact identification strip below. Shared by both previews.
    Only the supplied map is used; no game HUD, icons or artwork are added.
    """
    width=max(224,min(720,int(width)));scale=2;W=width*scale
    art,shaped=map_art(image,reference=reference)
    missing=art is None
    ratio=art.height/art.width if art is not None else .68
    margin=max(6,round(width*.022))
    rim_px=max(12,round(width*.050))
    inner_width=width-2*margin-2*rim_px
    map_h=round(max(width*.48,min(width*.88,inner_width*max(.50,min(.76,ratio))+margin+2+2*rim_px*.78))) if shaped else round(width*.68)
    # A single strip under the map replaces the former top/bottom panels.
    spot_rows,spot_font,spot_icon,spot_gap,spot_line,spot_extra=_spot_layout(row,width,scale)
    foot=max(49,round(width*.14));height=map_h+foot+spot_extra+margin+3;H=height*scale
    im=Image.new('RGBA',(W,H),(0,0,0,0));d=ImageDraw.Draw(im)
    cx=W/2;top=margin*scale;bottom=(map_h-2)*scale
    outer=(margin*scale,top,W-margin*scale,bottom)
    rim=rim_px*scale
    def inset(box,x,y):
        return (box[0]+x,box[1]+y,box[2]-x,box[3]-y)
    inner=inset(outer,rim,rim*.78)
    # Broad amber bevel, drawn with nested chamfered compass shapes.
    # The muted brown and gold contour is custom AMA artwork, not the game frame.
    d.polygon(diamond(outer,.034),fill='#3c2921')
    bevel=inset(outer,1.8*scale,1.8*scale)
    d.polygon(diamond(bevel,.034),fill='#d0a066')
    d.polygon(diamond(inset(outer,4*scale,3*scale),.034),fill='#e3bc80')
    d.polygon(diamond(inset(outer,rim*.55,rim*.45),.034),fill='#ad7842')
    d.polygon(diamond(inset(inner,-2*scale,-2*scale),.034),fill='#76502e')
    d.polygon(diamond(inner,.034),fill='#302a3b')
    iw,ih=max(1,round(inner[2]-inner[0])),max(1,round(inner[3]-inner[1]))
    if missing:
        resized=None
    elif shaped:
        resized=art.resize((iw,ih),Image.Resampling.LANCZOS)
        mask=Image.new('L',resized.size)
        ImageDraw.Draw(mask).polygon(diamond((0,0,resized.width-1,resized.height-1),.025),fill=255)
        resized.putalpha(ImageChops.multiply(resized.getchannel('A'),mask))
    else:
        # A rectangular reference is never cut into a diamond at the cost of
        # losing corners/markers. It is contained in the recessed terrain bed.
        factor=.94/(art.width/iw+art.height/ih)
        resized=art.resize((max(1,round(art.width*factor)),max(1,round(art.height*factor))),Image.Resampling.LANCZOS)
    if resized is not None:
        im.alpha_composite(resized,(round(cx-resized.width/2),round((top+bottom-resized.height)/2)))
    else:
        # Keep all catalogue facts visible, but do not show a misleading,
        # cropped library image. This card also serves the desktop hover.
        cy=(top+bottom)/2
        d.text((cx,cy-8*scale),'Sem mapa de referência',font=_fit_font(d,'Sem mapa de referência',max(12,round(width*.043))*scale,iw*.78),fill='#f1d1a3',anchor='mm')
        d.text((cx,cy+13*scale),'Capture com N',font=_font(max(10,round(width*.032))*scale),fill='#d4baa0',anchor='mm')

    d=ImageDraw.Draw(im)
    border=diamond(inner,.034)
    d.line(border+[border[0]],fill='#e5c490',width=max(1,scale))
    # Faceted direction tips and small engraved compass initials. No copied
    # controls or game symbols. Lettered tips are for the diamond orientation;
    # an unshaped reference has neutral marks instead.
    cy=(top+bottom)/2
    tips=[(cx,top+rim*.33,'N'),(outer[2]-rim*.29,cy,'E'),
          (cx,bottom-rim*.29,'S'),(outer[0]+rim*.29,cy,'W')]
    radius=max(7,round(width*.026))*scale
    for x,y,letter in tips:
        # A distinctive dark enamel lozenge visually joins the compass rim.
        d.polygon([(x,y-radius),(x+radius,y),(x,y+radius),(x-radius,y)],
                  fill='#543a2c',outline='#f0cf93',width=max(1,scale))
        if shaped:
            d.text((x,y),letter,font=_font(max(10,round(width*.036))*scale,True,True),
                   fill='#fff0ce',anchor='mm',stroke_width=0)
        else:
            d.ellipse((x-scale,y-scale,x+scale,y+scale),fill='#f4d395')

    # Compact, connected leather-and-brass nameplate beneath the south tip.
    y0=bottom+3*scale;y1=H-2*scale
    panel_l=round(W*.055);panel_r=W-panel_l;ch=7*scale
    panel=[(panel_l+ch,y0),(panel_r-ch,y0),(panel_r,y0+ch),(panel_r,y1-ch),
           (panel_r-ch,y1),(panel_l+ch,y1),(panel_l,y1-ch),(panel_l,y0+ch)]
    d.polygon(panel,fill='#32271f',outline='#bd955f',width=2*scale)
    d.line((panel_l+ch,y0+3*scale,panel_r-ch,y0+3*scale),fill='#f2cf94',width=scale)
    base_y1=y1-spot_extra*scale
    info_h=base_y1-y0;line_y=y0+info_h*.31
    tier=row.get('tier') or '—'
    tier=tier if tier in ('T4','T5','T6','T7','T8') else '—'
    badge_w=max(34,round(width*.102))*scale
    badge_l=panel_l+7*scale;badge_r=badge_l+badge_w
    badge_h=max(16,round(width*.047))*scale
    d.rounded_rectangle((badge_l,line_y-badge_h/2,badge_r,line_y+badge_h/2),
                        radius=3*scale,fill='#ad7d45',outline='#e5c590',width=scale)
    d.text(((badge_l+badge_r)/2,line_y),tier,anchor='mm',
           font=_font(max(12,round(width*.036))*scale,True),fill='#fff4d7')
    name=str(row.get('name') or 'Mapa sem nome')
    name_l=badge_r+6*scale;name_r=panel_r-8*scale
    d.text(((name_l+name_r)/2,line_y),name,anchor='mm',
           font=_fit_font(d,name,max(15,round(width*.043))*scale,name_r-name_l,True,True),fill='#ffe5bd')
    # Three emblem/count pairs, all on one line, no space-consuming captions.
    # The main catalogue still shows textual labels and full metadata.
    line_y=y0+info_h*.74
    unit=(panel_r-panel_l-14*scale)/3
    for i,(kind,label,value) in enumerate(chest_counts(row)):
        x0=panel_l+7*scale+i*unit
        color,dark=COLORS[kind]
        icon_size=max(15,round(width*.049))*scale
        available=unit-icon_size-9*scale
        font=_fit_font(d,value,max(12,round(width*.035))*scale,available)
        tw=d.textlength(value,font=font)
        x=x0+(unit-icon_size-4*scale-tw)/2;y=line_y-icon_size*.46
        # Original enamel chest glyphs, independent of the game assets.
        d.rounded_rectangle((x,y+icon_size*.34,x+icon_size,y+icon_size*.88),
                            radius=2*scale,fill=dark,outline='#d9b782',width=scale)
        d.polygon([(x,y+icon_size*.35),(x+icon_size*.18,y+icon_size*.07),
                   (x+icon_size*.82,y+icon_size*.07),(x+icon_size,y+icon_size*.35)],
                  fill=color,outline='#e2c38f',width=scale)
        d.rectangle((x+icon_size*.42,y+icon_size*.30,x+icon_size*.59,y+icon_size*.58),
                    fill='#f2d6a5',outline='#68492c',width=scale)
        d.text((x+icon_size+4*scale,line_y),value,font=font,fill=color,anchor='lm')
    # A thin divider keeps the chest counts separate from resource spots.
    # Warm parchment chips make the original resource icons legible against
    # the darker nameplate. G/P represent size, not the tier of the resource.
    d.line((panel_l+7*scale,base_y1,panel_r-7*scale,base_y1),fill='#866441',width=scale)
    for index,items in enumerate(spot_rows):
        total=sum(cw for _,_,cw in items)+spot_gap*(len(items)-1)
        x=round((W-total)/2);y=base_y1+4*scale+index*spot_line
        for kind,label,cw in items:
            d.rounded_rectangle((x,y,x+cw-1,y+spot_line-2*scale),radius=3*scale,
                                fill='#e9cda2',outline='#a87e49',width=scale)
            im.alpha_composite(glyph(kind,spot_icon),(x+3*scale,y+(spot_line-2*scale-spot_icon)//2))
            d.text((x+spot_icon+5*scale,y+(spot_line-2*scale)/2),label,
                   font=spot_font,fill='#493325',anchor='lm')
            x+=cw+spot_gap
    output=im.resize((width,height),Image.Resampling.LANCZOS)
    if missing:output.info['reference_unavailable']=True
    return output

def chroma_image(image):
    """Binary color key for Tk on Windows, no gray or magenta edge fringe."""
    return Image.composite(image.convert('RGB'),Image.new('RGB',image.size,TRANSPARENT_KEY),
                           image.getchannel('A').point(lambda value:255 if value>=110 else 0))
