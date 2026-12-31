"""Decisões de captura e configuração do atlas estático."""
from dataclasses import dataclass
from pathlib import Path
from math import isfinite
import json
import base64
import re
from uuid import uuid4
import avalon as av

class HoverGate:
    """Consultas limitadas por parada; ausência exige leituras concordantes."""
    MAX_TRIES=3

    def __init__(self):
        self.generation=0
        self.reset()

    def reset(self):
        self.generation+=1
        self.window=None; self.anchor=None; self.since=0.; self.tries=0
        self.last_click=False; self.clicked=False; self.last_read=-100.; self.resolved=False
        self.clear_unknown()

    def clear_unknown(self):
        self.unknown=None; self.unknown_count=0

    @staticmethod
    def near(first,second,radius=16):
        return bool(first and second and max(abs(first[0]-second[0]),abs(first[1]-second[1]))<=radius)

    def matches(self,hwnd,cursor,generation=None):
        return (hwnd==self.window and self.near(self.anchor,cursor)
                and (generation is None or generation==self.generation))

    def mark_success(self,hwnd,cursor):
        if self.matches(hwnd,cursor):
            self.resolved=True;self.clear_unknown()

    def confirm_unknown(self,name):
        """Nunca conclui ausência no primeiro OCR. Só na última tentativa,
        com pelo menos duas leituras consecutivas iguais do mesmo portal."""
        key=av.name_key(name)
        if not key:
            self.clear_unknown();return False
        if key==self.unknown:self.unknown_count+=1
        else:self.unknown=key;self.unknown_count=1
        return self.tries>=self.MAX_TRIES and self.unknown_count>=2

    def track(self,hwnd,cursor,now):
        # Mesmo enquanto o OCR trabalha, invalida resultados se o cursor
        # sair e voltar ao mesmo ponto ou a janela perder o foco.
        if hwnd is None or cursor is None:
            if self.window is not None:self.reset()
            return False
        x,y,down=cursor
        if hwnd!=self.window:
            self.reset();self.window=hwnd
        if not self.near(self.anchor,(x,y),12):
            self.generation+=1;self.clear_unknown()
            self.anchor=(x,y);self.since=now;self.tries=0;self.clicked=False;self.resolved=False
        if down and not self.last_click:
            self.generation+=1;self.clear_unknown()
            self.clicked=True;self.since=now;self.tries=0;self.resolved=False
        self.last_click=down
        return True

    def feed(self, hwnd, cursor, now, available=True):
        if not self.track(hwnd,cursor,now):return False
        if not available or now-self.last_read<.45:return False
        dwell=now-self.since
        if self.clicked and dwell>=.12:
            self.clicked=False;self.tries=1;self.resolved=False
        elif not self.clicked and not self.resolved and ((self.tries==0 and dwell>=.35) or (self.tries==1 and dwell>=1.2) or (self.tries==2 and dwell>=2.6)):
            self.tries+=1
        else:return False
        self.last_read=now
        return True

@dataclass(frozen=True)
class Calibration:
    size: tuple
    title: tuple
    crop: tuple

    @staticmethod
    def rectangle(box):
        if not isinstance(box,(tuple,list)) or len(box)!=4:
            raise ValueError('Região inválida.')
        a,b,c,d=map(float,box)
        if not all(isfinite(v) and 0<=v<=1 for v in (a,b,c,d)) or c-a<.015 or d-b<.01:
            raise ValueError('Selecione uma região maior dentro da imagem.')
        return a,b,c,d

    @classmethod
    def make(cls,size,title,crop=(0.,0.,1.,1.)):
        if len(size)!=2 or any(int(v)<100 for v in size):raise ValueError('Resolução inválida.')
        return cls(tuple(map(int,size)),cls.rectangle(title),cls.rectangle(crop))

    def compatible(self,image):
        return tuple(image.size)==self.size

    def region(self,image,kind):
        if not self.compatible(image):raise ValueError('Resolução mudou; calibre novamente.')
        box=self.title if kind=='title' else self.crop
        w,h=image.size
        return image.crop((round(box[0]*w),round(box[1]*h),round(box[2]*w),round(box[3]*h)))

    def save(self,root):
        path=Path(root)/'avalon'/'calibracao.json'
        av.atomic_write(path,lambda out:out.write_text(json.dumps({'size':self.size,'title':self.title,'crop':self.crop}),encoding='utf-8'))

    @classmethod
    def load(cls,root):
        try:
            data=json.loads((Path(root)/'avalon'/'calibracao.json').read_text(encoding='utf-8'))
            return cls.make(data['size'],data['title'],data['crop'])
        except (OSError,ValueError,TypeError,KeyError):return None

