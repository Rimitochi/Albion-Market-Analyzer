"""Compact Avalon catalogue information. All glyphs are original AMA art."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import tkinter as tk
from tkinter import ttk, font as tkfont
from PIL import Image, ImageDraw, ImageTk
import avalon as av

PAPER='#ecd2aa'
INK='#4b3325'
BRASS='#b48a51'
DARK='#443225'
LIGHT='#f5dfb6'
CHIP='#f4dfbc'
MUTED='#80694f'

@dataclass(frozen=True)
class Entry:
    icon:str
    text:str
    muted:bool=False

@dataclass(frozen=True)
class Section:
    title:str
    entries:tuple

def _count(data,key):
    value=data.get(key)
    return value if type(value) is int and value>=0 else None

def detail_sections(row):
    """Known empty and unknown are distinct; quantities are spot counts."""
    groups=[]
    spots=row.get('spots') or {}
    for key,label in (('big','Grandes'),('small','Pequenos')):
        values=spots.get(key)
        if not isinstance(values,list):entries=(Entry('unknown','Desconhecido',True),)
        elif not values:entries=(Entry('empty','Nenhum',True),)
        else:
            counts=Counter(v for v in values if isinstance(v,str))
            entries=tuple(Entry(k,f'{counts[k]} {label}') for k,label in av.RESOURCES.items() if counts[k])
            if not entries:entries=(Entry('unknown','Desconhecido',True),)
        groups.append(Section(label,entries))
    for field,label,spec in (
        ('chests','Baús',(('blue','Azul'),('green','Verde'),('four','Grupo ×4'),('yellow','Dourado'))),
        ('dungeons','DGs',(('solo','Solo'),('group','Grupo'),('raid','Raid'))),
    ):
        data=row.get(field) or {}
        entries=[]
        for key,name in spec:
            value=_count(data,key)
            entries.append(Entry(key,f"{value if value is not None else '—'} {name}",value in (None,0)))
        groups.append(Section(label,tuple(entries)))
    return tuple(groups)

def detail_flags(row,local):
    flags=[]
    captures=_count(local,'captures')
    if captures:
        last=str(local.get('last_capture') or local.get('date') or '')[:10]
        flags.append(Entry('camera',f'{captures} captura'+('s' if captures!=1 else '')+(f' • última {last}' if last else '')))
    if str(row.get('type','')).startswith('TUNNEL_HIDEOUT'):
        flags.append(Entry('shelter','Zona de abrigo'))
    if row.get('brecilien'):flags.append(Entry('compass','Brecilien (referência)'))
    return tuple(flags)

@lru_cache(maxsize=96)
def glyph(kind,size=22):
    """Small antialiased raster icons, designed without copying game art."""
    im=Image.new('RGBA',(96,96),(0,0,0,0));d=ImageDraw.Draw(im)
    outline='#503a29';gold='#f1d095'
    def poly(points,color,edge=outline,width=4):
        d.polygon(points,fill=color,outline=edge,width=width)
    def line(points,color=outline,width=5):
        d.line(points,fill=color,width=width,joint='curve')
    def chest(colors,box=(7,16,89,84)):
        l,t,r,b=box;w=r-l;h=b-t
        c,dark=colors
        p=lambda x,y:(round(l+x*w),round(t+y*h))
        edge=max(2,round(w*.054))
        d.rounded_rectangle((*p(.04,.32),*p(.96,.95)),radius=max(2,w//12),fill=dark,outline=outline,width=edge)
        poly([p(.04,.34),p(.17,.08),p(.83,.08),p(.96,.34),p(.96,.46),p(.04,.46)],c,outline,edge)
        line([p(.08,.48),p(.92,.48)],gold,edge)
        d.rounded_rectangle((*p(.43,.37),*p(.59,.65)),radius=max(1,w//24),fill=gold,outline=outline,width=max(1,edge//2))
    if kind in ('blue','green','yellow','four'):
        colors={'blue':('#76d7f5','#21618e'),'green':('#a4d96a','#416725'),'yellow':('#ffdc83','#9e651b')}
        if kind=='four':
            for x,y in ((4,6),(50,6),(4,50),(50,50)):chest(colors['green'],(x,y,x+42,y+40))
        else:chest(colors[kind])
    elif kind in ('ore','rock'):
        base,facet=('#708ea2','#c7e0e7') if kind=='ore' else ('#a69a89','#ded5c4')
        poly([(7,66),(19,31),(45,19),(55,39),(76,26),(90,58),(78,81),(27,86)],base)
        poly([(19,31),(45,19),(55,39),(39,55)],facet)
        poly([(55,39),(76,26),(90,58),(68,64)],facet)
        line([(27,86),(39,55),(68,64),(78,81)],outline,3)
        if kind=='ore':poly([(28,60),(35,49),(43,58),(37,69)],'#e4f7fc',outline,2)
    elif kind=='wood':
        for x,y in ((19,11),(8,37),(37,44)):
            poly([(x,y+29),(x+34,y),(x+50,y+10),(x+50,y+31),(x+17,y+59)],'#92613b')
            line([(x+15,y+30),(x+43,y+9)],'#d6a56d',4)
            d.ellipse((x,y+26,x+27,y+56),fill='#dbaf76',outline=outline,width=4)
            d.ellipse((x+7,y+34,x+20,y+48),outline='#89572f',width=3)
    elif kind=='fiber':
        line([(47,86),(48,30)],'#5a6f31',8)
        for pts,col in [([(47,62),(9,36),(9,12),(29,16),(50,43)],'#9bc46a'),
                        ([(50,51),(67,14),(88,9),(86,32),(63,60)],'#72a14c'),
                        ([(49,74),(28,45),(7,47),(16,69),(40,83)],'#7b9c48'),
                        ([(51,76),(73,45),(91,48),(84,71),(60,83)],'#b4cb76')]:
            poly(pts,col,'#475d30',3)
        line([(33,78),(64,78)],'#d5ad6e',9);line([(34,84),(64,84)],outline,3)
    elif kind=='hide':
        poly([(11,8),(31,20),(42,13),(54,13),(66,20),(85,8),(90,28),(75,43),(80,60),(90,82),(71,88),(58,79),(38,79),(25,88),(6,82),(16,60),(21,43),(6,28)],'#bf8957')
        line([(48,23),(43,36),(52,52),(47,70)],'#edc995',5)
        for y in (34,47,60):line([(29,y),(34,y+4)],'#8c5f3e',4);line([(67,y),(62,y+4)],'#8c5f3e',4)
    elif kind in ('solo','group','raid'):
        colors={'solo':'#87c872','group':'#71b8df','raid':'#c498e0'}
        d.rounded_rectangle((11,11,85,88),radius=26,fill='#826b56',outline=outline,width=4)
        d.rounded_rectangle((23,21,73,86),radius=21,fill='#302729',outline=gold,width=4)
        d.rounded_rectangle((33,33,63,80),radius=14,fill=colors[kind],outline='#59493b',width=3)
        for x in {'solo':[48],'group':[37,59],'raid':[30,48,66]}[kind]:
            d.ellipse((x-6,6,x+6,18),fill=colors[kind],outline=outline,width=2)
        line([(7,87),(89,87)],outline,5)
    elif kind=='camera':
        d.rounded_rectangle((8,25,88,82),radius=9,fill='#9e7a50',outline=outline,width=4)
        d.rounded_rectangle((27,15,49,31),radius=3,fill=gold,outline=outline,width=3)
        d.ellipse((32,31,70,71),fill='#30434e',outline=gold,width=5)
        d.ellipse((43,41,59,57),fill='#9cc7d7')
        d.rectangle((15,35,26,42),fill=gold)
    elif kind=='shelter':
        poly([(9,45),(48,12),(87,45),(77,45),(77,85),(19,85),(19,45)],'#b99163')
        poly([(37,56),(59,56),(59,85),(37,85)],'#63503b')
        line([(9,45),(48,12),(87,45)],'#e8bd7c',6)
    elif kind in ('compass','catalog'):
        d.ellipse((9,9,87,87),fill='#947144',outline=outline,width=4)
        d.ellipse((18,18,78,78),fill='#e2c493',outline=gold,width=3)
        poly([(48,19),(61,48),(48,77),(35,48)],'#b78342')
        poly([(48,19),(61,48),(48,46),(35,48)],'#77532e',outline,2)
    elif kind in ('notes','original'):
        poly([(21,7),(65,7),(81,23),(81,87),(15,87),(15,13)],'#efd3a0')
        poly([(65,7),(81,23),(65,23)],'#bb9058',outline,3)
        if kind=='notes':
            for y in (31,43,55,67):line([(28,y),(62,y)],'#806040',4)
            line([(57,75),(83,49)],'#8f6739',9)
        else:
            d.rectangle((27,34,69,73),fill='#695966',outline=outline,width=3)
            poly([(29,70),(44,45),(56,60),(66,49),(66,70)],'#9dc57c',outline,2)
    elif kind=='online':
        d.ellipse((10,10,86,86),fill='#b8d6d6',outline=outline,width=5)
        d.ellipse((31,10,65,86),outline='#526e71',width=4)
        line([(12,48),(84,48)],'#526e71',4)
        line([(22,29),(74,29)],'#526e71',3);line([(22,67),(74,67)],'#526e71',3)
    elif kind=='trash':
        poly([(22,29),(74,29),(69,87),(27,87)],'#c78068')
        d.rounded_rectangle((15,18,81,31),radius=3,fill='#efb28d',outline=outline,width=4)
        d.rectangle((35,10,61,19),fill='#b97660',outline=outline,width=3)
        for x in (37,48,59):line([(x,39),(x,75)],'#8a4e40',4)
    elif kind=='back':
        poly([(9,48),(40,17),(40,36),(82,36),(82,60),(40,60),(40,79)],'#b58a4c')
    else:
        d.ellipse((12,12,84,84),fill='#d9c3a1',outline='#806b52',width=4)
        if kind=='empty':line([(31,48),(65,48)],'#806b52',6)
        else:
            d.arc((32,26,64,57),180,510,fill='#806b52',width=6);d.ellipse((45,67,53,75),fill='#806b52')
    return im.resize((size,size),Image.Resampling.LANCZOS)

def flow_positions(width, sizes, gap=4):
    """Wrap actual measured widget/chip widths; no fixed screen resolution."""
    width=max(1,int(width));x=0;y=0;positions=[]
    for raw in sizes:
        w=min(width,max(1,int(raw)))
        if x and x+w>width:x=0;y+=1
        positions.append((x,y,w));x+=w+gap
    return positions

class IconBank:
    def __init__(self,master):self.master=master;self.images={}
    def get(self,kind,size=22):
        key=(kind,size)
        if key not in self.images:self.images[key]=ImageTk.PhotoImage(glyph(kind,size),master=self.master)
        return self.images[key]

class MapInfo(tk.Canvas):
    """One responsive themed card, sharing the map's warm bronze palette."""
    def __init__(self,parent,icons,background):
        super().__init__(parent,bg=background,highlightthickness=0,borderwidth=0,height=38,width=1)
        self.icons=icons;self.row=None;self.local={};self.heading='Selecione um mapa';self.message=''
        self.job=None;self.last_width=0
        default=tkfont.nametofont('TkDefaultFont',root=self)
        family=default.actual('family')
        self.heading_font=tkfont.Font(root=self,family=family,size=15,weight='bold')
        self.small_heading=tkfont.Font(root=self,family=family,size=11,weight='bold')
        self.normal=tkfont.Font(root=self,family=family,size=10)
        self.bold=tkfont.Font(root=self,family=family,size=10,weight='bold')
        self.bind('<Configure>',self._resize)
        self.bind('<Destroy>',self._destroy,add='+')
    def _destroy(self,_event=None):
        if self.job is not None:
            try:self.after_cancel(self.job)
            except tk.TclError:pass
            self.job=None
    def _resize(self,event):
        if event.width==self.last_width:return
        if self.job is not None:self.after_cancel(self.job)
        self.job=self.after(45,self.draw_card)
    def show(self,row=None,local=None,heading='',message=''):
        self.row=row;self.local=local or {};self.heading=heading or (row.get('name','Mapa') if row else 'Selecione um mapa')
        self.message=message
        if self.job is not None:self.after_cancel(self.job);self.job=None
        self.draw_card()
    def _fit(self,text,width,font):
        if font.measure(text)<=width:return text
        if font.measure('…')>width:return ''
        # Long local notes must not cause thousands of Tcl font measurements.
        lo,hi=0,len(text)
        while lo<hi:
            mid=(lo+hi+1)//2
            if font.measure(text[:mid]+'…')<=width:lo=mid
            else:hi=mid-1
        return text[:lo]+'…'
    def _icon(self,kind,x,y,size=20):
        self.create_image(x,y,image=self.icons.get(kind,size),anchor='nw',tags=('metadata',))
    def _chip(self,entry,x,y,w,h):
        self.create_rectangle(x,y+1,x+w,y+h-1,fill=CHIP,outline='#c7a77c',tags=('metadata',))
        self._icon(entry.icon,x+3,y+(h-20)//2)
        self.create_text(x+27,y+h//2,text=self._fit(entry.text,max(1,w-30),self.normal),
                         font=self.normal,fill=MUTED if entry.muted else INK,anchor='w',tags=('metadata',))
    def draw_card(self):
        self.job=None;self.delete('all')
        w=self.winfo_width()
        if w<=1:w=440
        self.last_width=w
        pad=9;head=34
        self.create_rectangle(1,1,w-2,head,fill=DARK,outline=BRASS,width=1)
        tier=(self.row or {}).get('tier','?')
        badge_w=48 if self.row else 0
        title_width=max(1,w-2*pad-badge_w-8)
        f=self.heading_font if self.heading_font.measure(self.heading)<=title_width else self.small_heading
        self.create_text(pad,head//2,text=self._fit(self.heading,title_width,f),font=f,fill=LIGHT,anchor='w')
        if self.row:
            self.create_rectangle(w-pad-badge_w,6,w-pad,head-6,fill='#ad7d45',outline='#e8c487')
            self.create_text(w-pad-badge_w/2,head//2,text=tier if tier in ('T4','T5','T6','T7','T8') else '—',font=self.bold,fill='#fff3d3')
        if not self.row:
            if self.message:
                self.create_text(pad,head+6,text=self.message,fill=INK,font=self.normal,anchor='nw',width=max(1,w-2*pad))
                bounds=self.bbox('all');head=max(head,bounds[3]+5 if bounds else head)
            self.configure(height=head+2);return
        y=head+4
        flags=detail_flags(self.row,self.local)
        if flags:
            widths=[29+self.normal.measure(e.text)+5 for e in flags]
            slots=flow_positions(w-2*pad,widths,5)
            for entry,(x,r,cw) in zip(flags,slots):
                self._icon(entry.icon,pad+x,y+r*23+1,18)
                self.create_text(pad+x+22,y+r*23+10,text=self._fit(entry.text,cw-23,self.normal),font=self.normal,fill=INK,anchor='w')
            y+=23*(max(r for _,r,_ in slots)+1)+2
        # Two resource sections can share a row on wide panels. Longer
        # sections wrap their actual measured icon chips on narrow screens.
        groups=detail_sections(self.row)
        label_w=max(self.bold.measure(g.title) for g in groups)+12
        h=max(25,self.normal.metrics('linespace')+9);space=4;avail=max(1,w-2*pad)
        x=0;line=0
        for group in groups:
            widths=[33+self.normal.measure(e.text) for e in group.entries]
            whole=label_w+sum(widths)+space*max(0,len(widths)-1)
            if x and x+whole>avail:x=0;line+=1
            self.create_text(pad+x,y+line*h+h//2,text=group.title,font=self.bold,fill=INK,anchor='w',tags=('metadata',))
            if whole<=avail-x:
                cx=x+label_w
                for item,cw in zip(group.entries,widths):
                    self._chip(item,pad+cx,y+line*h,cw,h);cx+=cw+space
                x=cx+10
            else:
                # Full-row group, wrapped below its own heading as needed.
                slots=flow_positions(max(1,avail-label_w),widths,space)
                for item,(cx,r,cw) in zip(group.entries,slots):
                    self._chip(item,pad+label_w+cx,y+(line+r)*h,cw,h)
                line+=max(r for _,r,_ in slots);x=avail
        y+=(line+1)*h+3
        note=self.local.get('notes','')
        if note:
            # Keep the map visible. The complete note remains in Notas e tiers.
            self._icon('notes',pad,y,18)
            self.create_text(pad+22,y+9,text=self._fit('Notas: '+str(note).replace('\n',' '),max(1,w-2*pad-22),self.normal),
                             font=self.normal,fill=INK,anchor='w',tags=('metadata',))
            y+=23
        paper=self.create_rectangle(1,head,w-2,y+1,fill=PAPER,outline=BRASS)
        self.tag_lower(paper)
        self.configure(height=y+2)

class ActionBar(ttk.Frame):
    """Real keyboard-accessible buttons, reflowing when the panel is narrow."""
    def __init__(self,parent,icons,actual,on_original,actions):
        super().__init__(parent)
        self.widgets=[];self.layout=();self.job=None
        style=ttk.Style(self)
        style.configure('Avalon.Action.TButton',padding=(6,4),background='#e5c59a',foreground=INK,bordercolor='#9a784f')
        style.configure('Avalon.Delete.TButton',padding=(6,4),background='#dfb8a3',foreground='#703a2d',bordercolor='#9c6953')
        style.map('Avalon.Delete.TButton',background=[('active','#f1cab4'),('pressed','#c48e77')])
        self.widgets.append(ttk.Checkbutton(self,text='Imagem original',image=icons.get('original',17),compound='left',variable=actual,command=on_original))
        for icon,title,command in actions:
            self.widgets.append(ttk.Button(self,text=title,image=icons.get(icon,18),compound='left',command=command,
                               style='Avalon.Delete.TButton' if icon=='trash' else 'Avalon.Action.TButton'))
        self.bind('<Configure>',self._schedule)
        self.bind('<Destroy>',self._destroy,add='+')
        self._schedule()
    def _destroy(self,_event=None):
        if self.job is not None:
            try:self.after_cancel(self.job)
            except tk.TclError:pass
            self.job=None
    def _schedule(self,_event=None):
        if self.job is not None:self.after_cancel(self.job)
        self.job=self.after_idle(self.reflow)
    def reflow(self):
        self.job=None;width=self.winfo_width()
        positions=flow_positions(width if width>1 else 650,[b.winfo_reqwidth()+5 for b in self.widgets],0)
        layout=tuple(positions)
        if layout==self.layout:return
        self.layout=layout
        row_h=max(b.winfo_reqheight() for b in self.widgets)+4
        for widget,(x,r,w) in zip(self.widgets,positions):
            widget.place(x=x,y=r*row_h+2,width=max(1,w-5),height=row_h-4)
        self.configure(height=(max(r for _,r,_ in positions)+1)*row_h)
