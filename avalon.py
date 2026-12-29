"""Catálogo estático de Avalon e acervo local. Não lê dados do cliente ou rotas."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from PIL import Image, ImageOps

ASSETS = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
CATALOG_SOURCE = 'https://github.com/Pililink/Avalon-Atlas'
DETAIL_SOURCE = 'https://allthingsalbion.com/en/zones/roads'
MAP_URL = 'https://raw.githubusercontent.com/Pililink/Avalon-Atlas/b99f7abf064935a966813b394aad5456f653c165/public/static/maps/'
RESOURCES = {'ore':'Minério','wood':'Madeira','fiber':'Fibra','hide':'Couro','rock':'Pedra'}
CHESTS = {'green':'Verde','four':'Grupo de 4 verdes','blue':'Azul','yellow':'Dourado'}
DUNGEONS = {'solo':'Solo','group':'Grupo','raid':'Avalon / raid'}
MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 32_000_000

def name_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value)).lower() if c.isascii() and c.isalnum())

def valid_name(name):
    name = ' '.join(str(name).strip().split())
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 -]{1,78}[A-Za-z0-9]', name):
        raise ValueError('Informe o nome completo do mapa (letras, números, espaços ou hífens).')
    return name

def read_catalog(path=ASSETS / 'avalon_catalog.json'):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return {name_key(row['name']): row for row in data}

def exact_names(text, records):
    """Reconhece somente nomes inteiros, aceitando hífens e separadores do OCR."""
    tokens = re.findall(r'[A-Za-z0-9]+', text.lower())
    found = set()
    for i in range(len(tokens)):
        word = ''
        for token in tokens[i:i+8]:
            word += token
            if len(word) > 80:
                break
            if word in records:
                found.add(word)
    return sorted(found)

def matches(row, query='', tier='Todos', resource='Todos', size='Todos', content='Todos', saved=False):
    if query and name_key(query) not in name_key(row['name']):
        return False
    if tier != 'Todos' and row.get('tier') != tier:
        return False
    if size != 'Todos' or resource != 'Todos':
        groups = row.get('spots', {})
        values = groups.get({'Grandes':'big','Pequenos':'small'}.get(size), []) if size != 'Todos' else groups.get('big',[]) + groups.get('small',[])
        if not values or (resource != 'Todos' and resource not in values):
            return False
    if content == 'Com imagem local' and not saved:
        return False
    if content == 'Sem imagem local' and saved:
        return False
    if content in CHESTS and not row.get('chests',{}).get(content):
        return False
    if content in DUNGEONS and not row.get('dungeons',{}).get(content):
        return False
    if content == 'Abrigo' and not row.get('type','').startswith('TUNNEL_HIDEOUT'):
        return False
    if content == 'Brecilien (catálogo)' and not row.get('brecilien'):
        return False
    return True

def safe_image(source):
    """Abre uma imagem raster com limites explícitos; mantém resolução original."""
    with Image.open(source) as img:
        w,h = img.size
        if w <= 0 or h <= 0 or w*h > MAX_PIXELS:
            raise ValueError('Imagem muito grande; limite de 32 megapixels.')
        if img.format not in ('PNG','JPEG','WEBP','BMP'):
            raise ValueError('Use uma imagem PNG, JPEG, WebP ou BMP.')
        return ImageOps.exif_transpose(img).convert('RGB')

def remote_image(row):
    slug = row['name'].lower()
    if not re.fullmatch(r'[a-z0-9-]+',slug):
        raise ValueError('Mapa não possui imagem de referência.')
    url = MAP_URL + quote(slug) + '.webp'
    with urlopen(Request(url,headers={'User-Agent':'AlbionMarketAnalyzer/Avalon'}),timeout=8) as response:
        if urlsplit(response.geturl()).hostname != 'raw.githubusercontent.com':
            raise ValueError('Origem de imagem inesperada.')
        data = response.read(MAX_IMAGE_BYTES+1)
        if len(data)>MAX_IMAGE_BYTES:
            raise ValueError('Imagem remota acima do limite.')
    return safe_image(BytesIO(data))

def atomic_write(path, writer):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.ama-',delete=False) as f:
        temp = Path(f.name)
    try:
        writer(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

class Archive:
    """Um PNG sem perda por mapa, mais notas independentes do mercado."""
    def __init__(self, root):
        self.root = Path(root)/'avalon'
        self.index = self.root/'mapas.json'
        self.local = {}
        if self.index.exists():
            raw = json.loads(self.index.read_text(encoding='utf-8'))
            if not isinstance(raw,dict):
                raise ValueError('Índice local inválido.')
            for k,row in raw.items():
                if isinstance(row,dict) and k == name_key(row.get('name','')):
                    self.local[k] = row

    def path(self,key):
        return self.root/(sha256(key.encode('utf-8')).hexdigest()+'.png')

    def has(self,key):
        return self.path(key).is_file()

    def records(self,base):
        combined = dict(base)
        for key,row in self.local.items():
            if key not in combined:
                combined[key] = {'name':row['name'],'tier':row.get('tier','?'),'spots':{},'chests':{},'dungeons':{}}
        return combined

    def update(self,name,tier=None,notes=None,image=None):
        name=valid_name(name)
        key=name_key(name)
        info=dict(self.local.get(key,{}))
        info.update(name=name)
        if tier in ('T4','T5','T6','T7','T8','?'):
            info['tier']=tier
        if notes is not None:
            info['notes']=str(notes).strip()[:5000]
        if image is not None:
            if image.width*image.height>MAX_PIXELS:
                raise ValueError('Imagem muito grande.')
            atomic_write(self.path(key),lambda p:image.convert('RGB').save(p,format='PNG',compress_level=3))
            info['date']=datetime.now(timezone.utc).isoformat()
        updated={**self.local,key:info}
        atomic_write(self.index,lambda p:p.write_text(json.dumps(updated,ensure_ascii=False,indent=2),encoding='utf-8'))
        self.local=updated
        return key

def spot_summary(row,size):
    if 'spots' not in row or size not in row['spots']:
        return 'Desconhecidos'
    counts=Counter(row['spots'][size])
    return '  •  '.join(f'{n} {RESOURCES[k]}' for k,n in counts.items() if k in RESOURCES) or 'Nenhum catalogado'