def title_key(text,records):
    """Somente nome completo isolado na área calibrada; não aceita texto de chat/tooltips."""
    found=set()
    for line in str(text).splitlines():
        key=av.name_key(line)
        if key in records:
            found.add(key)
    # WinRT normalmente devolve uma única linha de texto. Permite nomes com
    # espaços/hífens, sem adivinhar ou salvar nomes parecidos.
    return next(iter(found)) if len(found)==1 else None

def plausible_unknown(text,records):
    """Uma sugestão, nunca um registro confirmado."""
    result=[]
    for line in str(text).splitlines():
        name=line.strip().replace('–','-')
        match=re.search(r'(?<![A-Za-z])[A-Za-z]{3,24}(?: *- *[A-Za-z]{2,24}){1,3}(?![A-Za-z])',name)
        if match:
            candidate=match.group()
            if av.name_key(candidate) not in records:result.append(candidate)
    return result[0] if len(result)==1 else ''

class Drafts:
    def __init__(self,root):
        self.root=Path(root)/'avalon'/'pendentes'

    def paths(self,key):
        if not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('Captura inválida.')
        return self.root/(key+'.png'),self.root/(key+'.json')

    def add(self,image,name,signature=None):
        key=uuid4().hex
        img,info=self.paths(key)
        av.atomic_write(img,lambda p:image.convert('RGB').save(p,format='PNG',compress_level=3))
        data={'name':name}
        if signature is not None:data['signature']=base64.b64encode(signature).decode('ascii')
        av.atomic_write(info,lambda p:p.write_text(json.dumps(data),encoding='utf-8'))
        return key

    def add_unique(self,image,name):
        # Images of the same layout can vary slightly when a player marker
        # moves. Compare compact central signatures, not file size or timestamp.
        from avalon_vision import map_signature,map_signature_distance
        signature=map_signature(image);namekey=av.name_key(name)
        # Only automatic captures have signatures; never delete or replace
        # old manual drafts. Bounded lookback keeps background activity cheap.
        for key in self.keys()[-40:]:
            try:
                _,info=self.paths(key);data=json.loads(info.read_text(encoding='utf-8'))
                oldname=av.name_key(data.get('name',''))
                if namekey and oldname and namekey!=oldname:continue
                old=base64.b64decode(data.get('signature',''),validate=True)
                # Never conflate differently named maps; for unnamed captures,
                # require almost identical pixels in the actual map interior.
                limit=4.0 if namekey and oldname==namekey else 1.5
                if map_signature_distance(signature,old)<=limit:return key,False
            except (OSError,ValueError,TypeError):continue
        return self.add(image,name,signature),True

    def keys(self):
        return [p.stem for p in sorted(self.root.glob('*.json'),key=lambda p:p.stat().st_mtime)
                if re.fullmatch('[a-f0-9]{32}',p.stem) and p.with_suffix('.png').is_file()]

    def name(self,key):
        _,info=self.paths(key)
        return json.loads(info.read_text(encoding='utf-8')).get('name','')

    def load(self,key):
        img,info=self.paths(key)
        return av.safe_image(img),json.loads(info.read_text(encoding='utf-8')).get('name','')

    def remove(self,key):
        img,info=self.paths(key)
        img.unlink(missing_ok=True);info.unlink(missing_ok=True)
