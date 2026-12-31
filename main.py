"""Albion Market Analyzer V5.1.7 — estimativas, não ordens de mercado garantidas."""
import json, re, math, time, threading, queue, traceback, unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
import sqlite3, zlib, copy, hashlib, os, sys
from bisect import bisect_left
from collections import deque, ChainMap
from urllib.parse import quote
from pathlib import Path
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from contextlib import contextmanager
from statistics import median
import tkinter as tk
from tkinter import ttk, messagebox, font as tkfont
UI_FONT="Trebuchet MS"
if __name__ == "__main__" and not getattr(sys, "frozen", False) and len(sys.argv) == 1:
    from ambiente_ama import start_if_needed
    start_if_needed(__file__)
try:
    from PIL import Image, ImageTk
    from io import BytesIO
except ImportError:
    Image = ImageTk = None
import requests
import historico as hist
import demanda as dm
from painel_historico import History, totals, fmt
from ama_update_config import APP_VERSION
from ama_update_ui import UpdatePanel
from filtros import Filters, FilterTable, EMPTY
AMA_LABEL=".".join(map(str,APP_VERSION[:3]))+" Auto "+str(APP_VERSION[3])

ROOT = (Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local')) / 'AlbionMarketAnalyzer') if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
ROOT.mkdir(parents=True,exist_ok=True)
CITIES = ['Bridgewatch','Caerleon','Fort Sterling','Lymhurst','Martlock','Thetford','Brecilien','Black Market']
ROYAL = CITIES[:6]
PRODUCTION_CITIES = CITIES[:7]
REF = {'CLOTH':'Lymhurst','LEATHER':'Martlock','METALBAR':'Thetford','PLANKS':'Fort Sterling','STONEBLOCK':'Bridgewatch'}
DEFAULT = dict(roi_minimo=5,lucro_minimo=1000,margem_seguranca=3,estacoes={},carga_kg=0,servidor='west',premium=True,capital=5000000,foco_disponivel=10000,eficiencia_foco=0,taxa_nutricao_estacao=400,idade_max_horas=24,idade_max_ofertas_horas=6,vendas_min_dia=5,participacao=15,dias=3,lote_max=1000,lote_estimado_max=100,auto_orderbook_items=100,imposto_premium=4,imposto_sem_premium=8,taxa_ordem=2.5,transporte_un=0,cidades_compra=ROYAL+['Brecilien'],cidades_venda=CITIES,cidades_producao=PRODUCTION_CITIES,bonus_diario={},bonus_craft={},usar_foco=True,exigir_volume=False,mostrar_prejuizo=True,multi_api=True)
QUALITY_LABELS={1:'Normal',2:'Boa',3:'Excepcional',4:'Excelente',5:'Obra-prima'}
OLD_DEFAULTS={'idade_max_horas':6,'vendas_min_dia':15,'participacao':10,'lote_estimado_max':25,'auto_orderbook_items':30,'exigir_volume':True}
def setting_number(key, value, previous, label=None):
    """Blank inputs keep the saved number; invalid saved numbers fall back to defaults."""
    label=label or key
    def parse(raw):
        if isinstance(raw,bool):raise ValueError()
        number=float(str(raw).strip().replace(',', '.'))
        if not math.isfinite(number) or number<0:raise ValueError()
        return number
    if not str(value).strip():
        for raw in (previous,DEFAULT[key]):
            try:return parse(raw)
            except (ValueError,TypeError,OverflowError):continue
    else:
        try:return parse(value)
        except (ValueError,TypeError,OverflowError):pass
    raise ValueError(f'{label}: informe um número válido, maior ou igual a zero.')

def migrate_config(saved):
    cfg={**DEFAULT,**saved}
    if saved.get('motor_config') not in ('5.1.6','5.1.7'):
        for key,value in OLD_DEFAULTS.items():
            if key not in saved or saved[key]==value:cfg[key]=DEFAULT[key]
    cfg['motor_config']='5.1.7'
    return cfg
CONFIG=ROOT/'config_v2.json'; HISTORY=ROOT/'historico_v2.json'; CATALOG=ROOT/'items.json'
NAMES=ROOT/'nomes_itens_ptbr.json'
ICON_DIR=ROOT/'icones_v4'
NAMES_URL='https://raw.githubusercontent.com/ao-data/ao-bin-dumps/master/formatted/items.json'
RECIPES_URL='https://raw.githubusercontent.com/ao-data/ao-bin-dumps/master/items.json'
CITY_LABEL={'Black Market':'Mercado Negro'}
CITY_COLORS={'Bridgewatch':'#d58b28','Caerleon':'#a64447','Fort Sterling':'#647b95','Lymhurst':'#4a9958','Martlock':'#527ebd','Thetford':'#8565b5','Brecilien':'#349a91','Black Market':'#34313d'}
CITY_INITIAL={c:c[0].upper() for c in CITIES}
CITY_INITIAL['Black Market']='M'  # Mercado Negro
CITY_COLORS['Fort Sterling']='#8999a9'
CITY_COLORS['Brecilien']='#349a91'
PAGE_SIZE=100

def download_json(path,url):
    r=requests.get(url,timeout=(10,90));r.raise_for_status();data=r.json()
    if not isinstance(data,(dict,list)) or not data:raise ValueError('Catálogo vazio ou inválido')
    save(path,data);return data

def _load_names():
    data=load(NAMES,{})
    if not data:data=download_json(NAMES,NAMES_URL)
    if isinstance(data,dict):data=data.get('items',[])
    if not isinstance(data,list):raise ValueError('Formato inesperado do catálogo de traduções.')
    names={}
    for e in data:
        if not isinstance(e,dict):continue
        uid=e.get('UniqueName') or e.get('uniqueName') or e.get('@uniquename')
        loc=e.get('LocalizedNames') or e.get('localizedNames') or {}
        if not isinstance(loc,dict):continue
        name=loc.get('PT-BR') or loc.get('pt-BR') or loc.get('pt-br')
        if uid and name:names[uid]=name
    if not names:raise ValueError('Não encontrei nomes PT-BR no catálogo de traduções.')
    return names

def display_name(uid,names):
    tier=re.match(r'T(\d+)_',uid);ench=re.search(r'@(\d+)$|_LEVEL(\d+)',uid)
    suffix=f' [T{tier[1]}.{next((x for x in ench.groups() if x),"0") if ench else "0"}]' if tier else ''
    base=uid.split('@')[0]; plain=re.sub(r'_LEVEL[1-4]$','',base)
    name=names.get(uid) or names.get(base) or names.get(plain)
    return (name or ('Item sem tradução: '+uid))+suffix

def norm_text(s):
    lowered=str(s).lower()
    if lowered.isascii():return lowered
    return ''.join(c for c in unicodedata.normalize('NFKD',lowered) if not unicodedata.combining(c))


def load(path, default):
    if not path.exists(): return default
    with path.open(encoding='utf-8-sig') as f: return json.load(f)
def save(path,data):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(path)
def aslist(v): return v if isinstance(v,list) else [v] if isinstance(v,dict) else []
def raw_resource_type(uid):
    m=re.fullmatch(r'T[1-8]_(FIBER|HIDE|ORE|WOOD|ROCK)(?:_LEVEL[1-4])?(?:@[1-4])?',uid)
    return m.group(1) if m else None

def refine_type(uid):
    m=re.fullmatch(r'T[2-8]_(CLOTH|LEATHER|METALBAR|PLANKS|STONEBLOCK)(?:_LEVEL[1-4])?(?:@[1-4])?',uid)
    return m.group(1) if m else None


# Uma chave estável para a família de produção, usada no filtro e no RRR.
# (grupo, nome em português, cidade de especialidade, elegível ao bônus diário)
FAMILIES = {
    'sword': ('Armas — Guerreiro','Espadas','Lymhurst',True),
    'axe': ('Armas — Guerreiro','Machados','Martlock',True),
    'mace': ('Armas — Guerreiro','Maças','Thetford',True),
    'hammer': ('Armas — Guerreiro','Martelos','Fort Sterling',True),
    'crossbow': ('Armas — Guerreiro','Bestas','Bridgewatch',True),
    'knuckles': ('Armas — Guerreiro','Luvas de guerra','Caerleon',True),
    'bow': ('Armas — Caçador','Arcos','Lymhurst',True),
    'spear': ('Armas — Caçador','Lanças','Fort Sterling',True),
    'dagger': ('Armas — Caçador','Adagas','Bridgewatch',True),
    'quarterstaff': ('Armas — Caçador','Bordões','Martlock',True),
    'naturestaff': ('Armas — Caçador','Cajados da natureza','Thetford',True),
    'shapeshifterstaff': ('Armas — Caçador','Cajados metamorfos','Caerleon',True),
    'firestaff': ('Armas — Mago','Cajados de fogo','Thetford',True),
    'holystaff': ('Armas — Mago','Cajados sagrados','Fort Sterling',True),
    'arcanestaff': ('Armas — Mago','Cajados arcanos','Lymhurst',True),
    'froststaff': ('Armas — Mago','Cajados de gelo','Martlock',True),
    'cursestaff': ('Armas — Mago','Cajados amaldiçoados','Bridgewatch',True),
    'plate_helmet': ('Armaduras — Placa','Capacetes de placa','Fort Sterling',True),
    'plate_armor': ('Armaduras — Placa','Peitorais de placa','Bridgewatch',True),
    'plate_shoes': ('Armaduras — Placa','Botas de placa','Martlock',True),
    'leather_helmet': ('Armaduras — Couro','Capuzes de couro','Lymhurst',True),
    'leather_armor': ('Armaduras — Couro','Casacos de couro','Thetford',True),
    'leather_shoes': ('Armaduras — Couro','Sapatos de couro','Lymhurst',True),
    'cloth_helmet': ('Armaduras — Tecido','Capuzes de tecido','Thetford',True),
    'cloth_armor': ('Armaduras — Tecido','Túnicas de tecido','Fort Sterling',True),
    'cloth_shoes': ('Armaduras — Tecido','Sandálias de tecido','Bridgewatch',True),
    'offhands': ('Mão secundária','Escudos, tochas e tomos','Martlock',True),
    'CLOTH': ('Refino','Tecido','Lymhurst',True),
    'LEATHER': ('Refino','Couro','Martlock',True),
    'METALBAR': ('Refino','Barras de metal','Thetford',True),
    'PLANKS': ('Refino','Tábuas de madeira','Fort Sterling',True),
    'STONEBLOCK': ('Refino','Blocos de pedra','Bridgewatch',True),
    'bags': ('Acessórios','Bolsas','Brecilien',True),
    'capes': ('Acessórios','Capas comuns','Brecilien',True),
    'tools': ('Coleta','Ferramentas','Caerleon',True),
    'gathering': ('Coleta','Equipamentos de coleta','Caerleon',True),
    'food': ('Consumíveis','Comidas','Caerleon',True),
    'potions': ('Consumíveis','Poções','Brecilien',True),
    'mounts': ('Outros produtos','Montarias',None,False),
    'faction_capes': ('Acessórios','Capas especiais / de facção',None,False),
    'royal_armor': ('Outros produtos','Armaduras reais',None,False),
    'furniture': ('Outros produtos','Móveis',None,False),
    'journals': ('Outros produtos','Diários',None,False),
    'artifacts': ('Outros produtos','Artefatos',None,False),
    'raw_FIBER': ('Recursos brutos','Fibras',None,False),
    'raw_HIDE': ('Recursos brutos','Peles',None,False),
    'raw_ORE': ('Recursos brutos','Minérios',None,False),
    'raw_WOOD': ('Recursos brutos','Madeiras',None,False),
    'raw_ROCK': ('Recursos brutos','Pedras',None,False),
    'other': ('Outros produtos','Não classificados',None,False),
}
CATEGORY_ICONS = {
 'sword':'T4_MAIN_SWORD','axe':'T4_MAIN_AXE','mace':'T4_MAIN_MACE','hammer':'T4_MAIN_HAMMER','crossbow':'T4_2H_CROSSBOW','knuckles':'T4_2H_KNUCKLES_SET1',
 'bow':'T4_2H_BOW','spear':'T4_MAIN_SPEAR','dagger':'T4_MAIN_DAGGER','quarterstaff':'T4_2H_QUARTERSTAFF','naturestaff':'T4_MAIN_NATURESTAFF','shapeshifterstaff':'T4_2H_SHAPESHIFTER_SET1',
 'firestaff':'T4_MAIN_FIRESTAFF','holystaff':'T4_MAIN_HOLYSTAFF','arcanestaff':'T4_MAIN_ARCANESTAFF','froststaff':'T4_MAIN_FROSTSTAFF','cursestaff':'T4_MAIN_CURSEDSTAFF',
 'plate_helmet':'T4_HEAD_PLATE_SET1','plate_armor':'T4_ARMOR_PLATE_SET1','plate_shoes':'T4_SHOES_PLATE_SET1',
 'leather_helmet':'T4_HEAD_LEATHER_SET1','leather_armor':'T4_ARMOR_LEATHER_SET1','leather_shoes':'T4_SHOES_LEATHER_SET1',
 'cloth_helmet':'T4_HEAD_CLOTH_SET1','cloth_armor':'T4_ARMOR_CLOTH_SET1','cloth_shoes':'T4_SHOES_CLOTH_SET1','offhands':'T4_OFF_SHIELD',
 'CLOTH':'T4_CLOTH','LEATHER':'T4_LEATHER','METALBAR':'T4_METALBAR','PLANKS':'T4_PLANKS','STONEBLOCK':'T4_STONEBLOCK',
 'bags':'T4_BAG','capes':'T4_CAPE','tools':'T4_TOOL_AXE','gathering':'T4_ARMOR_GATHERER_FIBER','food':'T4_MEAL_STEW','potions':'T4_POTION_HEAL',
 'mounts':'T4_MOUNT_HORSE','faction_capes':'T4_CAPEITEM_FW_LYMHURST','royal_armor':'T4_ARMOR_PLATE_ROYAL','furniture':'T4_FURNITURE_BED','journals':'T4_JOURNAL_WARRIOR','artifacts':'T4_ARTEFACT_MAIN_SWORD_MORGANA',
 'raw_FIBER':'T4_FIBER','raw_HIDE':'T4_HIDE','raw_ORE':'T4_ORE','raw_WOOD':'T4_WOOD','raw_ROCK':'T4_ROCK','other':'T4_BAG'}
# Subcategorias de navegação; bônus continuam vinculados à família do jogo.
SUBCATEGORIES = {
 'off_shield':('offhands','Escudos','T4_OFF_SHIELD'),
 'off_torch':('offhands','Tochas','T4_OFF_TORCH'),
 'off_book':('offhands','Tomos','T4_OFF_BOOK'),
 'off_other':('offhands','Outras mãos secundárias','T4_OFF_SHIELD'),
 'tool_axe':('tools','Machados de lenhador','T4_2H_TOOL_AXE'),
 'tool_pick':('tools','Picaretas','T4_2H_TOOL_PICK'),
 'tool_sickle':('tools','Foices','T4_2H_TOOL_SICKLE'),
 'tool_knife':('tools','Facas de esfolar','T4_2H_TOOL_KNIFE'),
 'tool_hammer':('tools','Martelos de pedra','T4_2H_TOOL_HAMMER'),
 'tool_fishing':('tools','Varas de pesca','T4_2H_TOOL_FISHINGROD'),
 'tool_tracking':('tools','Kits de rastreamento','T4_2H_TOOL_TRACKING'),
 'tool_siege':('tools','Martelos de demolição','T4_2H_TOOL_SIEGEHAMMER'),
 'tool_other':('tools','Outras ferramentas','T4_2H_TOOL_AXE'),
}
for resource,label in [('FIBER','Fibra'),('HIDE','Pele'),('ORE','Minério'),('WOOD','Madeira'),('ROCK','Pedra'),('FISH','Pesca')]:
    for slot,part in [('HEAD','Cabeça'),('ARMOR','Peitoral'),('SHOES','Calçados'),('BACKPACK','Mochilas')]:
        key=f'gear_{resource.lower()}_{slot.lower()}'
        icon=f'T4_{slot}_GATHERER_{resource}' if slot!='BACKPACK' else f'T4_BACKPACK_GATHERER_{resource}'
        SUBCATEGORIES[key]=('gathering',f'{label} — {part}',icon)
SUBCATEGORIES['gear_other']=('gathering','Outras vestimentas de coleta','T4_ARMOR_GATHERER_FIBER')
FAMILIES['offhands']=('Mão secundária','Mãos secundárias','Martlock',True)
CATEGORY_ICONS['tools']='T4_2H_TOOL_AXE'
for key,(parent,label,icon) in SUBCATEGORIES.items():
    group,_,city,_=FAMILIES[parent]
    FAMILIES[key]=(group,label,city,False)
    CATEGORY_ICONS[key]=icon

def production_family(key):
    return SUBCATEGORIES.get(key,(key,))[0]

GROUP_ICONS = {g:CATEGORY_ICONS[k] for k,(g,_,_,_) in reversed(list(FAMILIES.items()))}
DAILY_FAMILIES = tuple(k for k,v in FAMILIES.items() if v[3])
NONE_LABEL = 'Nenhum bônus'
def family_label(k): return FAMILIES.get(k, FAMILIES['other'])[1]
def family_group(k): return FAMILIES.get(k, FAMILIES['other'])[0]
def bonus_label(k): return f'{family_group(k)} / {family_label(k)}'
DAILY_LABELS = {bonus_label(k): k for k in DAILY_FAMILIES}
ALIASES = {'bag':'bags','bolsa':'bags','bolsas':'bags','cape':'capes','capa':'capes','capas':'capes',
           'offhand':'offhands','off_hand':'offhands','potion':'potions','tool':'tools',
           'gatheringgear':'gathering','war_gloves':'knuckles','wargloves':'knuckles',
           'shapeshifter_staff':'shapeshifterstaff','cursedstaff':'cursestaff',
           'plate_boots':'plate_shoes','leather_hood':'leather_helmet','leather_jacket':'leather_armor',
           'cloth_cowl':'cloth_helmet','cloth_robe':'cloth_armor','cloth_sandals':'cloth_shoes',
           'cloth':'CLOTH','leather':'LEATHER','metalbar':'METALBAR','planks':'PLANKS','stoneblock':'STONEBLOCK'}
def normalize_family(key):
    if key in FAMILIES:return key
    k=str(key).strip().lower().replace(' ','_').replace('-','_')
    return ALIASES.get(k,k if k in FAMILIES else 'other')
def classify_gathering_offhand(base,e):
    # IDs têm precedência sobre shopcategory, que agrupa ferramentas e roupas.
    if 'GATHERER' in base or 'GATHERING' in base:
        slot=next((x for x in ('HEAD','ARMOR','SHOES','BACKPACK') if base.startswith(x+'_')),None)
        if base.startswith(('CAPEITEM_','BAG_','BACKPACK_')):slot='BACKPACK'
        if slot:
            for res in ('FIBER','HIDE','ORE','WOOD','ROCK','FISH'):
                if res in base:return f'gear_{res.lower()}_{slot.lower()}'
            return 'gear_other'
    if base.startswith('OFF_'):
        # Artefatos mantêm a família indicada no nome/identificador; fallback explícito.
        text=base+' '+str(e.get('@shopsubcategory2','')).upper()
        if any(x in text for x in ('SHIELD','AEGIS','BUCKLER')):return 'off_shield'
        if any(x in text for x in ('TORCH','HORN','LAMP','TALISMAN','JESTERCANE')):return 'off_torch'
        if any(x in text for x in ('BOOK','TOME','SKULL','ORB','CENSER','TOTEM')):return 'off_book'
        return 'off_other'
    if base.startswith(('TOOL_','2H_TOOL_','2H_TRACKING','TRACKING_','FISHINGROD','2H_FISHINGROD','2H_SIEGEHAMMER','2H_TOOLKIT')):
        for token,key in [('TRACK','tracking'),('SIEGE','siege'),('DEMOL','siege'),('FISH','fishing'),('SICKLE','sickle'),('KNIFE','knife'),('SKIN','knife'),('PICK','pick'),('AXE','axe'),('HAMMER','hammer')]:
            if token in base:return 'tool_'+key
        return 'tool_other'
    return None

def item_family(e, uid):
    raw=raw_resource_type(uid)
    if raw:return 'raw_'+raw
    ref=refine_type(uid)
    if ref:return ref
    base=re.sub(r'^T[0-9]+_','',uid.upper()).split('@')[0]
    base=re.sub(r'_LEVEL[1-4]$','',base)
    cat=str(e.get('@shopcategory','')).lower(); sub=str(e.get('@shopsubcategory1','')).lower()
    specific=classify_gathering_offhand(base,e)
    if specific:return specific
    # Exclusões antes de usar as categorias comerciais, pois não recebem bônus diário.
    if base.startswith('CAPE'):
        return 'capes' if base=='CAPE' else 'faction_capes'
    if 'ROYAL' in base and base.startswith(('HEAD_','ARMOR_','SHOES_')):return 'royal_armor'
    if base.startswith('BAG'):return 'bags'
    if cat in ('mount','mounts') or base.startswith('MOUNT_'):return 'mounts'
    if cat in ('furniture','journals','artifacts'):return cat
    if 'JOURNAL' in base:return 'journals'
    if base.startswith(('ARTEFACT_','ARTIFACT_')):return 'artifacts'
    for raw in (cat,sub):
        k=normalize_family(raw)
        if k in ('offhands','gathering','tools'):return {'offhands':'off_other','gathering':'gear_other','tools':'tool_other'}[k]
        if k in ('food','potions','bags','capes'):return k
    if base.startswith('OFF_'):return 'offhands'
    if base.startswith(('TOOL_','2H_TOOL_','2H_TRACKING','TRACKING_','FISHINGROD','2H_FISHINGROD','2H_SIEGEHAMMER')):return 'tools'
    if base.startswith(('MEAL_','FOOD_')) or base in ('FLOUR','BREAD','BUTTER','SCHNAPPS'):return 'food'
    if base.startswith('POTION_'):return 'potions'
    k=normalize_family(sub)
    if k in DAILY_FAMILIES and k not in REF:return k
    # Identificadores de equipamento: família de arma ou material/slot da armadura.
    armor=re.match(r'^(HEAD|ARMOR|SHOES)_(PLATE|LEATHER|CLOTH)(?:_|$)',base)
    if armor:
        return armor[2].lower()+'_'+{'HEAD':'helmet','ARMOR':'armor','SHOES':'shoes'}[armor[1]]
    if base.startswith(('MAIN_','2H_')):
        w=base.split('_',1)[1]
        for pattern,key in [('SHAPESHIFTER','shapeshifterstaff'),('NATURESTAFF','naturestaff'),('CURSEDSTAFF','cursestaff'),('CURSESTAFF','cursestaff'),('ARCANESTAFF','arcanestaff'),('HOLYSTAFF','holystaff'),('FROSTSTAFF','froststaff'),('FIRESTAFF','firestaff'),('CROSSBOW','crossbow'),('QUARTERSTAFF','quarterstaff'),('KNUCKLES','knuckles'),('WAR_GLOVES','knuckles'),('SWORD','sword'),('AXE','axe'),('MACE','mace'),('HAMMER','hammer'),('BOW','bow'),('SPEAR','spear'),('DAGGER','dagger')]:
            if w.startswith(pattern):return key
    return 'other'

def normalize_bonus_map(old):
    # Chaves antigas reconhecidas são migradas. As não reconhecidas são sinalizadas.
    new={}; unknown=[]
    for k,v in old.items():
        f=normalize_family(k)
        if f not in DAILY_FAMILIES or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<v<=100:unknown.append(str(k));continue
        new[f]=v
    return new,unknown

@lru_cache(maxsize=20000)
def enchant_level(uid):
    m=re.search(r'@([1-4])$|_LEVEL([1-4])(?:@|$)',uid)
    return int(next(x for x in m.groups() if x)) if m else 0

def market_id(uid,level=None):
    # O AODP utiliza @n; recursos encantados também possuem _LEVELn.
    if '@' in uid:return uid
    n=int(level or enchant_level(uid) or 0)
    if not 0<=n<=4:raise ValueError('Encantamento inválido')
    if n:
        if (raw_resource_type(uid) or refine_type(uid)) and not re.search(r'_LEVEL[1-4]$',uid):uid+=f'_LEVEL{n}'
        return f'{uid}@{n}'
    return uid

def render_ids(uid):
    # Primeiro tenta o identificador de mercado exato; depois as formas alternativas.
    n=enchant_level(uid); base=uid.split('@')[0]; plain=re.sub(r'_LEVEL[1-4]$','',base)
    candidates=[uid]
    if n:candidates += [f'{plain}@{n}',f'{base}@{n}']
    return list(dict.fromkeys(candidates))

def _catalog():
    if not CATALOG.exists(): download_json(CATALOG,RECIPES_URL)
    data=load(CATALOG,{})
    root=data.get('items',data) if isinstance(data,dict) else data
    entries=[]
    if isinstance(root,list): entries=root
    elif isinstance(root,dict):
        for key, val in root.items():
            entries.extend(aslist(val))
    recipes={}; skipped=0; known={};weights={};values={}
    # Valores de nutrição são derivados dos materiais quando não existem no produto.
    for entry in entries:
        if not isinstance(entry,dict) or not entry.get('@uniquename'):continue
        try:
            code=market_id(entry['@uniquename'],entry.get('@enchantmentlevel'))
            v=positive_number(entry.get('@itemvalue'))
            if v:values[code]=v
        except (ValueError,TypeError):continue
    for e in entries:
        if not isinstance(e,dict):continue
        base=e.get('@uniquename','')
        if not base or str(e.get('@showinmarketplace','true')).lower()=='false':continue
        base=market_id(base,e.get('@enchantmentlevel'))
        variants=[(base,e)]
        enc=e.get('enchantments') or {}
        for lv in aslist(enc.get('enchantment') if isinstance(enc,dict) else enc):
            try:
                level=int(lv.get('@enchantmentlevel',0))
                if 1<=level<=4:variants.append((market_id(base.split('@')[0],level),lv))
            except (ValueError,TypeError):skipped+=1
        for uid,node in variants:
            weight=hist.read_weight(node,e)
            if weight:weights[uid]=weight
            cat=item_family(e,uid)
            # Mantém recursos e variantes declaradas mesmo quando não há receita calculável.
            if str(e.get('@showinmarketplace','')).lower()=='true' or raw_resource_type(uid) or refine_type(uid) or cat in SUBCATEGORIES or node is not e or node.get('craftingrequirements'):
                known[uid]=cat
            if raw_resource_type(uid):continue
            for r in aslist(node.get('craftingrequirements')):
                try:
                    mats={};fixed={}
                    for m in aslist(r.get('craftresource')):
                        k=market_id(m['@uniquename'],m.get('@enchantmentlevel'));n=float(m['@count'])
                        if n<=0 or not math.isfinite(n):raise ValueError('quantidade inválida')
                        nonreturn=any(x in k for x in ('_ARTEFACT','_ARTIFACT','_RUNE','_SOUL','_RELIC','_HEART','_TOKEN')) or str(m.get('@returnable','true')).lower()=='false' or str(m.get('@maxreturnamount',''))=='0'
                        cap=0 if nonreturn else float(m.get('@maxreturnamount',n))
                        if not math.isfinite(cap) or cap<0:raise ValueError('Retorno inválido')
                        if cap>0:mats[k]=mats.get(k,0)+min(n,cap)
                        if cap<n:fixed[k]=fixed.get(k,0)+n-cap
                    if not mats and not fixed:continue
                    # Resolva valores ausentes só depois de ler todos os materiais.
                    out=float(r.get('@amountcrafted',r.get('@amount',1)))
                    value=positive_number(node.get('@itemvalue'))
                    focus=float(r['@craftingfocus'])
                    silver=float(r.get('@silver',0))
                    if out<=0 or not out.is_integer() or focus<0 or silver<0 or not all(map(math.isfinite,(out,value,focus,silver))):raise ValueError('metadados inválidos')
                    if r.get('currency') or r.get('playerfactionstanding'):raise ValueError('receita especial não modelada')
                    rs=recipes.setdefault(uid,[])
                    recipe=dict(id=uid,recipe=len(rs)+1,cat=cat,ref=bool(refine_type(uid)),mats=mats,fixed=fixed,out=out,value=value,focus=focus,silver=silver,estimated_value=not value)
                    if not any(all(old.get(k)==recipe[k] for k in ('mats','fixed','out','value','focus','silver')) for old in rs):rs.append(recipe)
                except (ValueError,TypeError,KeyError,AttributeError):skipped+=1
    pending=[r for variants in recipes.values() for r in variants if not r['value']]
    for _ in range(10):
        unresolved=[]
        for r in pending:
            parts=[*r['mats'].items(),*r['fixed'].items()]
            if not all(u in values for u,n in parts):
                unresolved.append(r)
                continue
            r['value']=sum(values[u]*n for u,n in parts)/r['out']
            values.setdefault(r['id'],r['value'])
        if len(unresolved)==len(pending):break
        pending=unresolved
    for uid in list(recipes):
        skipped+=sum(not r['value'] for r in recipes[uid])
        recipes[uid]=[r for r in recipes[uid] if r['value']]
        if not recipes[uid]:del recipes[uid]
    if NAMES.exists():
        try:
            names_data=load(NAMES,[])
            if isinstance(names_data,dict):names_data=names_data.get('items',[])
            bases={re.sub(r'_LEVEL[1-4]$','',u.split('@')[0]):cat for u,cat in known.items()}
            for item in names_data:
                if not isinstance(item,dict):continue
                uid=item.get('UniqueName') or item.get('uniqueName') or item.get('@uniquename') or ''
                if not isinstance(uid,str) or not re.fullmatch(r'[A-Z0-9_]+(?:@[1-4])?',uid) or not enchant_level(uid):continue
                uid=market_id(uid);base=re.sub(r'_LEVEL[1-4]$','',uid.split('@')[0])
                if base in bases:known.setdefault(uid,bases[base])
                if base in weights:weights.setdefault(uid,weights[base])
        except (OSError,ValueError,TypeError):pass
    for uid,cat in known.items():
        if not recipes.get(uid):recipes[uid]=[dict(id=uid,cat=cat,ref=False,mats={},fixed={},market_only=True)]
    if not recipes:raise ValueError('Nenhuma receita ou item válido encontrado. Verifique o items.json.')
    hist.WEIGHTS=weights
    return recipes,skipped

@lru_cache(maxsize=8192)
def _recent_date(s):
    try:
        d=datetime.fromisoformat(s.replace('Z','+00:00'))
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
    except (ValueError,TypeError,AttributeError):return None

def recent(s,hours):
    try:
        d=_recent_date(s) if isinstance(s,str) else None
        return d is not None and -0.1 <= (datetime.now(timezone.utc)-d).total_seconds()/3600 <= hours
    except (ValueError,TypeError,AttributeError):return False

PRICE_FACTOR=3.0  # triagem conservadora: fora de 1/3–3x a referência observada

def positive_number(v):
    if isinstance(v,bool):return 0
    try:
        n=float(v)
        return n if math.isfinite(n) and n>0 else 0
    except (ValueError,TypeError,OverflowError):return 0

def validate_prices(prices,history):
    # Histórico do MESMO ID e qualidade. Prioridade ao mercado de destino;
    # sem histórico local, usa mediana de pelo menos dois outros mercados regulares.
    peers={}
    for (uid,city),ref in history.items():
        if city!='Black Market' and ref>0:peers.setdefault(uid,[]).append((city,ref))
    for (uid,city),p in prices.items():
        local=history.get((uid,city),0); others=[v for c,v in peers.get(uid,[]) if c!=city]
        ref=local or (median(others) if len(others)>=2 and city!='Black Market' else 0)
        p['reference']=ref or None
        p['reference_source']='Histórico local (7 dias)' if local else 'Histórico de outros mercados (7 dias)' if ref else 'Sem referência de vendas'
        for field in ('sell_price_min','buy_price_max'):
            price=positive_number(p.get(field));p[field]=price
            if not price: state='Sem dados'
            elif not ref:state='Sem referência'
            elif price>ref*PRICE_FACTOR or price<ref/PRICE_FACTOR:state='Preço suspeito'
            else:state='Compatível'
            p[field+'_state']=state
    return prices

# Cache local por ID, servidor, conjunto de mercados e endpoint. A idade das
# cotações continua sendo calculada a partir da data original da API.
CACHE_DB=ROOT/'mercado_v47.sqlite3'
CACHE_TTL={'prices':5*3600,'history':6*3600,'orderbook':5*3600}
EMPTY_CACHE_TTL=300
_CACHE_LOCK=threading.Lock()
_SCHEMA_LOCK=threading.Lock()
_SCHEMA_READY={}
_RATE_LOCK=threading.Lock()
_REQUESTS=deque()
_BLOCK_UNTIL=0.0
_HTTP_LOCAL=threading.local()
_CANCEL=threading.Event()

class UpdateCancelled(Exception): pass

def check_cancel():
    if _CANCEL.is_set():raise UpdateCancelled('Atualização cancelada.')

def wait_cancel(seconds):
    if _CANCEL.wait(max(0,seconds)):check_cancel()

def db_connect():
    conn=sqlite3.connect(CACHE_DB,timeout=15)
    try:
        path=Path(CACHE_DB).resolve()
        st=path.stat();identity=(st.st_dev,st.st_ino,st.st_ctime_ns if not st.st_ino else 0)
        with _SCHEMA_LOCK:
            if _SCHEMA_READY.get(path)!=identity:
                conn.execute('PRAGMA journal_mode=WAL')
                conn.execute('CREATE TABLE IF NOT EXISTS responses (scope TEXT, uid TEXT, fetched REAL, data BLOB, PRIMARY KEY(scope,uid))')
                conn.execute('CREATE TABLE IF NOT EXISTS snapshots (name TEXT PRIMARY KEY, data BLOB)')
                conn.execute('CREATE TABLE IF NOT EXISTS last_quotes (server TEXT, uid TEXT, city TEXT, field TEXT, stamp TEXT, ts REAL, price REAL, PRIMARY KEY(server,uid,city,field))')
                conn.execute('CREATE TABLE IF NOT EXISTS quote_origins (server TEXT, uid TEXT, city TEXT, field TEXT, stamp TEXT, price REAL, source TEXT, PRIMARY KEY(server,uid,city,field))')
                conn.execute('CREATE TABLE IF NOT EXISTS undated_quotes (server TEXT, uid TEXT, city TEXT, field TEXT, price REAL, source TEXT, PRIMARY KEY(server,uid,city,field))')
                conn.execute('CREATE TABLE IF NOT EXISTS ama_capture_orders (server TEXT,oid TEXT,uid TEXT,city TEXT,quality INTEGER,side TEXT,price REAL,amount INTEGER,expiry REAL,seen REAL,city_source TEXT,PRIMARY KEY(server,oid))')
                conn.execute('CREATE INDEX IF NOT EXISTS ama_capture_uid ON ama_capture_orders(server,uid)')
                conn.execute('CREATE TABLE IF NOT EXISTS ama_capture_history (server TEXT,oid TEXT,uid TEXT,city TEXT,quality INTEGER,side TEXT,price REAL,amount INTEGER,expiry REAL,seen REAL,city_source TEXT,PRIMARY KEY(server,oid,seen))')
                conn.execute('CREATE INDEX IF NOT EXISTS ama_capture_history_seen ON ama_capture_history(server,seen DESC)')
                conn.execute('CREATE TABLE IF NOT EXISTS ama_quality_quotes (server TEXT,uid TEXT,city TEXT,quality INTEGER,field TEXT,price REAL,stamp TEXT,ts REAL,source TEXT,PRIMARY KEY(server,uid,city,quality,field))')
                conn.execute('CREATE TABLE IF NOT EXISTS ama_auto_purchases (session TEXT,token TEXT,server TEXT,city TEXT,uid TEXT,quality INTEGER,qty INTEGER,raw INTEGER,oid TEXT,seen REAL,source TEXT,PRIMARY KEY(session,token))')
                conn.execute('CREATE TABLE IF NOT EXISTS ama_auto_chests (server TEXT,city TEXT,guid TEXT,seen REAL,slots TEXT,PRIMARY KEY(server,city,guid))')
                conn.execute('CREATE INDEX IF NOT EXISTS ama_auto_chests_latest ON ama_auto_chests(server,seen DESC)')
                conn.execute('CREATE TABLE IF NOT EXISTS ama_auto_sessions (session TEXT PRIMARY KEY,server TEXT,started REAL,operation TEXT)')
                hist.setup(conn)
                conn.commit()
                _SCHEMA_READY[path]=identity
        return conn
    except BaseException:
        conn.close();raise

@contextmanager
def db_session():
    db=db_connect()
    try:
        with db:yield db
    finally:db.close()

def packed(data):return zlib.compress(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf-8'),3)
def unpacked(data):return json.loads(zlib.decompress(data))

def cache_usable(rows,endpoint,fetched,cfg,now):
    # Consultas vazias ou sem cotações válidas têm cache curto, para tentar de novo.
    if endpoint=='supplement':return not rows or now-fetched<=5*3600
    if endpoint=='history_extended':return True
    if now-fetched<=EMPTY_CACHE_TTL:return True
    if not rows:return False
    if endpoint=='history':return True
    hours=float(cfg.get('idade_max_ofertas_horas',6) if endpoint=='orderbook' else cfg.get('idade_max_horas',6))
    stamps=[]
    for row in rows:
        if endpoint=='prices':
            stamps.extend(row.get(field+'_date') for field in ('sell_price_min','buy_price_max') if positive_number(row.get(field)))
        elif endpoint=='orderbook':
            for side in ('sell','buy'):
                stamps.extend(level.get('updated_at') for level in row.get(side,[]) if positive_number(level.get('price')) and positive_number(level.get('amount')))
    # Se uma cotação válida quando consultada expirou, tente renovar o ID.
    valid_now=False
    for stamp in stamps:
        try:
            dt=datetime.fromisoformat(stamp.replace('Z','+00:00'))
            if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
            ts=dt.timestamp()
            current=-360<=now-ts<=hours*3600
            if -360<=fetched-ts<=hours*3600 and not current:return False
            valid_now|=current
        except (ValueError,TypeError,AttributeError,OverflowError):continue
    return valid_now

def cache_read(scope,ids,ttl,endpoint='history',cfg=None):
    found={}; now=time.time(); records=[]
    with db_session() as db:
        for i in range(0,len(ids),500):
            chunk=ids[i:i+500]
            if not chunk:continue
            sql='SELECT uid,data,fetched FROM responses WHERE scope=? AND fetched>=? AND uid IN ('+','.join('?' for _ in chunk)+')'
            records.extend(db.execute(sql,[scope,now-ttl,*chunk]).fetchall())
    for uid,blob,fetched in records:
        try:
            rows=unpacked(blob)
            if cache_usable(rows,endpoint,fetched,cfg or {},now):found[uid]=rows
        except (ValueError,zlib.error,TypeError):pass
    return found

def cache_write(scope,ids,payload):
    grouped={uid:[] for uid in ids}
    for e in payload:
        if isinstance(e,dict) and e.get('item_id') in grouped:grouped[e['item_id']].append(e)
    now=time.time();records=[(scope,uid,now,packed(rows)) for uid,rows in grouped.items()]
    with _CACHE_LOCK,db_session() as db:
        db.executemany('INSERT OR REPLACE INTO responses VALUES (?,?,?,?)',records)
    return grouped

def clean_cache():
    with _CACHE_LOCK,db_session() as db:db.execute('DELETE FROM responses WHERE fetched<?',(time.time()-7*86400,))

def acquire_request():
    # Limites publicados: 100/min e 300/5 min. Margem para outros clientes.
    while True:
        check_cancel()
        with _RATE_LOCK:
            now=time.monotonic()
            while _REQUESTS and now-_REQUESTS[0]>=300:_REQUESTS.popleft()
            minute=[t for t in _REQUESTS if now-t<60]
            delay=max(0,_BLOCK_UNTIL-now)
            if len(minute)>=80:delay=max(delay,60-(now-minute[0])+0.05)
            if len(_REQUESTS)>=240:delay=max(delay,300-(now-_REQUESTS[0])+0.05)
            if not delay:_REQUESTS.append(now);return
        wait_cancel(min(delay,1))

def http_json(url,params):
    global _BLOCK_UNTIL
    if not hasattr(_HTTP_LOCAL,'session'):
        _HTTP_LOCAL.session=requests.Session()
        _HTTP_LOCAL.session.headers['Accept-Encoding']='gzip, deflate'
    for attempt in range(3):
        acquire_request()
        try:
            r=_HTTP_LOCAL.session.get(url,params=params,timeout=(8,35))
            if r.status_code==429:
                try:delay=max(5,float(r.headers.get('Retry-After','30')))
                except ValueError:delay=30
                with _RATE_LOCK:_BLOCK_UNTIL=max(_BLOCK_UNTIL,time.monotonic()+delay)
                if attempt==2:raise RuntimeError('Limite de requisições da API (429).')
                continue
            r.raise_for_status();data=r.json()
            if not isinstance(data,list) or any(not isinstance(e,dict) or 'item_id' not in e for e in data):raise ValueError('Resposta da API inesperada.')
            return data
        except (requests.RequestException,ValueError):
            if attempt==2:raise
            wait_cancel(2**attempt)
    raise RuntimeError('API indisponível.')

def batches_for(ids,limit):
    batch=[];size=0
    for uid in ids:
        length=len(quote(uid,safe='@_'))+1
        if batch and (len(batch)>=limit or size+length>2600):yield batch;batch=[];size=0
        batch.append(uid);size+=length
    if batch:yield batch

def update_request_config(cfg,mode):
    # Every explicit refresh requests current quotes. Quick mode only reuses history.
    return {**cfg,'_force_refresh':mode=='Completo','_fresh_prices':True,
            '_fresh_books':True,'_fresh_supplement':mode in ('Completo','Categoria atual'),
            '_multi_api':cfg.get('multi_api',True)}

def cached_payloads(cfg,requests_by_endpoint,progress):
    cities=','.join(sorted(set(cfg['cidades_compra']+cfg['cidades_venda'])))
    base=f"https://{cfg['servidor']}.albion-online-data.com/api/v2/stats"
    force=cfg.get('_force_refresh',False);output={};jobs=[];warnings=[];hits=0
    for endpoint,ids in requests_by_endpoint.items():
        check_cancel();ids=sorted(set(ids));output[endpoint]=[]
        # History window changes at midnight UTC; always filter dates again when using.
        extra={'time-scale':24,'date':(datetime.now(timezone.utc)-timedelta(days=int(cfg.get('_history_days',7)))).strftime('%Y-%m-%d')} if endpoint=='history' else {}
        quality_arg='1,2,3,4,5' if (endpoint in ('prices','history') and cfg.get('_all_qualities')) or (endpoint=='orderbook' and cfg.get('_book_qualities')) else 1
        scope=json.dumps([base,endpoint,cities,quality_arg,extra],sort_keys=True)
        fresh=force or (endpoint=='prices' and cfg.get('_fresh_prices',False)) or (endpoint=='orderbook' and cfg.get('_fresh_books',False))
        cached={} if fresh else cache_read(scope,ids,CACHE_TTL[endpoint],endpoint,cfg);hits+=len(cached)
        for rows in cached.values():output[endpoint].extend(rows)
        for b in batches_for([uid for uid in ids if uid not in cached],20 if endpoint=='orderbook' else 90):jobs.append((endpoint,scope,b,extra))
    progress(f'Cache: {hits:,} consultas por item reaproveitadas | {len(jobs)} requisições à API')
    failure_lock=threading.Lock();consecutive_failures=[0];stop_fetch=threading.Event()
    def fetch(job):
        if stop_fetch.is_set():return None,[]
        endpoint,scope,b,extra=job
        path=','.join(quote(uid,safe='@_') for uid in b)
        try:
            payload=http_json(f'{base}/{endpoint}/{path}.json',{'locations':cities,'qualities':json.loads(scope)[3],**extra})
            with failure_lock:consecutive_failures[0]=0
        except UpdateCancelled:raise
        except Exception:
            with failure_lock:
                consecutive_failures[0]+=1
                if consecutive_failures[0]>=3:stop_fetch.set()
            raise
        check_cancel();cache_write(scope,b,payload)
        return endpoint,payload
    if jobs:
        with ThreadPoolExecutor(max_workers=4) as pool:
            # Batches are bounded, and cancellation stops pending jobs before HTTP.
            futures={pool.submit(fetch,j):j for j in jobs}
            for i,fut in enumerate(as_completed(futures),1):
                check_cancel();endpoint,scope,b,_=futures[fut]
                try:
                    ep,data=fut.result()
                    if ep is not None:output[ep].extend(data)
                except UpdateCancelled:raise
                except Exception as ex:
                    warnings.append(f'{endpoint}: {b[0]} ({len(b)} IDs): {ex}')
                progress(f'API: {i}/{len(jobs)} requisições | {hits:,} IDs do cache')
    if stop_fetch.is_set():warnings.append('AODP: consultas pendentes interrompidas após falhas consecutivas; tente novamente. Dados salvos preservados.')
    return output,warnings

@lru_cache(maxsize=65536)
def _parse_quote_timestamp(stamp):
    try:
        d=datetime.fromisoformat(stamp.replace('Z','+00:00'))
        if d.tzinfo is None:d=d.replace(tzinfo=timezone.utc)
        ts=d.timestamp()
        return ts if d.year>1 else None
    except (ValueError,TypeError,AttributeError,OverflowError,OSError):return None

def quote_timestamp(stamp):
    if not isinstance(stamp,str):return None
    ts=_parse_quote_timestamp(stamp)
    return ts if ts is not None and ts<=time.time()+360 else None

def quote_age(stamp):
    ts=quote_timestamp(stamp)
    if ts is None:return 'Sem data'
    h=max(0,(time.time()-ts)/3600)
    return f'{h*60:.0f} min' if h<1 else f'{h:.1f} h' if h<48 else f'{h/24:.1f} dias'

def archive_quotes(cfg,ids,quotes,sources=None,found_sources=None):
    server=cfg['servidor']; cities=set(cfg['cidades_compra']+cfg['cidades_venda']);sources=sources or {}
    saved=[];undated=[]
    for (uid,city,field),(value,stamp) in quotes.items():
        if uid not in ids or city not in cities or not positive_number(value):continue
        ts=quote_timestamp(stamp);source=sources.get((uid,city,field),'AODP')
        if ts is not None:saved.append((server,uid,city,field,stamp,ts,value,source))
        elif stamp is None and field!='history':undated.append((server,uid,city,field,value,source))
    found={}
    if saved or undated:
        with db_session() as db:
            for offset in range(0,len(saved),3000):
                chunk=saved[offset:offset+3000]
                with _CACHE_LOCK,db:
                    hist.prices(db,((a,b,c,1,d,g,f,h) for a,b,c,d,e,f,g,h in chunk))
                    db.executemany("INSERT INTO last_quotes(server,uid,city,field,stamp,ts,price) VALUES (?,?,?,?,?,?,?) ON CONFLICT(server,uid,city,field) DO UPDATE SET stamp=excluded.stamp,ts=excluded.ts,price=excluded.price WHERE excluded.ts>last_quotes.ts OR (excluded.ts=last_quotes.ts AND ((excluded.field='sell_price_min' AND excluded.price>last_quotes.price) OR (excluded.field<>'sell_price_min' AND excluded.price<last_quotes.price)))",[r[:7] for r in chunk])
                    # Source is tied to the exact selected observation, not the last HTTP request.
                    db.executemany("INSERT INTO quote_origins SELECT ?,?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM last_quotes WHERE server=? AND uid=? AND city=? AND field=? AND stamp=? AND price=?) ON CONFLICT(server,uid,city,field) DO UPDATE SET stamp=excluded.stamp,price=excluded.price,source=excluded.source WHERE quote_origins.stamp<>excluded.stamp OR quote_origins.price<>excluded.price",[(a,b,c,d,e,g,h,a,b,c,d,e,g) for a,b,c,d,e,f,g,h in chunk])
            for offset in range(0,len(undated),3000):
                with _CACHE_LOCK,db:
                    db.executemany('INSERT OR IGNORE INTO undated_quotes VALUES (?,?,?,?,?,?)',undated[offset:offset+3000])
    with db_session() as db:
        ids=list(ids)
        for i in range(0,len(ids),500):
            chunk=ids[i:i+500];ph=','.join('?' for _ in chunk)
            sql='SELECT q.uid,q.city,q.field,q.stamp,q.price,o.source FROM last_quotes q LEFT JOIN quote_origins o ON q.server=o.server AND q.uid=o.uid AND q.city=o.city AND q.field=o.field AND q.stamp=o.stamp AND q.price=o.price WHERE q.server=? AND q.uid IN ('+ph+')'
            for uid,city,field,stamp,price,source in db.execute(sql,[server,*chunk]):
                if city in cities:
                    k=(uid,city,field);found[k]=(price,stamp)
                    if found_sources is not None:found_sources[k]=source or 'Arquivo local (origem anterior não registrada)'
            for uid,city,field,price,source in db.execute('SELECT uid,city,field,price,source FROM undated_quotes WHERE server=? AND uid IN ('+ph+')',[server,*chunk]):
                k=(uid,city,field)
                if city in cities and k not in found:
                    found[k]=(price,None)
                    if found_sources is not None:found_sources[k]=source+' (sem data)'
    return found

# Adaptadores de APIs públicas. Os três serviços usam dados comunitários AODP;
# nunca contam como confirmações independentes. Sem autenticação ou scraping.
# Documentação: albionintel.com/developers, albionkit.com/api,
# openalbion.com/docs/versions. Cada resposta passa por validação estrita.
PROVIDERS=('AlbionKit','Albion Intel','OpenAlbion')
MARKET_CITY_IDS={'3003':'Black Market','2004':'Bridgewatch','5003':'Brecilien','3005':'Caerleon','4002':'Fort Sterling','1002':'Lymhurst','3008':'Martlock','7':'Thetford'}
PROVIDER_LIMITS={'AlbionKit':30,'Albion Intel':30,'OpenAlbion':40} # requisições/minuto, margem conservadora
_PROVIDER_LOCK=threading.Lock();_PROVIDER_TIMES={n:deque() for n in PROVIDERS};_PROVIDER_BLOCK={}

# Captura experimental passiva. Nenhum upload, injeção, automação ou descriptografia.
LOCAL_SOURCE='Captura AMA (oferta observada; página parcial)'
LOCAL_FIELDS=('sell_price_min','buy_price_max')

class MarketPacketReader:
    """Extrai apenas objetos JSON de respostas Photon claras e recompõe fragmentos.
    Não interpreta outros eventos do jogo. Limites de memória e tempo são deliberados.
    """
    def __init__(self, observer=None):self.fragments={};self.encrypted=0;self.observer=observer;self.message_key=None;self.fragment_cleanup=0.
    def message(self,b):
        if len(b)<3 or b[0]!=0xf3:return []
        if b[1]&0x80:self.encrypted+=1;return []
        if self.observer is not None:self.observer(b)
        if b[1] not in (3,7):return []
        if b'"UnitPriceSilver"' not in b:return []
        # JSON é o formato de cada ordem no parâmetro de resposta do mercado.
        s=b.decode('utf-8','replace');decoder=json.JSONDecoder();out=[];pos=0
        while len(out)<2000:
            pos=s.find('{',pos)
            if pos<0:break
            try:e,end=decoder.raw_decode(s,pos)
            except ValueError:pos+=1;continue
            pos=end
            if isinstance(e,dict) and {'Id','ItemTypeId','UnitPriceSilver','Amount','AuctionType','QualityLevel','EnchantmentLevel'}<=e.keys():out.append(e)
        return out
    def feed(self,b,flow=(),now=None):
        import struct
        now=time.monotonic() if now is None else now
        if len(b)<12 or len(b)>65535:return []
        if self.fragments and now>=self.fragment_cleanup:
            self.fragment_cleanup=now+1
            for k,v in list(self.fragments.items()):
                if now-v[0]>20:self.fragments.pop(k,None)
        flags=b[2];count=b[3];pos=12
        if flags==1:self.encrypted+=1;return []
        if flags==0xcc:
            if len(b)<16:return []
            expected=struct.unpack_from('>I',b,12)[0]
            if ((zlib.crc32(b[:12]+b'\x00'*4+b[16:])^0xffffffff)&0xffffffff)!=expected:return []
            pos+=4
        elif flags!=0:return []
        if not 0<count<=128:return []
        commands=[]
        for _ in range(count):
            if pos+12>len(b):return []
            typ,channel,_,_,length,seq=struct.unpack_from('>BBBBII',b,pos)
            if length<12 or pos+length>len(b):return []
            commands.append((typ,channel,seq,b[pos+12:pos+length]));pos+=length
        if pos!=len(b):return []
        out=[]
        for typ,channel,seq,body in commands:
            self.message_key=(flow,b[:2],b[8:12],channel,seq,typ,body[:4] if typ==7 else b'')
            if typ==6:out.extend(self.message(body))
            elif typ==7:out.extend(self.message(body[4:]))
            elif typ==8 and len(body)>=20:
                start,count,num,total,offset=struct.unpack_from('>IIIII',body);part=body[20:]
                if not 0<count<=2048 or num>=count or not 0<total<=2_000_000 or not part or offset+len(part)>total:continue
                key=(flow,b[:2],b[8:12],channel,start)
                if key in self.fragments and now-self.fragments[key][0]>20:self.fragments.pop(key,None)
                if key not in self.fragments:
                    if len(self.fragments)>=32:self.fragments.pop(next(iter(self.fragments)))
                    self.fragments[key]=(now,total,count,{})
                t,expected,n,parts=self.fragments[key]
                if (expected,n)!=(total,count) or (num in parts and parts[num]!=(offset,part)):
                    self.fragments.pop(key,None);continue
                parts[num]=(offset,part)
                if len(parts)==count:
                    cursor=0;chunks=[]
                    for off,part in sorted(parts.values()):
                        if off!=cursor:break
                        chunks.append(part);cursor+=len(part)
                    self.fragments.pop(key,None)
                    if cursor==total:
                        self.message_key=(flow,b[:2],b[8:12],channel,start,8);out.extend(self.message(b''.join(chunks)))
        return out


def ama_city_id(value):
    if type(value) not in (str,int):return None
    v=str(value).strip()
    if v.isascii() and v.isdigit() and len(v)<=8:return MARKET_CITY_IDS.get(str(int(v)))
    normalized=norm_text(v)
    return next((c for c in CITIES if normalized in (norm_text(c),norm_text(CITY_LABEL.get(c,c)))),None)


# Physical clusters are not the same as market location IDs.
# Source: ao-data/ao-bin-dumps, formatted/world.txt (city, bank, market, portal).
ZONE_CITY_IDS = {
    0:'Thetford', 6:'Thetford', 7:'Thetford', 301:'Thetford',
    1000:'Lymhurst', 1001:'Lymhurst', 1002:'Lymhurst', 1301:'Lymhurst',
    2000:'Bridgewatch', 2003:'Bridgewatch', 2004:'Bridgewatch', 2301:'Bridgewatch',
    3003:'Caerleon', 3005:'Caerleon', 3006:'Caerleon',
    3004:'Martlock', 3007:'Martlock', 3008:'Martlock', 3301:'Martlock',
    4000:'Fort Sterling', 4001:'Fort Sterling', 4002:'Fort Sterling', 4301:'Fort Sterling',
    5000:'Brecilien', 5001:'Brecilien', 5002:'Brecilien', 5003:'Brecilien',
}


def ama_zone_city(value):
    if type(value) not in (str,int):return None
    v=str(value).strip()
    m=re.fullmatch(r'([0-9]{1,8})(?:#[0-9]{1,6})?',v)
    if m:return ZONE_CITY_IDS.get(int(m.group(1)))
    if v.casefold()=='3013-auction2':return 'Caerleon'
    # Exact names only; do not infer a city from a nearby wilderness zone.
    n=norm_text(v)
    for c in CITIES:
        aliases=[c,CITY_LABEL.get(c,c)]
        if c!='Black Market':aliases += [f'{c} Market',f'Bank of {c}',f'{c} Bank',f'{c} Portal'] if c not in ('Caerleon','Brecilien') else [f'{c} Market',f'Bank of {c}',f'{c} Bank']
        if n in {norm_text(a) for a in aliases}:return c
    return None


def ama_market_city(orders):
    # Null identifiers are common on royal markets. An explicit ID may identify
    # a market, but only a unanimous, fully identified batch is evidence.
    if not orders:return None
    cities={ama_city_id(e.get('LocationId')) for e in orders}
    return next(iter(cities)) if len(cities)==1 and None not in cities else None


def local_order(e,city,now):
    # Cidade sem identificador explícito usa apenas o contexto já identificado.
    rawcity=e.get('LocationId');loc=ama_city_id(rawcity)
    if rawcity not in (None,'',0,'0') and loc is None:return None
    if loc is None:loc=city
    if loc not in CITIES or (city in CITIES and loc!=city):return None
    try:
        uid=e['ItemTypeId'];ench=int(e['EnchantmentLevel']);q=int(e['QualityLevel']);oid=int(e['Id']);amount=int(e['Amount']);raw=int(e['UnitPriceSilver']);side=e['AuctionType']
        if not isinstance(uid,str) or not re.fullmatch(r'[A-Z0-9_]+(?:@[1-4])?',uid) or not 0<=ench<=4 or not 1<=q<=5 or not 0<oid<2**63 or not 0<amount<2**31 or not 0<raw<2**63 or side not in ('offer','request'):return None
        if enchant_level(uid)!=ench:
            # Nunca transforma uma variante incompatível em outra. Equipamento base
            # sem @n pode ser acompanhado de nível explícito no protocolo.
            if enchant_level(uid)!=0 or '@' in uid:return None
        uid=market_id(uid,ench)
        expiry=_parse_quote_timestamp(e.get('Expires')) if isinstance(e.get('Expires'),str) else None
        if expiry is None or expiry<=now:return None
    except (KeyError,TypeError,ValueError,OverflowError):return None
    return (str(oid),uid,loc,q,side,raw/10000,amount,expiry,now,'cidade no pacote' if rawcity not in (None,'',0,'0') else 'cidade do contexto de captura')


def store_local_orders(server,orders,city=None,now=None,changed=None):
    if server not in ('west','east','europe'):return 0
    now=time.time() if now is None else now;valid={}
    for e in orders:
        if not isinstance(e,dict):continue
        r=local_order(e,city,now)
        if r:valid[r[0]]=r
    if not valid:return 0
    accepted=[]
    with _CACHE_LOCK,db_session() as db:
        for r in valid.values():
            # Preserve a observação anterior, inclusive quando veio de um banco da V5.1.4.
            db.execute('INSERT OR IGNORE INTO ama_capture_history SELECT * FROM ama_capture_orders WHERE server=? AND oid=?',(server,r[0]))
            cur=db.execute('INSERT INTO ama_capture_orders VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(server,oid) DO UPDATE SET price=excluded.price,amount=excluded.amount,expiry=excluded.expiry,seen=excluded.seen,city_source=excluded.city_source WHERE excluded.seen>=ama_capture_orders.seen AND excluded.uid=ama_capture_orders.uid AND excluded.city=ama_capture_orders.city AND excluded.quality=ama_capture_orders.quality AND excluded.side=ama_capture_orders.side',(server,*r))
            if cur.rowcount:
                accepted.append(r);db.execute('INSERT OR IGNORE INTO ama_capture_history VALUES (?,?,?,?,?,?,?,?,?,?,?)',(server,*r))
    if changed is not None:changed.update((server,r[1],r[3]) for r in accepted)
    return len(accepted)


def local_price_records(cfg,ids=None):
    # Usa a melhor oferta da observação mais recente de cada lado (não uma
    # reconstrução de estoque de todas as páginas). Preserva observações vencidas.
    allowed=set(cfg['cidades_compra']+cfg['cidades_venda']);out={};now=time.time()
    with db_session() as db:
        ordered=None if ids is None else sorted(ids)
        chunks=[None] if ordered is None else [ordered[i:i+400] for i in range(0,len(ordered),400)]
        for chunk in chunks:
            sql='SELECT uid,city,quality,side,price,expiry,seen,city_source FROM ama_capture_orders WHERE server=?';args=[cfg['servidor']]
            if chunk is not None:sql+=' AND uid IN ('+','.join('?' for _ in chunk)+')';args+=chunk
            for uid,city,q,side,p,expiry,seen,cs in db.execute(sql,args):
                if city not in allowed:continue
                field=LOCAL_FIELDS[0 if side=='offer' else 1];key=uid,city,q,field
                rank=(seen,-p if side=='offer' else p,expiry);old=out.get(key)
                if old is None or rank>old[0]:out[key]=(rank,p,seen,cs,expiry)
    return {k:{'price':p,'stamp':datetime.fromtimestamp(seen,timezone.utc).isoformat(),'source':LOCAL_SOURCE+'; '+cs,'active':expiry>now,'expiry':expiry} for k,(_,p,seen,cs,expiry) in out.items()}


def save_quality_prices(cfg,ids,rows):
    allowed=set(cfg['cidades_compra']+cfg['cidades_venda']);records=[]
    for e in rows:
        try:q=int(e['quality']);uid=e['item_id'];city=e['city']
        except (KeyError,ValueError,TypeError):continue
        if q not in range(1,6) or uid not in ids or city not in allowed:continue
        for f in LOCAL_FIELDS:
            p=positive_number(e.get(f));stamp=e.get(f+'_date');ts=quote_timestamp(stamp)
            if p and ts is not None:records.append((cfg['servidor'],uid,city,q,f,p,stamp,ts,e.get('_source','AODP')))
    if records:
        with db_session() as db:
            for offset in range(0,len(records),3000):
                chunk=records[offset:offset+3000]
                with _CACHE_LOCK,db:
                    hist.prices(db,((a,b,c,q,k,p,t,z) for a,b,c,q,k,p,stamp,t,z in chunk))
                    db.executemany("INSERT INTO ama_quality_quotes VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(server,uid,city,quality,field) DO UPDATE SET price=excluded.price,stamp=excluded.stamp,ts=excluded.ts,source=excluded.source WHERE excluded.ts>ama_quality_quotes.ts OR (excluded.ts=ama_quality_quotes.ts AND ((excluded.field='sell_price_min' AND excluded.price>ama_quality_quotes.price) OR (excluded.field='buy_price_max' AND excluded.price<ama_quality_quotes.price)))",chunk)


def quality_records(cfg,uid=None,ids=None):
    sql='SELECT uid,city,quality,field,price,stamp,source FROM ama_quality_quotes WHERE server=?';args=[cfg['servidor']]
    if uid:ids={uid}
    ordered=sorted(ids) if ids is not None else None
    chunks=[None] if ordered is None else [ordered[i:i+400] for i in range(0,len(ordered),400)]
    rows=[]
    with db_session() as db:
        for chunk in chunks:
            query=sql if chunk is None else sql+' AND uid IN ('+','.join('?' for _ in chunk)+')'
            rows.extend(db.execute(query,args+(chunk or [])))
    return rows


# Experimental passive decoder. Protocol18 field encodings: AODP photon package
# (MIT, https://github.com/ao-data/albiondata-client/tree/c6edd9456bec/client/photon).
# Event names/fields: AlbionPacketExplorer schema (MIT, 2026-09-03),
# https://github.com/LuluStudioX/AlbionPacketExplorer ; no copied implementation.
# Strict subset; unknown encodings fail closed. No network writes or game automation.
class AMAProtocol18:
    def __init__(self,b):self.b=b;self.i=0;self.budget=20000
    def take(self,n):
        if n<0 or self.i+n>len(self.b):raise ValueError('truncado')
        v=self.b[self.i:self.i+n];self.i+=n;return v
    def byte(self):return self.take(1)[0]
    def var(self):
        v=0
        for i in range(10):
            b=self.byte();v|=(b&127)<<(i*7)
            if b<128:
                if v>=2**64:raise ValueError('varint')
                return v
        raise ValueError('varint')
    def count(self,limit=10000):
        n=self.var()
        if n>limit:raise ValueError('limite')
        return n
    def val(self,t,depth=0):
        import struct
        self.budget-=1
        if self.budget<0 or depth>12:raise ValueError('limite')
        if t in (0,8):return None
        if t==2:
            b=self.byte()
            if b not in (0,1):raise ValueError('bool')
            return bool(b)
        if t==3:return self.byte()
        if t==4:return int.from_bytes(self.take(2),'little',signed=True)
        if t in (5,6):return struct.unpack('<f' if t==5 else '<d',self.take(4 if t==5 else 8))[0]
        if t==7:return self.take(self.count(500000)).decode('utf-8')
        if t in (9,10):
            n=self.var();return (n>>1)^-(n&1)
        if 11<=t<=18:
            n=int.from_bytes(self.take(2 if t in (13,14,17,18) else 1),'little');return -n if t in (12,14,16,18) else n
        if t in (27,28):return t==28
        if 29<=t<=34:return 0
        if t>=128 or t==19:
            code=t&127 if t>=128 else self.byte();return ('custom',code,self.take(self.count(500000)))
        if t==23:return [self.val(self.byte(),depth+1) for _ in range(self.count())]
        if t==64:
            n=self.count();typ=self.byte();return [self.val(typ,depth+1) for _ in range(n)]
        if 64<t<128:
            typ=t&63;n=self.count()
            if typ==3:return self.take(n)
            if typ==2:
                p=self.take((n+7)//8);return [bool(p[i//8]&(1<<(i%8))) for i in range(n)]
            if typ==19:
                code=self.byte();return [('custom',code,self.take(self.count(500000))) for _ in range(n)]
            return [self.val(typ,depth+1) for _ in range(n)]
        raise ValueError('tipo não suportado')
    def params(self):
        p={}
        for _ in range(self.count(256)):
            k=self.byte()
            if k in p:raise ValueError('chave duplicada')
            p[k]=self.val(self.byte())
        return p

def ama_decode_message(b, diagnostic=None):
    if len(b)<4 or b[0]!=243 or b[1] not in (2,3,4,7):
        if diagnostic is not None:diagnostic['reason']='cabeçalho não suportado'
        return None
    try:
        r=AMAProtocol18(b[2:]);wire=r.byte();kind='request' if b[1]==2 else 'event' if b[1]==4 else 'response';rc=None
        if diagnostic is not None:diagnostic.update(kind=kind,wire=wire)
        if kind=='response':
            rc=int.from_bytes(r.take(2),'little',signed=True)
            if diagnostic is not None:diagnostic['response_rc']=rc
            debug=r.val(r.byte())
            if debug is not None and not isinstance(debug,str):raise ValueError('tipo de debug não suportado')
        p=r.params()
        if diagnostic is not None:diagnostic['fields']=tuple(sorted(p))
        if r.i!=len(r.b):raise ValueError('bytes restantes')
        code=p.get(252 if kind=='event' else 253)
        # The full Albion event/operation code is the explicit echo, not the byte header.
        if type(code) is not int or not 0<code<65536:
            if diagnostic is not None and kind=='response':diagnostic.update(response_wire=wire,response_rc=rc,response_fields=tuple(sorted(p)))
            raise ValueError('código de evento ausente')
        return kind,code,rc,p
    except (ValueError,TypeError,OverflowError,UnicodeError) as ex:
        if diagnostic is not None:diagnostic['reason']=str(ex) if str(ex) in ('truncado','limite','varint','bool','tipo não suportado','chave duplicada','tipo de debug não suportado','bytes restantes','código de evento ausente') else type(ex).__name__
        return None

def ama_int(v,minimum=1,maximum=2**63-1):return type(v) is int and minimum<=v<=maximum

def ama_guid(v):
    if isinstance(v,tuple) and len(v)==3 and v[0]=='custom':v=v[2]
    return v.hex() if isinstance(v,bytes) and len(v)==16 and any(v) else None

def ama_slots(v):
    # InventoryState also carries Byte[] in the public schema; no reinterpretation as packed shorts.
    if isinstance(v,bytes):v=list(v)
    if not isinstance(v,list) or len(v)>2000 or any(not ama_int(x,0) for x in v):return None
    ids=[x for x in v if x]
    return ids if len(ids)==len(set(ids)) else None

@lru_cache(maxsize=1)
def ama_index_cache(sig):
    raw=load(NAMES,[]);raw=raw.get('items',[]) if isinstance(raw,dict) else raw
    out={};bad=set()
    for row in raw if isinstance(raw,list) else []:
        if not isinstance(row,dict):continue
        try:i=int(row['Index']);u=row['UniqueName']
        except (KeyError,ValueError,TypeError):continue
        if not isinstance(u,str) or not re.fullmatch(r'[A-Z0-9_]+(?:@[1-4])?',u) or i<=0:continue
        if i in out and out[i]!=u:bad.add(i)
        out[i]=u
    return {i:u for i,u in out.items() if i not in bad}

def ama_index():
    try:return ama_index_cache((NAMES.stat().st_mtime_ns,NAMES.stat().st_size))
    except (OSError,ValueError):return {}

def ama_store_purchase(session,token,context,uid,quality,qty,raw,oid,seen,source='ordem local correlacionada; débito não observado',session_meta=None):
    with _CACHE_LOCK,db_session() as db:
        if session_meta is not None:
            started,operation=session_meta
            db.execute('INSERT OR IGNORE INTO ama_auto_sessions VALUES (?,?,?,?)',(session,context[0],started,operation))
        db.execute('INSERT OR IGNORE INTO ama_auto_purchases VALUES (?,?,?,?,?,?,?,?,?,?,?)',(session,token,context[0],context[1],uid,quality,qty,raw,str(oid),seen,source))

def ama_purchases(session):
    with db_session() as db:
        return list(db.execute('SELECT uid,quality,qty,raw,city,seen,oid,source FROM ama_auto_purchases WHERE session=? ORDER BY seen,token',(session,)))

def ama_chest_save(context,guid,slots,seen):
    # Atomic replacement, never append contents of repeated openings.
    with _CACHE_LOCK,db_session() as db:
        db.execute('INSERT INTO ama_auto_chests VALUES (?,?,?,?,?) ON CONFLICT(server,city,guid) DO UPDATE SET seen=excluded.seen,slots=excluded.slots WHERE excluded.seen>=ama_auto_chests.seen',(*context,guid,seen,json.dumps(slots)))

def ama_last_chest(server):
    with db_session() as db:
        r=db.execute('SELECT city,guid,seen,slots FROM ama_auto_chests WHERE server=? ORDER BY seen DESC LIMIT 1',(server,)).fetchone()
    return (r[0],r[1],r[2],json.loads(r[3])) if r else None

class AMAActionTracker:
    """Correlates only the user's own request/response and explicitly opened containers.
    Experimental: modern documented field shapes; never auto-guess unknown fields.
    """
    def __init__(self):
        self.context=None;self.session=None;self.session_server=None;self.targets={};self.rev=0;self.chest_state='Abra um baú no jogo após confirmar a cidade.';self.purchase_state='Aguardando compra confirmada.';self.background_session='capture-'+__import__('uuid').uuid4().hex;self.reset(None)
    def reset(self,context):
        if context and getattr(self,'session_server',None) not in (None,context[0]):self.session=None;self.targets={}
        self.context=context;self.orders={};self.pending={};self.uncertain_flows=set();self.opened={};self.seen={};self.item_buffer={};self.attach_buffer={};self.candidate_chest=None;self.rev+=1
        self.last_purchase=getattr(self,'last_purchase','Nenhuma compra observada.');self.last_attach='Nenhum contêiner observado.';self.last_items='Nenhum item identificado.';self.offer_seen=0;self.offer_reject=0
        self.chest_state='Aguardando abertura de baú; registros antigos são apenas consultas.'
    def track(self,session,targets,server=None,session_meta=None):
        if not session and self.session:self.last_purchase=self.purchase_state
        self.session_meta=session_meta
        self.session=session;self.session_server=server or (self.context[0] if self.context else None);self.targets=dict(targets);self.purchase_state='Aguardando compra própria confirmada.';self.rev+=1
    def offer(self,flow,e,now):
        if not self.context:return
        self.offer_seen+=1
        row=local_order(e,self.context[1],now)
        if not row:self.offer_reject+=1
        if row and row[4]=='offer':
            self.orders[flow,row[0]]=(row,int(e['UnitPriceSilver']),now)
            if len(self.orders)>20000:self.orders.pop(next(iter(self.orders)))
    def purchase_status(self,text):
        self.purchase_state=text;self.last_purchase=text;self.rev+=1
    def expire_purchases(self,now):
        # Expired requests cannot be silently paired with later empty responses.
        expired=False
        for flow,entries in list(self.pending.items()):
            keep=[e for e in entries if 0<=now-e['started']<=30]
            if len(keep)!=len(entries):
                self.uncertain_flows.add(flow);expired=True
            if keep:self.pending[flow]=keep
            else:self.pending.pop(flow,None)
        if expired:self.purchase_status('Solicitação sem resposta no prazo; nenhuma compra registrada.')
    def find_purchase_offer(self,flow,fields,qty,now):
        # IDs are checked against actual locally observed sell offers, not guessed
        # from a fixed field position or the lowest public market price.
        ids={str(v) for v in fields if ama_int(v)}
        found={}
        for oid in ids:
            offer=self.orders.get((flow,oid))
            if not offer:
                with db_session() as db:
                    saved=db.execute("SELECT oid,uid,city,quality,side,price,amount,expiry,seen,city_source FROM ama_capture_orders WHERE server=? AND oid=? AND city=? AND side='offer'",(self.context[0],oid,self.context[1])).fetchone()
                if saved:
                    raw=round(saved[5]*10000)
                    if raw>0:offer=(saved,raw,saved[8])
            if offer:found[oid]=offer
        # A known ID for a different item is stronger evidence than the open tab.
        if len(found)>1:return None,None,'dois IDs de ofertas reconhecidos; vínculo ambíguo',True
        if not found:return None,None,'nenhum dos campos 0/2 corresponde a uma oferta observada',False
        oid,(row,raw,stamp)=next(iter(found.items()))
        field='/'.join(str(k) for k,v in zip((0,2),fields) if str(v)==oid)
        if not 0<=now-stamp<=120 or row[7]<=now or qty>row[6]:
            return None,oid,'oferta reconhecida, mas cotação antiga, expirada ou quantidade insuficiente',True
        return (row,raw),oid,'ID exato no campo '+field,False
    def observe_purchase(self,flow,key,kind,rc,p,now):
        self.expire_purchases(now)
        active=self.session if self.session_server in (None,self.context[0]) else None
        if kind=='request':
            a,qty,b=p.get(0),p.get(1),p.get(2)
            valid=ama_int(qty,1,2**31-1) and ama_int(a,0) and ama_int(b,0) and bool(a or b)
            token=hashlib.sha256(repr((self.background_session,flow,key)).encode()).hexdigest()
            e=dict(started=now,session=self.background_session,session_meta=None,context=self.context,token=token,fields=(a,b),qty=qty,oid=None,offer=None,target=None,reason='',ambiguous=False)
            entries=self.pending.setdefault(flow,[])
            if len(entries)>=100:
                self.uncertain_flows.add(flow)
                self.purchase_status('Limite de solicitações simultâneas; compra não registrada.');return
            entries.append(e)
            if len(entries)>1 or flow in self.uncertain_flows:
                for x in entries:x['ambiguous']=True
            if not valid:self.purchase_status('Solicitação de compra incompleta; não lançada.');return
            offer,oid,reason,blocked=self.find_purchase_offer(flow,(a,b),qty,now)
            e.update(offer=offer,oid=oid,reason=reason)
            if offer:
                e['target']=(offer[0][1],offer[0][3])
                if active and self.targets.get(e['target'][0])==e['target'][1]:e.update(session=active,session_meta=self.session_meta)
            elif active and not blocked and len(self.targets)==1:
                # User workflow: the corresponding item detail is open when buying.
                # This is a contextual association, never proof of exact order/price.
                e['target']=next(iter(self.targets.items()));e.update(session=active,session_meta=self.session_meta)
            if not e['target']:
                self.purchase_status('Compra sem vínculo seguro: '+reason+'.');return
            if e['ambiguous']:
                self.purchase_status('Item vinculado, mas resposta anterior ainda não resolvida; não será presumida.');return
            self.purchase_status(('Oferta vinculada ('+reason+')' if offer else 'Item vinculado pela operação aberta; '+reason+'; preço não identificado')+'; aguardando resposta da compra.');return
        entries=self.pending.get(flow,[])
        if not entries:
            self.purchase_status('Resposta 83 sem solicitação correspondente no prazo; não lançada.')
            return
        has_fields=any(i in p for i in (0,1,2))
        if has_fields:
            candidates=[e for e in entries if (p.get(0),p.get(2))==e['fields'] and ama_int(p.get(1)) and ama_int(e['qty']) and p[1]<=e['qty']]
        else:candidates=entries if len(entries)==1 and not entries[0]['ambiguous'] and flow not in self.uncertain_flows else []
        if len(candidates)!=1:
            self.uncertain_flows.add(flow)
            for e in entries:e['ambiguous']=True
            self.purchase_status('Resposta 83 ambígua ou divergente; nenhuma compra lançada automaticamente.');return
        e=candidates[0]
        entries.remove(e)
        if not entries:self.pending.pop(flow,None)
        if rc!=0:
            self.purchase_status(f'Compra recusada pelo servidor (retorno {rc}); não lançada.');return
        if not e['target'] or not e['session'] or e['context']!=self.context:
            self.purchase_status('Resposta de sucesso sem vínculo seguro com a operação; não lançada.');return
        uid,q=e['target'];qty=p[1] if has_fields else e['qty']
        if e['offer']:
            row,raw=e['offer'];oid=row[0];source='ID exato da oferta; preço observado; débito não observado'
        else:
            raw=None;oid=e['oid'] or '';source='item/qualidade pela aba aberta; preço não identificado'
        ama_store_purchase(e['session'],e['token'],e['context'],uid,q,qty,raw,oid,now,source,e['session_meta'])
        self.trade_revision=getattr(self,'trade_revision',0)+1
        self.purchase_status('Compra registrada automaticamente: '+('oferta local identificada.' if raw is not None else 'item vinculado à aba aberta; preço não identificado.'))
    def observe(self,flow,key,msg,now=None):
        if not self.context or msg is None:return
        now=time.time() if now is None else now;kind,code,rc,p=msg
        if (kind,code) not in {('request',83),('response',83),('request',98),('request',99),('event',99),('event',28),('event',30),('event',32),('event',33),('event',35),('event',26),('event',27),('event',100),('event',101)}:return
        if key in self.seen:return
        self.seen[key]=now
        if len(self.seen)>16000:self.seen.pop(next(iter(self.seen)))
        # Requests and replies are correlated automatically; no manual review list.
        if code==83 and kind in ('request','response'):
            self.observe_purchase(flow,key,kind,rc,p,now);return
        # Item objects can precede AttachItemContainer. Cache only the documented fields,
        # by connection, with bounded lifetime. Unknown quality stays unknown.
        if kind=='event' and code in (30,32,33,35):
            obj,index,qty=p.get(0),p.get(1),p.get(2)
            if all(ama_int(v) for v in (obj,index,qty)) and qty<2**31:
                index_map=ama_index();uid=index_map.get(index)
                q=p.get(6) if code==30 else 1 if uid and (raw_resource_type(uid) or refine_type(uid) or re.match(r'^T\d+_(?:POTION|MEAL|FOOD|FISH|JOURNAL)',uid)) else None
                if not ama_int(q,1,5):q=None
                self.item_buffer[(flow,obj)]=(now,(uid,index,q,qty))
                if len(self.item_buffer)>12000:self.item_buffer.pop(next(iter(self.item_buffer)))
                self.last_items=f'Itens em memória: {len(self.item_buffer)}; catálogo: {len(index_map)} índices.'
        if kind=='event' and code==99:
            # The live log contains an Int array in field 3. Treat it as a candidate
            # only until IDs match; without an opening request it is not a confirmed chest.
            slots=ama_slots(p.get(3));g1=ama_guid(p.get(1));g2=ama_guid(p.get(2));obj=p.get(0)
            if isinstance(p.get(3),(list,bytes)):
                seq=p[3];self.last_attach=f'Evento 99: vetor de {len(seq)} posições; zeros={sum(type(x) is int and x==0 for x in seq)}; negativos={sum(type(x) is int and x<0 for x in seq)}; formato válido={slots is not None}.'
            if slots is not None and g1 and g2 and ama_int(obj):
                key=(flow,obj,g1,g2);self.attach_buffer[key]=(now,slots);self.candidate_chest=None
                if len(self.attach_buffer)>16:self.attach_buffer.pop(next(iter(self.attach_buffer)))
        if kind=='event' and code in (30,32,33,35,99):
            for (af,ob,g1,g2),(stamp,slots) in reversed(list(self.attach_buffer.items())):
                if af!=flow or not 0<=now-stamp<=20:continue
                matches=[self.item_buffer.get((af,x)) for x in slots]
                resolved=[v[1] for v in matches if v and abs(v[0]-stamp)<=30]
                self.last_attach=f'Evento 99: {len(slots)} IDs não vazios; {len(resolved)} vinculados a itens; {sum(bool(v[0]) for v in resolved)} com nome; {sum(v[2] is not None for v in resolved)} com qualidade reconhecida.'
                o0=self.opened.get(flow)
                if o0 and ob==o0['obj'] and 0<=stamp-o0['started']<=15:
                    # Only a matching opening permits automatic publication.
                    for x,v in zip(slots,matches):
                        if v and abs(v[0]-stamp)<=30:o0['items'][x]=v[1]
                    if o0['request_guid'] in (g1,g2):
                        gg=o0['request_guid'];o0['guids'].add(gg);o0['states'][gg]=slots
                elif not o0:
                    # Complete association can be previewed without claiming it is a chest.
                    # Unknown items/qualities are visible, never substituted.
                    if slots and len(resolved)==len(slots):
                        ident='candidato:'+hashlib.sha256((g1+g2+str(ob)).encode()).hexdigest()
                        self.candidate_chest=(self.context[1],ident,stamp,resolved)
                    msg=self.last_attach+' Abertura não confirmada: prévia do contêiner, não baú validado.'
                    if self.chest_state!=msg:self.chest_state=msg;self.rev+=1
                break
        if kind=='request' and code==98:
            if not ama_int(p.get(0)):return
            self.opened[flow]={'obj':p[0],'started':now,'request_guid':ama_guid(p.get(2)),'guids':set(),'items':{},'states':{},'published':None}
            if len(self.opened)>8:self.opened.pop(next(iter(self.opened)))
            self.chest_state='Baú solicitado; aguardando a lista completa do contêiner.';self.rev+=1;return
        o=self.opened.get(flow)
        if not o:return
        if kind=='request' and code==99:
            if p.get(0)==o['obj']:self.opened.pop(flow,None)
            return
        if o['published'] and code in (26,27,100,101):
            # Do not apply guessed deltas: mark snapshot stale on changes to this GUID.
            if any(ama_guid(v)==o['published'] for v in p.values()):
                self.chest_state='Conteúdo pode ter mudado; reabra o baú para capturar uma nova lista.';self.rev+=1
            return
        if now-o['started']>15 or kind!='event':return
        if code==99 and p.get(0)==o['obj']:
            for k in (1,2):
                g=ama_guid(p.get(k))
                if g:o['guids'].add(g)
        elif code==28:
            g=ama_guid(p.get(1));slots=ama_slots(p.get(0))
            if g and slots is not None and (2 not in p or p[2]==o['obj']):o['states'][g]=slots
            else:self.chest_state='Lista de inventário recebida, mas formato ou vínculo não confirmado.';self.rev+=1
        elif code in (30,32,33,35):
            obj,index,qty=p.get(0),p.get(1),p.get(2)
            if not all(ama_int(v) for v in (obj,index,qty)) or qty>=2**31:return
            uid=ama_index().get(index)
            # Only normal quality for known stackable families; never merge quality unknown.
            q=p.get(6) if code==30 else 1 if uid and (raw_resource_type(uid) or refine_type(uid) or re.match(r'^T\d+_(?:POTION|MEAL|FOOD|FISH|JOURNAL)',uid)) else None
            q=q if ama_int(q,1,5) else None
            o['items'][obj]=(uid,index,q,qty)
            if len(o['items'])>5000:o['items'].pop(next(iter(o['items'])))
        else:return
        candidates=set(o['states'])&o['guids']
        if o['request_guid']:candidates&={o['request_guid']}
        if len(candidates)!=1:
            if o['states']:self.chest_state='Lista de inventário recebida; aguardando vínculo inequívoco com o baú.';self.rev+=1
            return
        g=next(iter(candidates));slots=o['states'][g]
        if not all(x in o['items'] for x in slots):
            self.chest_state=f'Baú identificado: {sum(x in o["items"] for x in slots)}/{len(slots)} espaços resolvidos. Aguardando dados.';self.rev+=1;return
        data=[o['items'][x] for x in slots]
        if o['published']==g and o.get('data')==data:return
        ama_chest_save(self.context,g,data,now);o['published']=g;o['data']=data
        self.chest_state=f'Baú observado: {len(slots)} espaços. Confira a captura com o jogo; formato experimental.';self.rev+=1

# Use real dated quotes, never substitute a price from a different city or quality.
def ama_destinations(cfg,uid,quality,qty,prices,method,books=None,limit=3,quote_snapshot=None):
    if not uid or quality not in range(1,6) or not qty:return []
    data=city_comparison(cfg,uid,quality,prices,quote_snapshot);fresh={};field='buy_price_max' if method=='Direta' else 'sell_price_min'
    for c,fields in data.items():
        entry=dict(prices.get((uid,c),{}) if quality==1 else prices.get((uid,c),{}).get('quality_quotes',{}).get(str(quality),{}));entry['display_quotes']={}
        for f in LOCAL_FIELDS:
            eligible=[v for v in (fields[f]['local'],fields[f]['api']) if v and v.get('active',True) and (not v.get('expiry') or v['expiry']>time.time()) and recent(v.get('stamp'),cfg['idade_max_horas'])];obs=max(eligible,key=lambda v:quote_timestamp(v.get('stamp')) or 0,default={});entry['display_quotes'][f]=obs
            entry[f]=positive_number(obs.get('price')) if obs.get('active',True) and (not obs.get('expiry') or obs['expiry']>time.time()) and recent(obs.get('stamp'),cfg['idade_max_horas']) else 0
            entry[f+'_date']=obs.get('stamp')
        fresh[uid,c]=entry
    guard=PriceGuard(fresh);tax=cfg['imposto_premium' if cfg['premium'] else 'imposto_sem_premium']/100;fee=cfg['taxa_ordem']/100 if method=='Ordem' else 0;result=[]
    for c in CITIES:
        if c=='Black Market' and (method!='Direta' or not re.match(r'^T[4-8]_(?:MAIN_|2H_|OFF_|HEAD_|ARMOR_|SHOES_|BAG|CAPE)',uid)):continue
        p=fresh[uid,c];obs=p['display_quotes'][field];v=p[field]
        if not v or guard.reason(uid,c,field,v):continue
        stamp=obs.get('stamp');source=obs.get('source','—');gross=v*qty;note='Anúncio; venda não garantida' if method=='Ordem' else 'Cotação; quantidade não verificada'
        if method=='Direta' and books is not None:
            lv=books.get((uid,c),{}).get('buy',[]);st=getattr(books,'stats',{}).get((uid,c),{}).get('buy',{})
            good=[(price,amount,c) for price,amount,_ in lv if not guard.reason(uid,c,field,price,book=True) and recent(st.get('stamps',{}).get(price),cfg['idade_max_ofertas_horas']) and (quote_timestamp(st.get('stamps',{}).get(price)) or 0)>=(quote_timestamp(stamp) or 0)-1]
            fill=fill_levels(good,qty,reverse=True)
            if fill is not None:
                gross=fill[0];v=gross/qty;note='Lote observado; pode mudar';source=st.get('source',source)
            elif lv:continue # known insufficient book: no full-lot projection
        result.append(dict(city=c,price=v,net=gross*(1-tax-fee),stamp=stamp,source=source,note=note))
    return sorted(result,key=lambda x:x['net'],reverse=True)[:limit]


def chest_market_uid(uid):
    """Normalize explicit enchantment; never infer tier or enchantment."""
    return market_id(uid) if uid else uid


def chest_destinations(cfg,uid,quality,qty,prices,method,books=None,limit=3,quote_snapshot=None):
    """Chest-only suggestions. Confirmed-quality fresh prices always rank first.
    References are not executable prices and never feed trade/profit calculations.
    """
    if not uid or not qty:return []
    known=quality in range(1,6)
    valid=ama_destinations(cfg,uid,quality,qty,prices,method,books,limit=limit,quote_snapshot=quote_snapshot) if known else []
    if len(valid)>=limit:return valid
    used={d['city'] for d in valid};refs={}
    preferred='buy_price_max' if method=='Direta' else 'sell_price_min'
    alternate='sell_price_min' if method=='Direta' else 'buy_price_max'
    for q in ([quality] if known else range(1,6)):
        data=city_comparison(cfg,uid,q,prices,quote_snapshot)
        gp={(uid,cc):(prices.get((uid,cc),{}) if q==1 else prices.get((uid,cc),{}).get('quality_quotes',{}).get(str(q),{})) for cc in CITIES}
        guard=PriceGuard(gp)
        for c,fields in data.items():
            if c in used:continue
            if c=='Black Market' and (method!='Direta' or not re.match(r'^T[4-8]_(?:MAIN_|2H_|OFF_|HEAD_|ARMOR_|SHOES_|BAG|CAPE)',uid)):continue
            for field in (preferred,alternate,'history'):
                if c=='Black Market' and field!='buy_price_max':continue
                f=fields.get(field,{})
                # No quarantined extreme prices, even as references.
                if f.get('excluded'):continue
                for obs in (f.get('local'),f.get('api')):
                    if not obs:continue
                    v=positive_number(obs.get('price'));stamp=obs.get('stamp');ts=quote_timestamp(stamp)
                    if not v or ts is None or not recent(stamp,90*24):continue
                    # Test the exact observation as well as the selected observation.
                    if field in LOCAL_FIELDS and guard.reason(uid,c,field,v):continue
                    fresh=recent(stamp,cfg['idade_max_horas']) and obs.get('active',True) and (not obs.get('expiry') or obs['expiry']>time.time())
                    kind=0 if field==preferred and fresh else 1 if field==alternate and fresh else 2 if field==preferred else 3 if field==alternate else 4
                    # Prefer the same sale method and current data, then normal quality if unknown.
                    rank=(kind,0 if known or q==1 else 1,q,-ts)
                    if c in refs and rank>=refs[c][0]:continue
                    label={'buy_price_max':'ordem de compra','sell_price_min':'preço de anúncio','history':'histórico de vendas'}[field]
                    notes=['REFERÊNCIA — não garante venda do lote',label]
                    if not known:notes.append('qualidade do baú desconhecida; cotação '+QUALITY_LABELS[q])
                    if not fresh and field!='history':notes.append('cotação antiga ou vencida')
                    if field==preferred and fresh and known:notes.append('quantidade do lote não validada')
                    tax=cfg['imposto_premium' if cfg['premium'] else 'imposto_sem_premium']/100
                    fee=cfg['taxa_ordem']/100 if field=='sell_price_min' or (field=='history' and method=='Ordem') else 0
                    refs[c]=(rank,dict(city=c,price=v,net=v*qty*(1-tax-fee),stamp=stamp,source=obs.get('source','—'),note='; '.join(notes),reference=True))
    # References only fill unused destinations; rank by confidence before estimated amount.
    ranked=sorted(refs.values(),key=lambda x:(x[0][:3],-x[1]['net']))
    return valid+[d for _,d in ranked[:max(0,limit-len(valid))]]


class IntegratedCapture:
    def __init__(self):
        self.actions=AMAActionTracker();self.action_diagnostics={};self.action_shapes=deque(maxlen=80);self.action_important=deque(maxlen=40);self.action_flow=None;self.direction='server';self.reader=MarketPacketReader(self.observe_action);self.out_reader=MarketPacketReader(self.observe_action);self.stop_event=threading.Event();self.lock=threading.Lock();self.context=None;self.status='Iniciando captura experimental';self.packets=0;self.count=0;self.last=0;self.rejected=0;self.thread=None;self.changed=set();self.unique=set();self.server='west';self.enabled=True;self.zone_city=None;self.location_source='Aguardando mudança de região';self.location_flow=None;self.location_seen=deque(maxlen=128);self.market_override=False;self.track_requests=queue.SimpleQueue();self.offer_writes=queue.Queue(maxsize=64);self.offer_writer=None;self.offer_dropped=0;self.capture_errors=deque(maxlen=10);self.capture_interfaces=0
    def request_tracking(self,session,targets,server=None,session_meta=None):
        self.track_requests.put((session,dict(targets),server,session_meta))
        if self.lock.acquire(blocking=False):
            try:self.apply_tracking_requests()
            finally:self.lock.release()
    def apply_tracking_requests(self):
        # Called under capture.lock, before decoding any later packet.
        while True:
            try:request=self.track_requests.get_nowait()
            except queue.Empty:break
            self.actions.track(*request)
    def _set_city(self,city,source,flow=None):
        # Caller holds lock; keep packet readers intact during their callbacks.
        new_context=(self.server,city) if city in CITIES else None
        if new_context!=self.context or (flow is not None and self.location_flow not in (None,flow)):
            self.context=new_context;self.actions.reset(new_context)
        self.location_source=source;self.location_flow=flow
    def configure_region(self,server):
        with self.lock:
            if server==self.server:return
            self.server=server;self.zone_city=None;self.market_override=False;self.location_seen.clear();self._set_city(None,'Região alterada; aguardando identificação')
            self.reader=MarketPacketReader(self.observe_action);self.out_reader=MarketPacketReader(self.observe_action)
    def set_context(self,server,city):
        self.configure_region(server)
        with self.lock:
            self.enabled=True;self.zone_city=city if city in CITIES else None;self.market_override=False
            self._set_city(self.zone_city,'Manual (até a próxima mudança de região)' if self.zone_city else 'Automática: aguardando região')
    def set_enabled(self,enabled):
        with self.lock:
            self.enabled=bool(enabled);self.zone_city=None;self.market_override=False;self.location_seen.clear()
            self._set_city(None,'Automática: aguardando região' if enabled else 'Captura pausada')
            self.reader=MarketPacketReader(self.observe_action);self.out_reader=MarketPacketReader(self.observe_action)
    def observe_location(self,kind,code,rc,p,key):
        # ChangeCluster (41), field 0; Join (2), field 8, documented in
        # albion-lens and ao-data/albiondata-client operation_join.go.
        if not self.enabled or self.direction!='server' or kind!='response' or code not in (2,41) or rc!=0:return
        if key in self.location_seen:return
        self.location_seen.append(key)
        raw=p.get(0 if code==41 else 8)
        if code==2 and (type(raw) not in (str,int) or not str(raw).strip()):return
        city=ama_zone_city(raw);self.zone_city=city;self.market_override=False
        self._set_city(city,('Automática: entrada no jogo' if code==2 else 'Automática: mudança de região') if city else 'Fora de cidade conhecida / região não identificada',self.action_flow)
        # Numeric public map IDs only; no instance GUID, character or private data.
        zone_id=str(raw).strip() if type(raw) in (str,int) else ''
        safe_id=zone_id if re.fullmatch(r'[0-9]{1,8}(?:#[0-9]{1,6})?',zone_id) else type(raw).__name__
        self.action_important.append(f'Localização {code}: '+(city or 'não reconhecida')+' | mapa='+safe_id)
        if not city:self.actions.chest_state='Aguardando cidade identificada; nenhum baú será vinculado a uma cidade incorreta.'
    def market_context(self,orders):
        explicit=ama_market_city(orders)
        if explicit:
            if self.zone_city is None or explicit==self.zone_city or (self.zone_city=='Caerleon' and explicit=='Black Market'):
                self.market_override=explicit!=self.zone_city
                self._set_city(explicit,'Automática: cidade explícita do mercado',self.action_flow)
        elif self.market_override and self.zone_city and all(e.get('LocationId') in (None,'',0,'0') for e in orders):
            self.market_override=False;self._set_city(self.zone_city,'Automática: região atual',self.action_flow)
        return self.context
    def location_snapshot(self):
        with self.lock:return self.context,self.location_source,self.enabled
    def _action_count(self,key):
        if key in self.action_diagnostics or len(self.action_diagnostics)<1024:self.action_diagnostics[key]=self.action_diagnostics.get(key,0)+1
    def observe_action(self,b):
        if self.enabled and self.action_flow and len(b)<=500000:
            reader=self.reader if self.direction=='server' else self.out_reader
            self._action_count((self.direction,'mensagens'))
            try:
                diagnostic={};msg=ama_decode_message(b,diagnostic)
                if not msg:
                    kind=diagnostic.get('kind','desconhecido');reason=diagnostic.get('reason','desconhecido')
                    self._action_count((self.direction,'não decodificada',kind,reason))
                    if self.direction=='server' and kind=='response' and self.actions.pending.get(self.action_flow):
                        self.action_important.append(f"Resposta não identificada durante compra: wire={diagnostic.get('wire')} retorno={diagnostic.get('response_rc')} campos={diagnostic.get('fields','não decodificados')} motivo={reason}; não confirma compra.")
                    return
                kind,code,rc,p=msg
                self._action_count((kind,code))
                self.observe_location(kind,code,rc,p,(self.action_flow,reader.message_key))
                if code in (2,41,83,98,99,28,30,32,33,35) and ((self.direction=='client' and kind=='request') or (self.direction=='server' and kind in ('response','event'))):
                    # Only schema metadata: no raw bytes, IP addresses, IDs, names or field values.
                    shape=' '.join(f'{k}:{type(v).__name__}'+(f'[{len(v)}]' if isinstance(v,(list,bytes,tuple)) else '') for k,v in sorted(p.items()) if k not in (252,253))
                    self.action_shapes.append(f'{datetime.now().strftime("%H:%M:%S")} {kind} {code}'+(f' retorno={rc}' if rc is not None else '')+f' wire={diagnostic.get("wire")} '+shape)
                if not self.context:
                    if code==83 and kind in ('request','response'):
                        self._action_count(('Compra 83','ignorada: cidade não identificada'))
                        self.actions.purchase_state='Compra observada sem cidade confirmada; não registrada.';self.actions.rev+=1
                    if kind=='event' and code==99:
                        self._action_count(('event 99','ignorado: cidade não identificada'))
                        self.action_important.append('Evento 99 recebido sem cidade identificada; baú não vinculado. Reabra após identificar a cidade.')
                        self.actions.chest_state='Contêiner recebido sem cidade identificada; reabra após confirmar a cidade.';self.actions.rev+=1
                    return
                if (self.direction=='client' and kind=='request') or (self.direction=='server' and kind in ('response','event')):
                    self.actions.observe(self.action_flow,(self.direction,reader.message_key),msg)
                    if code==83 and kind in ('request','response'):
                        self.action_important.append(f'{kind} 83 retorno={rc} quantidade={p.get(1) if type(p.get(1)) is int else "não identificada"} campos={sorted(k for k in p if k not in (252,253))} sessão={bool(self.actions.session)}: {self.actions.purchase_state}')
                        if self.actions.session:self.actions.last_purchase=self.actions.purchase_state
                    elif code==99 and kind=='event':self.action_important.append(self.actions.last_attach)
                    elif code==32 and kind=='event' and self.actions.pending.get(self.action_flow):
                        self.action_important.append('Evento 32 durante compra pendente; não é confirmação de compra.')
                    elif code==30 and kind=='event' and type(p.get(6)) is str:
                        self._action_count(('event 30','campo 6 texto; qualidade não confirmada'))
            except Exception as ex:
                self._action_count(('rastreador','erro',type(ex).__name__));self.actions.purchase_state='Falha no rastreador: '+type(ex).__name__;self.actions.rev+=1
    def action_report(self):
        with self.lock:
            a=self.actions;a.expire_purchases(time.time());d=dict(self.action_diagnostics);shapes=list(self.action_shapes);context=bool(self.context);enc=self.reader.encrypted+self.out_reader.encrypted
            lines=[f'Auto {APP_VERSION[3]} — diagnóstico passivo','Cidade confirmada: '+('sim' if context else 'não'),'Cidade atual: '+(self.context[1] if self.context else 'não identificada'),'Origem da cidade: '+self.location_source,f'Mensagens cifradas: {enc}', 'Baú: '+a.chest_state,'Compras: '+a.purchase_state,'Operação acompanhada: '+('sim' if a.session else 'não'),f'Solicitações aguardando resposta: {sum(map(len,a.pending.values()))}',f'Itens-alvo da operação: {len(a.targets)}',f'Ofertas locais correlacionáveis: {len(a.orders)}',f'Ofertas analisadas / rejeitadas: {a.offer_seen} / {a.offer_reject}', 'Última situação de compra: '+a.last_purchase, a.last_items, a.last_attach,f'Interfaces abertas: {self.capture_interfaces} | Fila de preços: {self.offer_writes.qsize()} | Ofertas descartadas por fila cheia: {self.offer_dropped}',*self.capture_errors,'', 'Mensagens reconhecidas (código / quantidade):']
            lines.extend(f'{kind} {code}: {d.get((kind,code),0)}' for kind,code in [('response',2),('response',41),('request',98),('response',98),('event',99),('event',28),('event',30),('event',32),('event',33),('event',35),('request',83),('response',83)])
            lines+=['','Contagem geral (inclui códigos não reconhecidos pelo rastreador):']
            lines.extend(' / '.join(map(str,k))+': '+str(v) for k,v in sorted(d.items(),key=lambda kv:(-kv[1],str(kv[0])))[:100])
            lines+=['','Eventos de compra e contêiner preservados:']+list(self.action_important)
            lines+=['','Últimos formatos de eventos relevantes (sem conteúdo dos campos):']+shapes[-30:]
            return '\n'.join(lines)
    def snapshot(self):
        with self.lock:return self.status,self.packets,self.count,self.last,self.rejected,self.reader.encrypted
    def take_changes(self,server):
        with self.lock:
            selected={u for srv,u,q in self.changed if srv==server}
            self.changed={k for k in self.changed if k[0]!=server}
            return selected
    def unique_count(self,server):
        with self.lock:return len({u for srv,u,q in self.unique if srv==server})
    def ui_snapshot(self,server):
        if not self.lock.acquire(blocking=False):return None
        try:
            if server!=self.server:return None
            self.apply_tracking_requests()
            a=self.actions;a.expire_purchases(time.time())
            changed={u for srv,u,q in self.changed if srv==server}
            self.changed={k for k in self.changed if k[0]!=server}
            return (self.context,self.location_source,self.enabled,
                    self.status,self.packets,self.count,self.last,self.rejected,self.reader.encrypted,
                    len({u for srv,u,q in self.unique if srv==server}),changed,
                    a.rev,getattr(a,'trade_revision',0),a.chest_state,
                    a.candidate_chest if a.context and a.context[0]==server else None)
        finally:self.lock.release()

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stop_event.clear()
        if self.offer_writer is None or not self.offer_writer.is_alive():
            self.offer_writer=threading.Thread(target=self.write_offers,name='AMA-Ofertas',daemon=True);self.offer_writer.start()
        self.thread=threading.Thread(target=self.run,name='AMA-Captura',daemon=True);self.thread.start()
    def stop(self):self.stop_event.set()

    def enqueue_offers(self,context,orders,now):
        # Do not block reception of location, chest and purchase packets on a
        # busy market/history database. Only price observations may be dropped.
        try:self.offer_writes.put_nowait((context,orders,now))
        except queue.Full:
            self.offer_dropped+=len(orders);self.rejected+=len(orders)

    def write_offers(self):
        while (not self.stop_event.is_set() or not self.offer_writes.empty() or
               (self.thread is not None and self.thread.is_alive())):
            try:context,orders,seen=self.offer_writes.get(timeout=.3)
            except queue.Empty:continue
            try:
                changed=set();n=store_local_orders(context[0],orders,context[1],now=seen,changed=changed)
                with self.lock:
                    self.changed.update(changed);self.unique.update(changed);self.count+=n;self.rejected+=len(orders)-n;self.last=max(self.last,seen) if n else self.last
            except Exception as ex:
                with self.lock:
                    self.capture_errors.append('Gravação de preços: '+str(ex)[:120]);self.rejected+=len(orders)

    def process_datagram(self,incoming,flow,payload):
        # Split out the deterministic packet path for regression tests.
        with self.lock:
            self.apply_tracking_requests()
            if not self.enabled:return
            self.action_flow=(flow[1],flow[0],flow[3],flow[2]) if incoming else flow
            if not incoming:
                self.direction='client';self.out_reader.feed(payload,flow);return
            self.direction='server';self.packets+=1;orders=self.reader.feed(payload,flow)
            if not orders:return
            context=self.market_context(orders)
            if context is None:self.rejected+=len(orders);return
            try:
                now=time.time()
                for e in orders:self.actions.offer(self.action_flow,e,now)
                self.enqueue_offers(context,orders,now)
            except Exception as ex:self.capture_errors.append('Oferta: '+str(ex)[:120])

    def run(self):
        try:
            from scapy.all import sniff, UDP, IP, IPv6, conf, get_working_ifaces
            if sys.platform=='win32':conf.use_pcap=True
            if sys.platform=='win32' and not conf.use_pcap:raise RuntimeError('Npcap não encontrado')
        except ModuleNotFoundError as ex:
            with self.lock:self.status=f'Módulo ausente: {ex.name}. Confira o Python em Diagnóstico.'
            return
        except Exception as ex:
            with self.lock:self.status='Captura indisponível: '+str(ex)[:160]
            return
        def packet(pkt):
            try:
                if UDP not in pkt:return
                incoming=int(pkt[UDP].sport)==5056
                if not incoming and int(pkt[UDP].dport)!=5056:return
                ip=pkt.getlayer(IP) or pkt.getlayer(IPv6)
                if ip is None:return
                flow=(ip.src,ip.dst,int(pkt[UDP].sport),int(pkt[UDP].dport))
                self.process_datagram(incoming,flow,bytes(pkt[UDP].payload))
            except Exception as ex:
                with self.lock:self.capture_errors.append('Pacote: '+type(ex).__name__+': '+str(ex)[:100])
        while not self.stop_event.is_set():
            sockets=[]
            try:
                ifaces=[i for i in get_working_ifaces() if 'loopback' not in str(i).lower()]
                # Open each interface independently. One dead/VPN adapter must
                # not stop all capture, and sockets stay open BETWEEN polls.
                for iface in ifaces:
                    if self.stop_event.is_set():break
                    try:sockets.append(conf.L2listen(iface=iface,filter='udp port 5056'))
                    except Exception as ex:
                        with self.lock:self.capture_errors.append('Interface não aberta: '+str(ex)[:120])
                with self.lock:self.capture_interfaces=len(sockets)
                if not sockets:raise RuntimeError('Nenhuma interface de captura disponível; verifique Npcap.')
                with self.lock:self.status=f'Escutando UDP 5056 • {len(sockets)} interfaces ativas'
                last_count=self.packets;idle_since=time.monotonic()
                while not self.stop_event.is_set():
                    # Scapy does not close caller-supplied opened_socket objects.
                    # A short, bounded poll now has no socket reopen/50 ms gap.
                    sniff(opened_socket=sockets,store=False,prn=packet,timeout=1)
                    now=time.monotonic()
                    if self.packets!=last_count:last_count=self.packets;idle_since=now
                    elif now-idle_since>=45:break   # refresh adapters after idle/VPN change
            except Exception as ex:
                with self.lock:
                    self.status='Captura indisponível; nova tentativa automática: '+str(ex)[:125]
                    self.capture_errors.append(str(ex)[:130])
                self.stop_event.wait(3)
            finally:
                for sock in sockets:
                    try:sock.close()
                    except Exception:pass
                with self.lock:self.capture_interfaces=0
        with self.lock:self.status='Captura parada'


def provider_http(name,url,params):
    while True:
        check_cancel()
        with _PROVIDER_LOCK:
            now=time.monotonic();q=_PROVIDER_TIMES[name]
            while q and now-q[0]>=60:q.popleft()
            delay=max(0,_PROVIDER_BLOCK.get(name,0)-now)
            if delay:raise RuntimeError('Serviço em pausa após limite ou erro; tente em outra atualização.')
            if len(q)<PROVIDER_LIMITS[name]:q.append(now);break
            delay=60-(now-q[0])+.05
        wait_cancel(min(delay,1))
    if not hasattr(_HTTP_LOCAL,'session'):
        _HTTP_LOCAL.session=requests.Session();_HTTP_LOCAL.session.headers['Accept-Encoding']='gzip, deflate'
    r=_HTTP_LOCAL.session.get(url,params=params,timeout=(5,15))
    if r.status_code==429:
        try:delay=max(60,float(r.headers.get('Retry-After','60')))
        except ValueError:delay=60
        with _PROVIDER_LOCK:_PROVIDER_BLOCK[name]=time.monotonic()+delay
        raise RuntimeError('Limite da fonte (429); consultas interrompidas.')
    r.raise_for_status();return r.json()

def provider_request(name,region,ids,cities,endpoint='prices'):
    items=','.join(ids)
    if name=='AlbionKit':
        if endpoint=='history':return 'https://api.albionkit.com/v1/market/history',{'items':items,'region':region,'timeScale':24}
        return 'https://api.albionkit.com/v1/market/prices',{'items':items,'region':region,'locations':','.join(cities),'quality':1}
    if name=='Albion Intel':
        return 'https://api.albionintel.com/api/v1/markets/prices',{'region':region,'items':items,'locations':','.join(k for k,v in MARKET_CITY_IDS.items() if v in cities)}
    if name=='OpenAlbion':
        if len(ids)!=1:raise ValueError('OpenAlbion: um item por consulta')
        reg={'west':'americas','east':'asia','europe':'europe'}[region]
        return f'https://api.openalbion.com/api/weaponry/aod/{reg}/item/{quote(ids[0],safe="@_")}/price',{'locations':','.join(cities),'qualities':1}
    raise ValueError('Fonte desconhecida')

def provider_identity(row):
    uid=row.get('item_id');city=row.get('city',row.get('location',row.get('location_id')))
    if not isinstance(uid,str) or not isinstance(city,(str,int)):return None,None
    city=MARKET_CITY_IDS.get(str(city),str(city))
    if 'location_id' in row and MARKET_CITY_IDS.get(str(row['location_id'])) not in (None,city):return None,None
    if 'enchantment' in row:
        enc=str(row['enchantment'])
        if enc not in ('0','1','2','3','4'):return None,None
        if enchant_level(uid) and enchant_level(uid)!=int(enc):return None,None
        if int(enc):uid=market_id(uid,int(enc))
    return uid,city

def provider_rows(payload,name,ids,cities,region,endpoint='prices'):
    # Only explicit price fields, item id, city and quality are accepted.
    # Do not infer sides from generic 'price' or assign retrieval time as observation time.
    if isinstance(payload,dict):
        if payload.get('region') is not None and payload['region'] not in (region,{'west':'americas','east':'asia','europe':'europe'}[region]):raise ValueError('Região divergente')
        payload=payload.get('data',payload.get('prices',payload.get('history')))
    if not isinstance(payload,list):raise ValueError('Formato não documentado/compatível; resposta descartada')
    out=[];ids=set(ids);cities=set(cities)
    for row in payload:
        if not isinstance(row,dict):continue
        if row.get('region') is not None and row['region'] not in (region,{'west':'americas','east':'asia','europe':'europe'}[region]):continue
        uid,city=provider_identity(row)
        if uid not in ids or city not in cities or str(row.get('quality'))!='1':continue
        if endpoint=='history':
            pts=[]
            for pt in row.get('data',[]) if isinstance(row.get('data'),list) else []:
                if isinstance(pt,dict) and quote_timestamp(pt.get('timestamp')) is not None and positive_number(pt.get('avg_price')) and positive_number(pt.get('item_count')):pts.append({k:pt[k] for k in ('timestamp','avg_price','item_count')})
            if pts:out.append(dict(item_id=uid,location=city,quality=1,data=pts,_source=name))
            continue
        e=dict(item_id=uid,city=city,quality=1,_source=name)
        for field in ('sell_price_min','buy_price_max'):
            val=row.get(field);price=positive_number(val) if not isinstance(val,bool) else 0;stamp=row.get(field+'_date')
            if not price or (stamp not in (None,'') and quote_timestamp(stamp) is None):continue
            e[field]=price;e[field+'_date']=stamp or None
        if 'sell_price_min' in e or 'buy_price_max' in e:out.append(e)
    if payload and not out:
        # A known row with zero prices is valid; an unknown schema is not silently interpreted.
        if not any(isinstance(r,dict) and provider_identity(r)[0] in ids and str(r.get('quality'))=='1' and provider_identity(r)[1] in cities and (('data' in r) if endpoint=='history' else ('sell_price_min' in r or 'buy_price_max' in r)) for r in payload):raise ValueError('Nenhum registro com ID/cidade/qualidade e campos reconhecidos')
    return out

def supplementary_source(cfg,name,ids,cities,endpoint='prices'):
    # Cache per exact provider/region/city-set. Negative cache and rotation keep
    # fallback requests bounded; do not hammer another AODP proxy after a 429.
    ids=sorted(set(ids));cities=sorted(cities);scope=json.dumps(['multi_v1',name,endpoint,cfg['servidor'],cities,1])
    cached=cache_read(scope,ids,24*3600,'supplement',cfg) # cached observations retain original timestamps
    # Positive responses expire after five hours; empty responses rotate after 24h.
    output=[r for rows in cached.values() for r in rows];miss=[u for u in ids if u not in cached]
    if endpoint=='prices' and cfg.get('_fresh_supplement'):
        miss += [u for u in ids if u in cached] # prioritize not-yet-queried IDs; then revisit old/empty responses
    budget=20 if name=='OpenAlbion' else 3 if endpoint=='history' else 30
    batches=list(batches_for(miss,1 if name=='OpenAlbion' else 50))[:budget]
    errors=[];successful=0
    for b in batches:
        check_cancel()
        try:
            url,params=provider_request(name,cfg['servidor'],b,cities,endpoint)
            raw=provider_http(name,url,params);rows=provider_rows(raw,name,b,cities,cfg['servidor'],endpoint)
            cache_write(scope,b,rows);output.extend(rows);successful+=1
        except UpdateCancelled:raise
        except Exception as exc:
            errors.append(f'{name} ({endpoint}): {str(exc)[:220]}');break
    return output,errors,f'{name}/{endpoint}: {successful}/{len(batches)} requisições, {len(cached)} IDs do cache, {len(output)} registros; {max(0,len(miss)-sum(len(b) for b in batches[:successful]))} IDs pendentes'

def book_gap_quotes(payload,ids,cities,fresh,hours):
    """Recover observed prices, not inferred prices or guaranteed stock.
    Keep the observation's own timestamp, and never replace a fresh price side.
    """
    ids=set(ids);cities=set(cities);out=[]
    for row in payload:
        if not isinstance(row,dict) or row.get('item_id') not in ids or row.get('city') not in cities or str(row.get('quality'))!='1':continue
        uid,city=row['item_id'],row['city'];e=dict(item_id=uid,city=city,quality=1,_source='AODP — livro de ofertas')
        for side,field in (('sell','sell_price_min'),('buy','buy_price_max')):
            if field in fresh.get((uid,city),set()) or (city=='Black Market' and side=='sell'):continue
            levels=row.get(side)
            if not isinstance(levels,list):continue
            valid=[]
            for level in levels:
                if not isinstance(level,dict):continue
                price=positive_number(level.get('price'));amount=positive_number(level.get('amount'));stamp=level.get('updated_at');ts=quote_timestamp(stamp)
                if price and amount>=1 and ts is not None:valid.append((price,ts,stamp))
            if not valid:continue
            current=[x for x in valid if recent(x[2],hours)]
            # No stale level is treated as available; for old records, prefer most recent observation.
            if current:
                price,_,stamp=min(current,key=lambda x:(x[0],-x[1])) if side=='sell' else max(current,key=lambda x:(x[0],x[1]))
            else:price,_,stamp=max(valid,key=lambda x:(x[1],-x[0] if side=='sell' else x[0]))
            e[field]=price;e[field+'_date']=stamp
        if len(e)>4:out.append(e)
    return out


def recover_book_gaps(cfg,ids,cities,fresh,progress):
    # Bounded incremental fallback. Share the normal orderbook cache and rate limiter.
    base=f"https://{cfg['servidor']}.albion-online-data.com/api/v2/stats"
    scope=json.dumps([base,'orderbook',','.join(cities),1,{}],sort_keys=True)
    # Separate short-lived attempt marker makes repeated runs rotate through missing IDs.
    attempt_scope=json.dumps([scope,'gap_v512'])
    ids=sorted(set(ids));cached=cache_read(scope,ids,CACHE_TTL['orderbook'],'orderbook',cfg)
    attempted=cache_read(attempt_scope,ids,5*3600,'history_extended',cfg)
    output=[r for rows in cached.values() for r in rows];notes=[];n=0
    pending=[u for u in ids if u not in cached and u not in attempted]
    if cfg.get('_fresh_books'):pending += [u for u in ids if u not in pending]
    for b in list(batches_for(pending,20))[:3]:
        try:
            check_cancel();path=','.join(quote(u,safe='@_') for u in b)
            payload=http_json(f'{base}/orderbook/{path}.json',{'locations':','.join(cities),'qualities':1})
            cache_write(scope,b,payload);cache_write(attempt_scope,b,[]);output.extend(payload);n+=len(b)
        except UpdateCancelled:raise
        except Exception as ex:notes.append('AODP livro complementar: '+str(ex)[:180]);break
    return book_gap_quotes(output,ids,cities,fresh,cfg['idade_max_horas']),notes,f'AODP livro complementar: {n} IDs consultados, {len(cached)} do cache.'


def supplement_market(cfg,ids,data,progress):
    cities=sorted(set(cfg['cidades_compra']+cfg['cidades_venda']));ids=set(ids)
    # Search only gaps in the primary response, including partial city/side coverage.
    # Black Market is a buy-order market; don't request a nonexistent sell side.
    fresh={};observed=set();hist_keys=set()
    for r in data.get('prices',[]):
        uid=r.get('item_id');city=r.get('city')
        if uid not in ids or city not in cities or str(r.get('quality'))!='1':continue
        for field in ('sell_price_min','buy_price_max'):
            if positive_number(r.get(field)) and quote_timestamp(r.get(field+'_date')) is not None:
                observed.add((uid,city));
                if recent(r.get(field+'_date'),cfg['idade_max_horas']):fresh.setdefault((uid,city),set()).add(field)
    for r in data.get('history',[]):
        if r.get('item_id') not in ids or r.get('location') not in cities or str(r.get('quality'))!='1':continue
        if any(isinstance(pt,dict) and quote_timestamp(pt.get('timestamp')) is not None and positive_number(pt.get('avg_price')) and positive_number(pt.get('item_count')) for pt in r.get('data',[])):hist_keys.add((r['item_id'],r['location']))
    gaps={u for u in ids if any(not ({'buy_price_max'} if c=='Black Market' else {'sell_price_min','buy_price_max'})<=fresh.get((u,c),set()) for c in cities)}
    if not gaps:
        cfg['_source_report']=['AODP: todas as combinações solicitadas têm cotações recentes; nenhuma lacuna para consultar.']
        return {'prices':[],'history':[]},[]
    jobs=[(n,gaps,'prices') for n in PROVIDERS]
    # AlbionKit history's documented timeScale=24. Only AODP-compatible daily
    # observations accepted; historical data never become an active quote.
    hgaps={u for u in gaps if any((u,c) not in hist_keys and (u,c) not in observed for c in cities)}
    # History endpoint has no published response schema: leave volume solely with
    # primary AODP to avoid silently changing liquidity calculations.
    out={'prices':[],'history':[]};warnings=[];reports=[];progress(f'APIs complementares: {len(gaps)} IDs com lacunas; consultando fontes em paralelo...')
    with ThreadPoolExecutor(max_workers=3) as pool:
        fs={pool.submit(supplementary_source,cfg,n,g,cities,ep):(n,ep) for n,g,ep in jobs}
        # deterministic order for tie-breaking, no matter which network returns first
        done={}
        for fut in as_completed(fs):
            n,ep=fs[fut];check_cancel()
            try:rows,w,status=fut.result();done[n]=(rows,w);reports.append(status);progress('Consultas complementares: '+str(len(done))+'/'+str(len(jobs)))
            except UpdateCancelled:raise
            except Exception as ex:done[n]=([], [f'{n}: {ex}']);reports.append(f'{n}: falha na consulta')
        for n in PROVIDERS:
            rows,w=done.get(n,([],[]));out['prices'].extend(rows);warnings.extend(w)
    # Complementary historical observations are informative only; never aggregate
    # their volume with AODP's daily history. Only exact identity/schema accepted.
    if hgaps:
        try:
            hr,hw,hs=supplementary_source(cfg,'AlbionKit',hgaps,cities,'history')
            out['history'].extend({**r,'_display_only':True} for r in hr if isinstance(r,dict) and isinstance(r.get('data'),list))
            reports.append(hs);warnings.extend(hw)
        except UpdateCancelled:raise
        except Exception as ex:warnings.append('AlbionKit (history): '+str(ex)[:180])
    for r in out['prices']:
        for field in ('sell_price_min','buy_price_max'):
            if positive_number(r.get(field)) and recent(r.get(field+'_date'),cfg['idade_max_horas']):fresh.setdefault((r['item_id'],r['city']),set()).add(field)
    remaining={u for u in gaps if any(not ({'buy_price_max'} if c=='Black Market' else {'sell_price_min','buy_price_max'})<=fresh.get((u,c),set()) for c in cities)}
    if remaining:
        progress('Recuperando cotações nas ofertas disponíveis...')
        try:
            br,bw,bs=recover_book_gaps(cfg,remaining,cities,fresh,progress);out['prices'].extend(br);warnings.extend(bw);reports.append(bs)
        except UpdateCancelled:raise
        except Exception as ex:warnings.append('AODP livro complementar: '+str(ex)[:180])
    for r in out['history']:
        if any(isinstance(pt,dict) and quote_timestamp(pt.get('timestamp')) is not None and positive_number(pt.get('avg_price')) and positive_number(pt.get('item_count')) for pt in r.get('data',[])):hist_keys.add((r['item_id'],r['location']))
    # Wider AODP historical search only for items without ANY observed quote/history
    # in a selected city. Limit per update and use cache; never sum duplicate days.
    # Keep the 7-day volume window in market() unchanged.
    for r in out['prices']:
        if any(positive_number(r.get(k)) and quote_timestamp(r.get(k+'_date')) is not None for k in ('sell_price_min','buy_price_max')):observed.add((r['item_id'],r['city']))
    long_ids={u for u in hgaps if any((u,c) not in observed and (u,c) not in hist_keys for c in cities)}
    if long_ids:
        # A separate scope avoids overwriting the 7-day cache. Rotate with cached IDs.
        base=f"https://{cfg['servidor']}.albion-online-data.com/api/v2/stats";extra={'time-scale':24,'date':(datetime.now(timezone.utc)-timedelta(days=90)).strftime('%Y-%m-%d')}
        # A stable weekly anchor helps avoid repeatedly requesting the same IDs.
        anchor=datetime.now(timezone.utc).date();anchor-=timedelta(days=anchor.weekday()+90);extra['date']=anchor.isoformat()
        scope=json.dumps([base,'history',','.join(cities),1,extra],sort_keys=True)
        cached=cache_read(scope,sorted(long_ids),7*86400,'history_extended',cfg)
        out['history'].extend({**r,'_display_only':True} for rs in cached.values() for r in rs)
        pending=[u for u in sorted(long_ids) if u not in cached]
        for b in list(batches_for(pending,20))[:5]:
            try:
                check_cancel();path=','.join(quote(u,safe='@_') for u in b)
                payload=http_json(f'{base}/history/{path}.json',{'locations':','.join(cities),'qualities':1,**extra})
                cache_write(scope,b,payload);out['history'].extend({**r,'_display_only':True} for r in payload)
            except UpdateCancelled:raise
            except Exception as ex:warnings.append('AODP histórico ampliado: '+str(ex)[:180]);break
        progress(f'Histórico ampliado: {len(out["history"])} registros para lacunas (até ~90 dias; sem garantia de retenção).')
    cfg['_source_report']=sorted(reports)+warnings
    return out,warnings


def market(cfg,ids,progress,primary_preview=None):
    ids=set(ids);cfg['_source_report']=[]
    data,warnings=cached_payloads(cfg,{'prices':ids,'history':ids},progress)
    if cfg.get('_multi_api',False):
        if primary_preview is not None and (data['prices'] or data['history']):
            try:early=market_from_payload(cfg,ids,data,list(warnings))
            except RuntimeError:early=None
            if early is not None:primary_preview(*early)
        try:
            more,notes=supplement_market(cfg,ids,data,progress)
            data['prices'].extend(more['prices']);data['history'].extend(more['history'])
            cfg['_source_report']=list(dict.fromkeys(cfg.get('_source_report',[])+notes))
        except UpdateCancelled:raise
        except Exception as ex:
            cfg['_source_report'].append('Consulta complementar interrompida: '+str(ex)[:220])
        # Falhas complementares não são alertas modais nem invalidam AODP/cache.
    result=market_from_payload(cfg,ids,data,warnings)
    selected=result[0];real_ids={u for (u,c),p in selected.items() if p.get('display_quotes')};fresh_ids={u for (u,c),p in selected.items() if any(p.get(k,0)>0 for k in ('sell_price_min','buy_price_max'))};counts={}
    for p in selected.values():
        for obs in p.get('display_quotes',{}).values():
            src=obs.get('source','Origem não registrada');counts[src]=counts.get(src,0)+1
    primary_recent=sum(1 for e in data['prices'] if e.get('_source','AODP')=='AODP' and str(e.get('quality'))=='1' and any(positive_number(e.get(f)) and recent(e.get(f+'_date'),.25) for f in ('sell_price_min','buy_price_max')))
    cfg['_source_report']=[f'AODP: {primary_recent} registros recebidos com observação de até 15 minutos (não é quantidade de IDs únicos).', 'Captura AMA: registros locais separados das fontes externas. Revenda nas cinco qualidades; fabricação na qualidade normal.', f'IDs consultados (inclui insumos): {len(ids)}',f'IDs com registro real em algum mercado selecionado: {len(real_ids)}',f'IDs com preço recente em algum mercado selecionado: {len(fresh_ids)}',f'IDs sem registro: {len(ids)-len(real_ids)}','Registros selecionados por origem:']+[f'{k}: {v}' for k,v in sorted(counts.items())]+['','Consultas complementares:']+cfg.get('_source_report',[])
    return result

def market_from_payload(cfg,ids,data,warnings):
    prices={};vols={};history={};quotes={};sources={};archived_sources={}
    allowed=set(cfg['cidades_compra']+cfg['cidades_venda'])
    def keep_quote(key,field,value,stamp,source='AODP'):
        if not value:return
        if stamp in ('','0001-01-01T00:00:00'):stamp=None
        if stamp is not None and quote_timestamp(stamp) is None:return
        k=key+(field,);old=quotes.get(k);ts=quote_timestamp(stamp)
        rank=(ts if ts is not None else -math.inf,value if field=='sell_price_min' else -value)
        if old:
            ots=quote_timestamp(old[1]);oldrank=(ots if ots is not None else -math.inf,old[0] if field=='sell_price_min' else -old[0])
            if rank<=oldrank:return
        quotes[k]=(value,stamp);sources[k]=source
    for e in data['prices']:
        if e.get('item_id') not in ids or str(e.get('quality'))!='1' or e.get('city') not in allowed:continue
        key=(e['item_id'],e['city']);p=prices.setdefault(key,{})
        for field in ('sell_price_min','buy_price_max'):
            raw=positive_number(e.get(field,0));stamp=e.get(field+'_date')
            keep_quote(key,field,raw,stamp,e.get('_source','AODP'))
    hist_groups={}
    for e in data['history']:
        if e.get('item_id') not in ids or str(e.get('quality'))!='1' or e.get('location') not in allowed:continue
        key=e['item_id'],e['location']
        if e.get('_display_only'):
            for pt in e.get('data',[]):
                if isinstance(pt,dict) and positive_number(pt.get('item_count')) and positive_number(pt.get('avg_price')) and quote_timestamp(pt.get('timestamp')) is not None:
                    keep_quote(key,'history',positive_number(pt['avg_price']),pt['timestamp'],e.get('_source','AODP — histórico ampliado'))
            continue
        bucket=hist_groups.setdefault(key,{})
        for pt in e.get('data',[]):
            if not isinstance(pt,dict):continue
            ts=quote_timestamp(pt.get('timestamp'))
            if ts is None:continue
            day=int(ts//86400);rank=(ts,positive_number(pt.get('item_count')),positive_number(pt.get('avg_price')))
            if not rank[1] or not rank[2]:continue
            if day not in bucket or rank>bucket[day][0]:bucket[day]=(rank,{**pt,'_source':e.get('_source','AODP')})
    for key,bucket in hist_groups.items():
        e={'data':[v[1] for v in bucket.values()]}
        observed=[p for p in e.get('data',[]) if positive_number(p.get('item_count')) and positive_number(p.get('avg_price')) and quote_timestamp(p.get('timestamp')) is not None]
        if observed:
            last=max(observed,key=lambda p:quote_timestamp(p['timestamp']))
            keep_quote(key,'history',positive_number(last['avg_price']),last['timestamp'],last.get('_source','AODP'))
        flow=dm.profile(bucket)
        if flow:
            prices.setdefault(key,{})['flow']=flow
            vols[key]=flow['avg']
            history[key]=flow['median']
    archived=archive_quotes(cfg,ids,quotes,sources,archived_sources)
    # Preserva preços antigos para exibição, nunca para cálculo de lucro ou estoque.
    for (uid,city,field),(value,stamp) in {**quotes,**archived}.items():
        p=prices.setdefault((uid,city),{})
        p.setdefault('display_quotes',{})[field]={'price':value,'stamp':stamp,'source':archived_sources.get((uid,city,field),sources.get((uid,city,field),'Arquivo local'))}
        if field!='history':
            p[field]=value if recent(stamp,cfg['idade_max_horas']) else 0
            p[field+'_date']=stamp
    local=local_price_records(cfg,ids)
    for (uid,city,q,field),obs in local.items():
        if q!=1:continue
        p=prices.setdefault((uid,city),{});p.setdefault('local_quotes',{})[field]=obs
        display=p.setdefault('display_quotes',{});old=display.get(field,{})
        p.setdefault('external_quotes',{})[field]=old
        if (quote_timestamp(obs['stamp']) or 0)>(quote_timestamp(old.get('stamp')) or 0) and (obs['active'] or not old):
            display[field]=obs
            p[field]=obs['price'] if obs['active'] and recent(obs['stamp'],cfg['idade_max_horas']) else 0
            p[field+'_date']=obs['stamp']
    validate_prices(prices,history)
    if cfg.get('_all_qualities'):
        save_quality_prices(cfg,ids,data['prices'])
    attach_quality_prices(cfg,prices,ids,data.get('history',[]),local_snapshot=local)
    if not prices and warnings:raise RuntimeError('Nenhuma cotação recebida: '+warnings[0])
    return prices,vols,warnings



def attach_quality_prices(cfg,prices,ids,history_rows=None,local_snapshot=None):
    allowed=set(cfg['cidades_compra']+cfg['cidades_venda']);ids=set(ids);byq={q:{} for q in range(2,6)};refs_history={};groups={}
    if not ids:return
    # Preserve history/volume during local refresh, without refreshing its date.
    all_cities=allowed|set(CITIES)
    existing=prices.items() if len(ids)*len(all_cities)>=len(prices) else (((u,c),prices.get((u,c),{})) for u in ids for c in all_cities)
    for k,p in existing:
        if k[0] not in ids:continue
        for q,v in p.get('quality_quotes',{}).items():
            q=int(q)
            if q not in byq:continue
            copyv=dict(v);copyv['display_quotes']=dict(v.get('display_quotes',{}));byq[q][k]=copyv
            if v.get('reference') and v.get('reference_source')=='Histórico local (7 dias)':refs_history[q,k]=v['reference']
    for u,c,q,f,value,stamp,src in quality_records(cfg,ids=ids):
        if u not in ids or c not in allowed or q not in byq:continue
        entry=byq[q].setdefault((u,c),{});display=entry.setdefault('display_quotes',{})
        old=display.get(f,{})
        if not old or (quote_timestamp(stamp) or 0)>(quote_timestamp(old.get('stamp')) or 0) or str(old.get('source','')).startswith(LOCAL_SOURCE):
            display[f]=dict(price=value,stamp=stamp,source=src)
    for (u,c,q,f),obs in (local_price_records(cfg,ids) if local_snapshot is None else local_snapshot).items():
        if q not in byq:continue
        entry=byq[q].setdefault((u,c),{});display=entry.setdefault('display_quotes',{});old=display.get(f,{})
        if not old or ((quote_timestamp(obs['stamp']) or 0)>(quote_timestamp(old.get('stamp')) or 0) and obs.get('active')) or str(old.get('source','')).startswith(LOCAL_SOURCE):display[f]=obs
    for e in history_rows or []:
        try:q=int(e['quality']);k=e['item_id'],e['location']
        except (KeyError,ValueError,TypeError):continue
        if q not in byq or k[0] not in ids or k[1] not in allowed:continue
        if e.get('_display_only'):continue
        bucket=groups.setdefault((q,k),{})
        for pt in e.get('data',[]):
            if not isinstance(pt,dict):continue
            ts=quote_timestamp(pt.get('timestamp'));n=positive_number(pt.get('item_count'));v=positive_number(pt.get('avg_price'))
            if ts is None or not n or not v:continue
            day=int(ts//86400);rank=(ts,n,v)
            if day not in bucket or rank>bucket[day][0]:bucket[day]=(rank,pt)
    saved_history=[]
    for (q,k),bucket in groups.items():
        if not bucket:continue
        entry=byq[q].setdefault(k,{});last=max(bucket.values(),key=lambda x:x[0])[1]
        obs=dict(price=positive_number(last['avg_price']),stamp=last['timestamp'],source='AODP — histórico');display=entry.setdefault('display_quotes',{})
        if (quote_timestamp(obs['stamp']) or 0)>=(quote_timestamp(display.get('history',{}).get('stamp')) or 0):display['history']=obs
        saved_history.append((cfg['servidor'],k[0],k[1],q,'history',obs['price'],obs['stamp'],quote_timestamp(obs['stamp']),obs['source']))
        flow=dm.profile(bucket)
        if flow:
            entry['flow']=flow
            entry['volume']=flow['avg']
            refs_history[q,k]=flow['median']
    if saved_history:
        with db_session() as db:
            for offset in range(0,len(saved_history),3000):
                chunk=saved_history[offset:offset+3000]
                with _CACHE_LOCK,db:
                    hist.prices(db,((a,b,c,q,k,p,t,z) for a,b,c,q,k,p,stamp,t,z in chunk))
                    db.executemany('INSERT INTO ama_quality_quotes VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(server,uid,city,quality,field) DO UPDATE SET price=excluded.price,stamp=excluded.stamp,ts=excluded.ts,source=excluded.source WHERE excluded.ts>ama_quality_quotes.ts',chunk)
    for q,entries in byq.items():
        for k,entry in entries.items():
            for f in LOCAL_FIELDS:
                obs=entry.get('display_quotes',{}).get(f,{})
                entry[f]=obs.get('price',0) if obs.get('active',True) and (not obs.get('expiry') or obs['expiry']>time.time()) and recent(obs.get('stamp'),cfg['idade_max_horas']) else 0
                entry[f+'_date']=obs.get('stamp')
        validate_prices(entries,{k:v for (n,k),v in refs_history.items() if n==q})
        for k,entry in entries.items():
            p=prices.setdefault(k,{})
            p['quality_quotes']={**p.get('quality_quotes',{}),str(q):entry}

# Quarantine extreme observations without modifying prices or historical records.
# Same item ID (including enchantment), quality and regular-market family only.
CRITICAL_PRICE_FACTOR = 10.0

def price_ratio(a,b):
    a=positive_number(a);b=positive_number(b)
    return max(a/b,b/a) if a and b else 0

def market_consensus(values):
    """Strict majority within a 3x band, at least two different cities."""
    vs=sorted(v for v in (positive_number(v) for v in values) if v)
    if len(vs)<2:return 0
    best=[];left=0
    for right,v in enumerate(vs):
        while v>vs[left]*PRICE_FACTOR:left+=1
        if right-left+1>len(best):best=vs[left:right+1]
    return median(best) if len(best)>=2 and len(best)*2>len(vs) else 0

class PriceGuard:
    """Read-only triage; quote/book paths use the same references. No invented prices."""
    def __init__(self,prices,items=None,cities=CITIES):
        self.entries=prices;self.groups={}
        self._reasons={}
        it=prices.items() if items is None else (((u,c),prices.get((u,c),{})) for u in items for c in cities)
        for (u,c),p in it:
            if p and c!='Black Market':self.groups.setdefault(u,{})[c]=p
        self.context={}
        for u,entries in self.groups.items():
            hist=[p.get('reference') for p in entries.values() if p.get('reference_source','Histórico local (7 dias)')=='Histórico local (7 dias)']
            historic=market_consensus(hist)
            fields={f:[positive_number(p.get(f)) for p in entries.values() if positive_number(p.get(f))] for f in LOCAL_FIELDS}
            combined=[positive_number(p.get('sell_price_min')) or positive_number(p.get('buy_price_max')) for p in entries.values()]
            combined=[v for v in combined if v]
            self.context[u]=(historic,{f:market_consensus(v) for f,v in fields.items()},market_consensus(combined),fields,combined)
    def reason(self,u,c,f,value,book=False):
        value=positive_number(value)
        key=u,c,f,value,book
        if key not in self._reasons:
            if len(self._reasons)>=65536:self._reasons.clear()
            self._reasons[key]=self._reason(u,c,f,value,book)
        return self._reasons[key]
    def _reason(self,u,c,f,value,book=False):
        if not value:return ''
        p=self.entries.get((u,c),{});source=p.get('reference_source','Histórico local (7 dias)')
        local=positive_number(p.get('reference')) if source=='Histórico local (7 dias)' else 0
        if local and price_ratio(value,local)>=CRITICAL_PRICE_FACTOR:
            return f'Preço excluído: {money(value,2)} vs {money(local,2)} ({source}; {price_ratio(value,local):.1f}x)'
        if c!='Black Market':
            hist,market,combined,fields,allvalues=self.context.get(u,(0,{},0,{},[]))
            for ref,label in ((hist,'consenso histórico regional'),(market.get(f,0),'consenso regional do mesmo tipo de oferta'),(combined,'consenso regional de cotações')):
                if ref and price_ratio(value,ref)>=CRITICAL_PRICE_FACTOR:
                    return f'Preço excluído: {money(value,2)} vs {money(ref,2)} ({label}; {price_ratio(value,ref):.1f}x)'
            # With no reliable anchor, a 10x split cannot identify the correct side.
            # Quarantine the conflicting observations instead of choosing a value by guess.
            if not (local or hist or market.get(f,0) or combined):
                comparison=fields.get(f,[]) or allvalues
                if any(price_ratio(value,v)>=CRITICAL_PRICE_FACTOR for v in comparison) or any(price_ratio(value,v)>=CRITICAL_PRICE_FACTOR for v in allvalues):
                    return 'Preço excluído: diferença extrema entre mercados, sem referência ou consenso suficiente.'
        if book:
            current=positive_number(p.get(f))
            # A new extreme book level may not bypass the initial quote filter.
            if current and not self.reason(u,c,f,current) and price_ratio(value,current)>=CRITICAL_PRICE_FACTOR:
                return f'Preço excluído: faixa de oferta {money(value,2)} diverge da cotação {money(current,2)} em {price_ratio(value,current):.1f}x.'
        return ''

def result_label(r):
    status=r.get('status','Sem dados')
    if status in ('Sem liquidez','Lote inviável'):return 'Inviável'
    if status=='Sem dados':return 'Sem dados'
    if r.get('op')=='Cotação' or status not in ('Lucro','Prejuízo'):return 'Só cotação'
    p=r.get('profit')
    if p is None:return 'Só cotação'
    if abs(p)<1e-9:return 'Sem margem'
    return 'Lucro' if p>0 else 'Prejuízo'


def affected_products(recipes,changed):
    reverse={}
    for uid,rs in recipes.items():
        for r in rs:
            for mat in set(r.get('mats',{}))|set(r.get('fixed',{})):
                reverse.setdefault(mat,set()).add(uid)
    affected=set(changed);todo=list(changed)
    while todo:
        for uid in reverse.get(todo.pop(),()):
            if uid not in affected:affected.add(uid);todo.append(uid)
    return affected.intersection(recipes)


def live_merge(cfg,previous,changed,check_expiry=True):
    # Só os registros efetivamente observados são usados. Não renova histórico,
    # não busca API e não promove uma página parcial a livro de ofertas.
    changed=set(changed);touch=set(changed)
    if check_expiry:
        for (uid,city),p in previous.items():
            for f in LOCAL_FIELDS:
                if p.get(f) and not recent(p.get(f+'_date'),cfg['idade_max_horas']):touch.add(uid)
                obs=p.get('display_quotes',{}).get(f,{})
                if p.get(f) and obs.get('expiry') is not None and obs['expiry']<=time.time():touch.add(uid)
        for (uid,city),p in previous.items():
            if any(v.get(f) and (not recent(v.get(f+'_date'),cfg['idade_max_horas']) or (v.get('display_quotes',{}).get(f,{}).get('expiry') or math.inf)<=time.time()) for v in p.get('quality_quotes',{}).values() for f in LOCAL_FIELDS):touch.add(uid)
    if not touch:return previous,touch
    prices=dict(previous)
    allowed=set(CITIES)
    local=local_price_records({**cfg,'cidades_compra':CITIES,'cidades_venda':CITIES},touch)
    for uid in touch:
        for city in allowed:
            key=(uid,city);old=previous.get(key,{})
            if not old and not any((uid,city,1,f) in local for f in LOCAL_FIELDS):continue
            p=dict(old);display=dict(old.get('display_quotes',{}));external=dict(old.get('external_quotes',{}));loc=dict(old.get('local_quotes',{}))
            for f in LOCAL_FIELDS:
                prior=display.get(f,{})
                if prior and not str(prior.get('source','')).startswith(LOCAL_SOURCE):external[f]=prior
                obs=local.get((uid,city,1,f));ext=external.get(f,{})
                if obs:loc[f]=obs
                else:loc.pop(f,None)
                chosen=ext
                if obs and (quote_timestamp(obs['stamp']) or 0)>(quote_timestamp(ext.get('stamp')) or 0) and (obs['active'] or not ext):chosen=obs
                if chosen:
                    display[f]=chosen;p[f+'_date']=chosen.get('stamp');p[f]=chosen['price'] if recent(chosen.get('stamp'),cfg['idade_max_horas']) and chosen.get('active',True) else 0
                else:
                    display.pop(f,None);p[f]=0;p[f+'_date']=None
            p.update(display_quotes=display,external_quotes=external,local_quotes=loc);prices[key]=p
    subset={(uid,c):prices[uid,c] for uid in touch for c in CITIES if (uid,c) in prices}
    refs={k:p['reference'] for k,p in subset.items() if p.get('reference') and p.get('reference_source')=='Histórico local (7 dias)'}
    validate_prices(subset,refs)
    for k in subset:prices[k]=dict(prices[k])
    selected_cities=set(cfg['cidades_compra']+cfg['cidades_venda'])
    attach_quality_prices(cfg,prices,touch,local_snapshot={k:v for k,v in local.items() if k[1] in selected_cities})
    return prices,touch


def chest_quote_snapshot(cfg,ids):
    """Batch the same SQLite lookups used by city_comparison for one chest refresh.
    The snapshot is short-lived and never shared between refreshes or servers.
    """
    ids=set(ids)
    if not ids:return {}
    allcfg={**cfg,'cidades_compra':CITIES,'cidades_venda':CITIES}
    sources={};archived=archive_quotes(allcfg,ids,{},found_sources=sources)
    snapshot={u:({}, {}, [], {}) for u in ids}
    for k,v in archived.items():
        if k[0] in snapshot:
            snapshot[k[0]][0][k]=v
            snapshot[k[0]][1][k]=sources.get(k,'Arquivo local')
    for row in quality_records(cfg,ids=ids):
        if row[0] in snapshot:snapshot[row[0]][2].append(row)
    for k,v in local_price_records(allcfg,ids).items():
        if k[0] in snapshot:snapshot[k[0]][3][k]=v
    return snapshot


def city_comparison(cfg,uid,quality,prices,quote_snapshot=None):
    # Consulta apenas SQLite e a última análise. Todos os mercados são exibidos,
    # mesmo aqueles excluídos da estratégia. Nunca mistura qualidade ou cidade.
    allcfg={**cfg,'cidades_compra':CITIES,'cidades_venda':CITIES}
    if quote_snapshot is None:
        archived_sources={};archived=archive_quotes(allcfg,{uid},{},found_sources=archived_sources) if quality==1 else {}
        qrows=quality_records(cfg,uid)
        cached_local=None
    else:
        archived,archived_sources,qrows,cached_local=quote_snapshot.get(uid,({}, {}, [], {}))
    ext={}
    def add(city,field,obs):
        if not positive_number(obs.get('price')):return
        k=(city,field);old=ext.get(k,{})
        if not old or (quote_timestamp(obs.get('stamp')) or 0)>(quote_timestamp(old.get('stamp')) or 0):ext[k]=obs
    for u,c,q,f,v,t,src in qrows:
        if q==quality:add(c,f,dict(price=v,stamp=t,source=src))
    if quality!=1:
        for c in CITIES:
            for f,obs in prices.get((uid,c),{}).get('quality_quotes',{}).get(str(quality),{}).get('display_quotes',{}).items():
                if not str(obs.get('source','')).startswith(LOCAL_SOURCE):add(c,f,obs)
    if quality==1:
        for (u,c,f),(v,t) in archived.items():add(c,f,dict(price=v,stamp=t,source=archived_sources.get((u,c,f),'Arquivo local')))
        for c in CITIES:
            p=prices.get((uid,c),{})
            for f,obs in {**p.get('display_quotes',{}),**p.get('external_quotes',{})}.items():
                if not str(obs.get('source','')).startswith(LOCAL_SOURCE):add(c,f,obs)
    local=local_price_records(allcfg,{uid}) if cached_local is None else cached_local;result={}
    guard=PriceGuard({(uid,c):(prices.get((uid,c),{}) if quality==1 else prices.get((uid,c),{}).get('quality_quotes',{}).get(str(quality),{})) for c in CITIES})
    for c in CITIES:
        result[c]={}
        for f in (*LOCAL_FIELDS,'history'):
            e=ext.get((c,f),{});l=local.get((uid,c,quality,f),{})
            # Observação vencida continua visível, mas identificada; não é oferta garantida.
            chosen=l if l and (not e or (quote_timestamp(l.get('stamp')) or 0)>(quote_timestamp(e.get('stamp')) or 0)) else e
            result[c][f]={'selected':chosen,'local':l,'api':e,'excluded':guard.reason(uid,c,f,chosen.get('price')) if f in LOCAL_FIELDS else ''}
    return result


def money(v,dec=0):
    return '—' if v is None else f'{v:,.{dec}f}'.replace(',','_').replace('.',',').replace('_','.')

@lru_cache(maxsize=1)
def catalog_cached(signature):return _catalog()
def catalog():return catalog_cached(tuple((p.stat().st_mtime_ns,p.stat().st_size) if p.exists() else None for p in (CATALOG,NAMES)))
@lru_cache(maxsize=1)
def names_cached(signature):return _load_names()
def load_names():return names_cached((NAMES.stat().st_mtime_ns,NAMES.stat().st_size) if NAMES.exists() else None)

def pack_snapshot(payload):
    """Mesmo JSON dos bancos anteriores, com memória temporária limitada por bloco."""
    compressor=zlib.compressobj(3)
    chunks=[]
    def send(block):
        part=compressor.compress(block)
        if part:chunks.append(part)
    def encode(value):
        return json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    send(b'{')
    for index,(key,value) in enumerate(payload.items()):
        if index:send(b',')
        send(encode(key)+b':')
        if isinstance(value,list):
            send(b'[')
            for pos in range(0,len(value),256):
                if pos:send(b',')
                send(encode(value[pos:pos+256])[1:-1])
            send(b']')
        else:send(encode(value))
    send(b'}')
    chunks.append(compressor.flush())
    return b''.join(chunks)

def snapshot_write(rows,previous,n,skipped,warnings,names,prices,cfg,volumes=None):
    payload=dict(rows=rows,previous=previous,n=n,skipped=skipped,warnings=warnings,names=names,prices=[[k[0],k[1],v] for k,v in prices.items()],cfg=cfg,volumes=[[u,c,v] for (u,c),v in volumes.items()] if volumes is not None else None,stamp=datetime.now(timezone.utc).isoformat())
    blob=pack_snapshot(payload)
    with _CACHE_LOCK,db_session() as db:db.execute('INSERT OR REPLACE INTO snapshots VALUES (?,?)',('full_v517',blob))

def unpack_snapshot(blob,cancel=None,chunk_size=256*1024):
    """Read the old full_v517 format without allocating its uncompressed JSON.
    Small zlib blocks and per-entry decoding keep the GUI schedulable and
    allow a new update to interrupt a pending startup restore.
    """
    import codecs
    def blocks():
        decompressor=zlib.decompressobj();utf8=codecs.getincrementaldecoder('utf-8')()
        for pos in range(0,len(blob),65536):
            part=blob[pos:pos+65536]
            while part:
                out=decompressor.decompress(part,chunk_size)
                part=decompressor.unconsumed_tail
                if out:yield utf8.decode(out)
        # Drain any buffered bytes even when the final compressed chunk was consumed.
        while True:
            out=decompressor.decompress(b'',chunk_size)
            if not out:break
            yield utf8.decode(out)
        if not decompressor.eof:raise ValueError('Snapshot truncado')
        tail=utf8.decode(decompressor.flush(),final=True)
        if tail:yield tail
    class StopRestore(Exception):pass
    stream=iter(blocks());doc='';pos=0;finished=False;keys={}
    decoder=json.JSONDecoder(object_pairs_hook=lambda pairs:{keys.setdefault(k,k):v for k,v in pairs})
    def fill():
        nonlocal doc,pos,finished
        if cancel is not None and cancel.is_set():raise StopRestore()
        if finished:return False
        # Consumed text can be released at every refill, not kept until the end.
        doc=doc[pos:];pos=0
        try:doc+=next(stream);return True
        except StopIteration:finished=True;return False
    def peek():
        nonlocal pos
        while True:
            while pos<len(doc) and doc[pos] in ' \r\n\t':pos+=1
            if pos<len(doc):return doc[pos]
            if not fill():return ''
    def take(ch):
        nonlocal pos
        if peek()!=ch:raise ValueError('Snapshot inválido')
        pos+=1
    def value():
        nonlocal pos
        peek()
        while True:
            try:
                result,end=decoder.raw_decode(doc,pos)
                # A number at a chunk boundary may be incomplete; retry until
                # the following delimiter is visible.
                if end<len(doc) and doc[end] in ' \r\n\t,]}:':
                    pos=end;return result
                if finished and end==len(doc):
                    pos=end;return result
            except json.JSONDecodeError:
                if finished:raise
            if not fill() and finished:
                result,end=decoder.raw_decode(doc,pos)
                pos=end;return result
    try:
        take('{');data={};first=True
        while peek()!='}':
            if not first:take(',')
            first=False;key=value();take(':')
            if key in ('rows','prices','volumes') and peek()=='[':
                values=[];take('[');last_uid=None;strings={}
                while peek()!=']':
                    if values:take(',')
                    if len(values)%128==0 and cancel is not None and cancel.is_set():return None
                    item=value()
                    if key=='rows' and isinstance(item,dict):
                        uid=item.get('uid')
                        if uid!=last_uid:strings={};last_uid=uid
                        for field in ('detail','validation','rationale'):
                            val=item.get(field)
                            if isinstance(val,str):item[field]=strings.setdefault(val,val)
                    values.append(item)
                take(']');data[key]=values
            elif key=='previous' and peek()=='{':
                previous={};take('{');initial=True
                while peek()!='}':
                    if not initial:take(',')
                    initial=False;k=value();take(':');previous[k]=value()
                take('}');data[key]=previous
            else:data[key]=value()
        take('}')
        if peek():raise ValueError('Snapshot inválido')
        return data
    except StopRestore:return None

def snapshot_read(cancel=None):
    with db_session() as db:row=db.execute("SELECT data FROM snapshots WHERE name='full_v517'").fetchone()
    return unpack_snapshot(row[0],cancel) if row else None

def rrr(cfg,r,city,focus):
    family=production_family(r['cat'])
    special=FAMILIES.get(family,FAMILIES['other'])[2]
    daily=float(cfg['bonus_diario'].get(family,0)) if family in DAILY_FAMILIES else 0
    b=18+(40 if r['ref'] else 15)*(city==special)+59*focus+daily
    return b/(100+b)

def focus_cost(cfg,r):
    # eficiência equivalente da tábua do destino, informada pelo usuário
    return math.ceil(r['focus'] * 0.5**(cfg['eficiencia_foco']/10000))

def exploration_cap(cfg,uid,cat):
    base=int(cfg.get('lote_estimado_max',100))
    factor=5 if raw_resource_type(uid) or refine_type(uid) else 3 if cat in ('food','potions') else 1
    return min(cfg['lote_max'],base*factor)

def quote_risks(cfg,p,field,vol,input_quotes,prices):
    entries=[(p,field)]+[(prices.get((u,v['city']),{}),'sell_price_min') for u,v in input_quotes.items()]
    notes=[]
    if any(not recent(e.get(f+'_date'),6) for e,f in entries):notes.append('Cotação acima de 6h')
    if any(e.get(f+'_state')=='Preço suspeito' or (e.get('reference') and e.get(f) and
            ((f=='sell_price_min' and e[f]<.65*e['reference']) or e[f]>1.5*e['reference'])) for e,f in entries):notes.append('Divergência com histórico — confira no jogo')
    if any(not e.get('reference') for e,f in entries):notes.append('Sem referência histórica para uma ou mais cotações')
    if vol is None:notes.append('Volume desconhecido')
    elif vol<cfg['vendas_min_dia']:notes.append('Volume baixo')
    return notes

def risk_label(row):
    if row.get('status')=='Preço excluído':return 'Preço excluído'
    if not row.get('plan'):return '—'
    notes=row.get('risk_notes',[])
    if any('Divergência' in x for x in notes):return 'Divergência'
    if any('acima de 6h' in x for x in notes):return 'Preço antigo'
    if any('Sem referência' in x for x in notes):return 'Sem histórico'
    if any('Volume' in x for x in notes):return 'Liquidez'
    return '—'

def analyze(cfg,recipes,prices,volumes,progress=lambda s:None,targets=None):
    if targets is not None:
        targets=list(dict.fromkeys(targets))
        if not targets:return []
    if targets is not None and len(targets)<len(recipes)*.75:
        needed=set(targets);pending=list(targets)
        while pending:
            for recipe in recipes.get(pending.pop(),()):
                for mat in set(recipe.get('mats',{}))|set(recipe.get('fixed',{})):
                    if mat not in needed:needed.add(mat);pending.append(mat)
        # Keep every city for every input, including the references needed by
        # PriceGuard. No recipe, quote, quality or destination is discarded.
        if len(needed)<len(recipes)*.75:
            prices={k:v for k,v in prices.items() if k[0] in needed}
    rows=analyze_normal(cfg,recipes,prices,volumes,progress,targets)
    # Qualidades diferentes são ativos distintos: revenda com preço real da
    # mesma qualidade; craft continua normal (não há distribuição comprovada de qualidade).
    wanted=set(recipes if targets is None else targets)
    for q in range(2,6):
        qp={k:v['quality_quotes'][str(q)] for k,v in prices.items() if k[0] in wanted and str(q) in v.get('quality_quotes',{})}
        if not qp:continue
        ids={u for u,c in qp};qr={u:[{**recipes[u][0],'market_only':True}] for u in ids}
        qv={k:v.get('volume') for k,v in qp.items()}
        for r in analyze_normal(cfg,qr,qp,qv,progress):
            r['quality']=q;r['key']+='|Q'+str(q);rows.append(r)
    return rows

def analyze_normal(cfg,recipes,prices,volumes,progress=lambda s:None,targets=None):
    buy={}; display_by_item={}; guard=PriceGuard(prices); blocked_by_item={}
    for (uid,city),p in prices.items():
        if p.get('display_quotes'):display_by_item.setdefault(uid,[]).append((city,p))
        v=p.get('sell_price_min',0)
        for field in LOCAL_FIELDS:
            reason=guard.reason(uid,city,field,p.get(field,0))
            if reason:blocked_by_item.setdefault(uid,[]).append(f'{CITY_LABEL.get(city,city)} / {field}: {reason}')
            if field=='sell_price_min' and v and reason:v=0
        if city in cfg['cidades_compra'] and v>0 and (uid not in buy or v<buy[uid][0]): buy[uid]=(v,city)
    modes=(False,True) if cfg['usar_foco'] and cfg['foco_disponivel']>0 else (False,)
    @lru_cache(maxsize=None)
    def purchased(uid,exclude=None):
        if exclude is None:
            if uid not in buy:return None
            p,c=buy[uid]
        else:
            candidates=[]
            for c in cfg['cidades_compra']:
                if c==exclude:continue
                entry=prices.get((uid,c),{});v=entry.get('sell_price_min',0)
                if v>0 and not guard.reason(uid,c,'sell_price_min',v):candidates.append((v,c))
            if not candidates:return None
            p,c=min(candidates)
        return (p,p,0,f'Comprar {uid} em {c}: {p:,.0f}',False,(c,),(),{uid:(1.,1.)},0.,0.)
    @lru_cache(maxsize=None)
    def refined(uid,focus,trail=()):
        if uid in trail or len(trail)>8:return None
        candidates=[]
        for r in recipes.get(uid,[]):
            if not r.get('ref'):continue
            for city in cfg['cidades_producao']:
                actual_focus=focus and r['focus']>0 and bool(r['mats'])
                result=production(r,city,actual_focus,'mixed',focus,trail+(uid,))
                if result: candidates.append(result)
        return min(candidates,key=lambda x:x[0]) if candidates else None
    def production(r,city,focus,source,upfocus,trail=()):
        ret=rrr(cfg,r,city,focus) if r['focus']>0 and r['mats'] else 0; net=0; gross=0; f=focus_cost(cfg,r) if focus else 0; lines=[]; used=False; buycities=set(); subcities=set(); plan={}; net_fee=0.; gross_fee=0.
        for isfixed,materials in ((False,r['mats']),(True,r['fixed'])):
            for uid,n in materials.items():
                p=purchased(uid); q=None
                if not isfixed and source!='buy' and refine_type(uid): q=refined(uid,upfocus,trail)
                if source=='mixed' and q and (not p or q[0]<p[0]): p=q
                if source=='refine' and not isfixed and refine_type(uid) and q: p=q
                if not p:return None
                effective=n*(1 if isfixed else 1-ret)
                net+=effective*p[0]; gross+=n*p[1]; f+=n*p[2]; used|=p[4]; buycities.update(p[5]); subcities.update(p[6])
                for leaf,(gq,nq) in p[7].items():
                    a,b=plan.get(leaf,(0.,0.));plan[leaf]=(a+n*gq,b+effective*nq)
                net_fee+=effective*p[8];gross_fee+=n*p[9]
                lines.append(f'{n:g}x {uid} (consumo médio {effective:.2f}) — {p[3]}')
        fee,rate=dm.station(cfg,r,city)
        net=(net+fee)/r['out']+cfg['transporte_un']; gross=(gross+fee)/r['out']+cfg['transporte_un']
        return net,gross,f/r['out'],f"Produzir {r['id']} em {city} | RRR {ret:.1%} | receita {r['recipe']} | estação {rate:g}/100 nutrição | taxas {fee:.2f} por receita de {r['out']:g} un.\n"+('Valor do item calculado pelos ingredientes. Confira a tarifa da estação.\n' if r.get('estimated_value') else '')+'\n'.join(lines),True if r['ref'] else used,tuple(sorted(buycities)),tuple(sorted(subcities|{city})),{k:(g/r['out'],n/r['out']) for k,(g,n) in plan.items()},(net_fee+fee)/r['out']+cfg['transporte_un'],(gross_fee+fee)/r['out']+cfg['transporte_un']
    results=[]; rejected=set(); tax=(cfg['imposto_premium'] if cfg['premium'] else cfg['imposto_sem_premium'])/100
    def emit(uid,cat,op,city,focus,upfocus,result,out=1,recipe=0,destinations=None,source='buy'):
        cost,gross,f,details,_,buycities,prodcities,plan,net_fee,gross_fee=result
        if gross<=0:return
        route=None;input_quotes=None;input_oldest=None
        details_by_ref={}
        cap=exploration_cap(cfg,uid,cat)
        for dest in (cfg['cidades_venda'] if destinations is None else destinations):
            if dest=='Black Market' and cat in ('food','potions'):continue
            p=prices.get((uid,dest),{}); vol=volumes.get((uid,dest))
            flow=p.get('flow')
            adjusted=flow['rate'] if flow else vol
            low_volume=cfg['exigir_volume'] and (not adjusted or adjusted<cfg['vendas_min_dia'])
            base_limit=hist.capacity(cfg,uid) if op=='Revenda' else cfg['lote_max']
            if f>0:base_limit=min(base_limit,math.floor(cfg['foco_disponivel']/f))
            for method,field,extra in [('Ordem','sell_price_min',cfg['taxa_ordem']/100),('Direta','buy_price_max',0)]:
                price=p.get(field,0)
                if not price or guard.reason(uid,dest,field,price):continue
                if op=='Revenda' and city==dest:continue
                validity=p.get(field+'_state','Sem referência')
                observed_price=price
                revenue=price*(1-tax-extra); profit=revenue-cost
                capital_unit=gross+price*extra
                limit=min(base_limit,math.floor(cfg['capital']/capital_unit))
                # Anúncio usa liquidez conhecida; venda direta sem exigência usa limites de capital e lote.
                # A quantidade só é observada depois de validar as ofertas.
                bucket=(dest,method,out)
                if bucket not in liquidity:
                    liquidity[bucket]=dm.allowed_units(cfg,flow,vol,out,direct=method=='Direta')
                liquid=liquidity[bucket]
                if method=='Ordem':limit=min(limit,liquid)
                full_limit=math.floor(limit/out)*out
                estimate_limit=math.floor(min(full_limit,liquid)/out)*out
                limit=math.floor(min(estimate_limit,cap)/out)*out
                status='Sem liquidez' if low_volume and limit<=0 else 'Lote inviável' if limit<=0 else 'Lucro' if profit>0 else 'Prejuízo'
                if route is None:
                    route=hashlib.sha256(json.dumps([source,buycities,prodcities,sorted(plan.items())],sort_keys=True).encode()).hexdigest()[:20]
                    input_quotes={leaf:{'city':city if op=='Revenda' else buy[leaf][1], 'stamp':prices.get((leaf,city if op=='Revenda' else buy[leaf][1]),{}).get('sell_price_min_date')} for leaf in plan if op=='Revenda' or leaf in buy}
                    inputs=tuple((u,v["city"]) for u,v in input_quotes.items())
                    dated=[(quote_timestamp(x['stamp']),x['stamp']) for x in input_quotes.values() if quote_timestamp(x['stamp']) is not None]
                    input_oldest=min(dated,key=lambda x:x[0]) if dated else None
                key=f'{uid}|{recipe}|{op}|{city}|{dest}|{method}|{focus}|{upfocus}|{route}'
                sale_stamp=p.get(field+'_date');sale_ts=quote_timestamp(sale_stamp)
                oldest=input_oldest[1] if input_oldest and (sale_ts is None or input_oldest[0]<sale_ts) else sale_stamp
                risk_key=(dest,field,inputs)
                if risk_key not in risk_cache:
                    risk_notes=quote_risks(cfg,p,field,vol,input_quotes,prices)
                    validation='Cotações reais; estoque não verificado. '+('; '.join(risk_notes) or 'Sem alertas de cotação.')
                    risk_cache[risk_key]=(risk_notes,validation)
                risk_notes,validation=risk_cache[risk_key]
                ref_key=(p.get('reference_source',''),p.get('reference'))
                if ref_key not in details_by_ref:
                    details_by_ref[ref_key]=details+'\nReferência: '+p.get('reference_source','')+f" — {money(p.get('reference'))} prata/un. Histórico não altera a cotação; extremos são excluídos. Estoque não confirmado."
                results.append(dict(key=key,uid=uid,cat=cat,op=op,city=city,dest=dest,method=method,qty=limit,cost=cost,gross=gross,capital=capital_unit*limit,profit=profit,total=profit*limit,roi=profit/capital_unit*100,focus=f*limit,spf=profit/f if f else None,volume=vol,price=price,reference=p.get('reference'),validation=validation,risk_notes=risk_notes,depth='Estimado',plan=plan,net_fee=net_fee,gross_fee=gross_fee,focus_unit=f,output=out,full_limit=full_limit,estimate_limit=estimate_limit,observed_price=observed_price,recipe_id=recipe,source=source,detail=details_by_ref[ref_key],stamp=oldest,sale_stamp=p.get(field+'_date'),input_quotes=input_quotes,days=limit/(vol*cfg['participacao']/100) if method=='Ordem' and vol and cfg['participacao'] else None,buycities=buycities,prodcities=prodcities,final_focus=focus,upfocus=upfocus,status=status))
    for i,uid in enumerate(targets if targets is not None else recipes):
        risk_cache={}
        liquidity={}
        rs=recipes[uid]
        if i%100==0:progress(f'Calculando {i}/{len(targets) if targets is not None else len(recipes)} produtos...')
        initial=len(results)
        if uid in buy:
            for dest in cfg['cidades_venda']:
                p=purchased(uid,exclude=dest) if buy[uid][1]==dest else purchased(uid)
                if p:emit(uid,rs[0]['cat'],'Revenda',p[5][0],False,False,(p[0]+cfg['transporte_un'],p[1]+cfg['transporte_un'],0,p[3],False,p[5],(),p[7],cfg['transporte_un'],cfg['transporte_un']),destinations=[dest])
        for r in rs:
            # Recursos brutos têm receitas de transmutação, não crafting comum.
            # Sem as tarifas próprias de transmutação, só avaliamos revenda.
            if raw_resource_type(uid) or r.get('market_only'):continue
            # Não simular foco em receita sem custo de foco, nem em receita
            # sem materiais retornáveis (este motor não estima bônus de qualidade).
            recipe_modes=modes if r['focus']>0 and r['mats'] else (False,)
            for city in cfg['cidades_producao']:
                for f in recipe_modes:
                    options=[('buy',False)] if r['ref'] else [('buy',False)]+[('mixed',u) for u in modes]+[('refine',u) for u in modes]
                    seen=set()
                    for source,u in options:
                        res=production(r,city,f,source,u)
                        if not res:continue
                        if source!='buy' and not res[4]:continue
                        signature=(round(res[0],6),round(res[2],6),res[3])
                        if signature in seen:continue
                        seen.add(signature)
                        op=('Refino' if r['ref'] else 'Refinar + craft' if res[4] else 'Craft')+(' c/ foco' if f else ' s/ foco')
                        emit(uid,r['cat'],op,city,f,u,res,r['out'],r['recipe'],source=source)
        if len(results)==initial:
            # Se não há operação calculável, mostra a última cotação real.
            # Prioridade: preços de mercado; na falta deles, média diária negociada.
            # Usa tanto cidades de compra como de venda, identificando o mercado.
            options=[]
            for dest,p in display_by_item.get(uid,[]):
                if dest not in cfg['cidades_compra'] and dest not in cfg['cidades_venda']:continue
                for field,q in p['display_quotes'].items():
                    value=positive_number(q.get('price'));stamp=q.get('stamp')
                    if not value:continue
                    reason=guard.reason(uid,dest,field,value) if field in LOCAL_FIELDS else ''
                    if reason:
                        blocked_by_item.setdefault(uid,[]).append(f'{CITY_LABEL.get(dest,dest)} / {field}: {reason}')
                        continue
                    ts=quote_timestamp(stamp)
                    fresh=field!='history' and recent(stamp,cfg['idade_max_horas']) and p.get(field,0)>0
                    status=p.get(field+'_state','Sem referência') if fresh else 'Preço histórico' if field=='history' else 'Preço antigo' if ts is not None else 'Preço sem data'
                    if fresh and status=='Compatível':status='Sem cálculo'
                    rank=(2 if fresh else 0 if field=='history' else 1,ts if ts is not None else -math.inf,field=='sell_price_min')
                    options.append((rank,dest,field,q,p,status))
            if options:
                _,dest,field,q,p,status=max(options,key=lambda x:x[0]);stamp=q.get('stamp');price=q['price']
                method={'sell_price_min':'Anúncio','buy_price_max':'Oferta','history':'Histórico'}[field]
                info={'sell_price_min':'Menor anúncio observado','buy_price_max':'Maior ordem de compra observada','history':'Média de preço negociado no último dia com dados'}[field]
                results.append(dict(key=f'{uid}|ultima-cotacao|{dest}|{field}',uid=uid,cat=rs[0]['cat'],op='Cotação',city='',dest=dest,method=method,qty=0,cost=None,gross=None,capital=None,profit=None,total=None,roi=None,focus=None,spf=None,volume=volumes.get((uid,dest)),price=price,reference=p.get('reference'),validation=status,depth='Informativo',detail=f'{info}: {price:,.2f} prata/un. Fonte: {q.get("source","API")}. Data UTC: {stamp or "desconhecida"}. Idade na análise: {quote_age(stamp)}. Não há operação calculável com os dados válidos. Valor informativo; não entra no lucro nem confirma estoque.',stamp=stamp,days=None,buycities=(),prodcities=(),final_focus=False,upfocus=False,status=status))
            else:
                # Compatibilidade com testes e chamadas que fornecem apenas o formato antigo.
                for dest in cfg['cidades_venda']:
                    p=prices.get((uid,dest),{})
                    for method,field in [('Ordem','sell_price_min'),('Direta','buy_price_max')]:
                        price=p.get(field,0); validity=p.get(field+'_state','Sem referência')
                        if not price or guard.reason(uid,dest,field,price):continue
                        if validity=='Compatível':validity='Sem cálculo'
                        results.append(dict(key=f'{uid}|cotacao|{dest}|{method}',uid=uid,cat=rs[0]['cat'],op='Cotação',city='',dest=dest,method=method,qty=0,cost=None,gross=None,capital=None,profit=None,total=None,roi=None,focus=None,spf=None,volume=volumes.get((uid,dest)),price=price,reference=p.get('reference'),validation=validity,depth='Informativo',detail='Cotação informativa, sem operação calculável. Confira no jogo.',stamp=p.get(field+'_date'),days=None,buycities=(),prodcities=(),final_focus=False,upfocus=False,status=validity))
        if len(results)==initial and blocked_by_item.get(uid):
            notes=list(dict.fromkeys(blocked_by_item[uid]))
            results.append(dict(key=f'{uid}|preco-excluido',uid=uid,cat=rs[0]['cat'],op='Cotação',city='',dest='',method='',qty=0,cost=None,gross=None,capital=None,profit=None,total=None,roi=None,focus=None,spf=None,volume=None,price=None,reference=None,validation='Preço excluído do cálculo',risk_notes=notes,depth='Informativo',detail='Cotações extremas não participam de lucros ou ranking. Consulte Preços por cidade para ver os registros originais.\n'+'\n'.join(notes),stamp=None,days=None,buycities=(),prodcities=(),final_focus=False,upfocus=False,status='Preço excluído'))
        if len(results)==initial:
            results.append(dict(key=f'{uid}|sem-dados',uid=uid,cat=rs[0]['cat'],op='Sem dados',city='',dest='',method='',qty=0,cost=None,gross=None,capital=None,profit=None,total=None,roi=None,focus=None,spf=None,volume=None,price=None,detail=('Recurso bruto: transmutação não é calculada nesta versão. Sem dados para revenda.' if raw_resource_type(uid) else 'Sem receita calculável ou preços recentes para revenda.' if all(r.get('market_only') for r in rs) else 'Não há combinação de cotações datadas dentro do limite para materiais e venda. Isso não significa prejuízo.'),stamp=None,days=None,buycities=(),prodcities=(),final_focus=False,upfocus=False,status='Sem dados'))
    now=time.time()
    for r in results:
        entry=prices.get((r['uid'],r.get('dest')),{})
        r['flow']=entry.get('flow')
        if r['flow']:r['volume']=r['flow']['avg']
        r['price_time']=quote_timestamp(r.get('stamp'))
        dm.assess(r,cfg,now)
    purchased.cache_clear();refined.cache_clear()
    production=None  # break the recursive closure before the next large analysis
    return results

class OrderBooks(dict):
    """Ofertas aceitas e contagem das faixas recebidas/descartadas por mercado."""
    def __init__(self):
        super().__init__(); self.stats={}


def parse_books(payload,ids,cities,hours,quality=1):
    """Contrato AODP: item_id, city, quality, sell/buy[{price,amount,updated_at}]."""
    if not isinstance(payload,list):raise ValueError('Resposta orderbook fora do formato esperado.')
    books=OrderBooks()
    for row in payload:
        if not isinstance(row,dict) or not all(k in row for k in ('item_id','city','quality','sell','buy')):raise ValueError('Formato de ofertas não reconhecido.')
        uid,city=row['item_id'],row['city']
        if uid not in ids or city not in cities or str(row['quality'])!=str(quality):continue
        if (uid,city) in books:raise ValueError('Resposta duplicada para item/mercado.')
        sides={}; book_stats={}
        for side in ('sell','buy'):
            if not isinstance(row[side],list):raise ValueError('Lista de ofertas inválida.')
            levels=[]; seen=set(); stamps={}; stale=invalid=0
            for level in row[side]:
                if not isinstance(level,dict):raise ValueError('Faixa de preço inválida.')
                price=positive_number(level.get('price')); amount=positive_number(level.get('amount'))
                if not price or not amount or math.floor(amount)<1:invalid+=1;continue
                if not recent(level.get('updated_at'),hours):stale+=1;continue
                if price in seen:raise ValueError('Faixas duplicadas na resposta; estoque não pode ser somado com segurança.')
                seen.add(price);levels.append((price,math.floor(amount),city));stamps[price]=level['updated_at']
            sides[side]=levels
            book_stats[side]=dict(received=len(row[side]),accepted=len(levels),stale=stale,invalid=invalid,stamps=stamps)
        books[uid,city]=sides; books.stats[uid,city]=book_stats
    return books

def local_books(cfg,ids,quality=1):
    books=OrderBooks();now=time.time();hours=cfg['idade_max_ofertas_horas'];allowed=set(cfg['cidades_compra']+cfg['cidades_venda']);groups={};ids=sorted(set(ids))
    with db_session() as db:
        for i in range(0,len(ids),400):
            chunk=ids[i:i+400]
            for u,c,side,p,n,expiry,seen in db.execute('SELECT uid,city,side,price,amount,expiry,seen FROM ama_capture_orders WHERE server=? AND quality=? AND uid IN ('+','.join('?' for _ in chunk)+')',[cfg['servidor'],quality,*chunk]):
                if c not in allowed:continue
                k=u,c,'sell' if side=='offer' else 'buy';old=groups.get(k)
                if old is None or seen>old[0]:groups[k]=(seen,[(p,n,expiry)])
                elif seen==old[0]:old[1].append((p,n,expiry))
    for (u,c,side),(seen,rows) in groups.items():
        if not 0<=now-seen<=hours*3600:continue
        agg={}
        for p,n,expiry in rows:
            if expiry>now and positive_number(p) and n>0:agg[p]=agg.get(p,0)+n
        if not agg:continue
        stamp=datetime.fromtimestamp(seen,timezone.utc).isoformat();k=u,c
        books.setdefault(k,{'sell':[],'buy':[]})[side]=[(p,n,c) for p,n in agg.items()]
        books.stats.setdefault(k,{})[side]=dict(received=len(rows),accepted=len(agg),stamps={p:stamp for p in agg},source='Captura AMA parcial')
    return books

def combine_books(api,local):
    # Select one side/snapshot; never add quantities from local and external.
    for key,sides in local.items():
        for side,levels in sides.items():
            if not levels:continue
            ls=local.stats[key][side];es=api.stats.get(key,{}).get(side,{})
            latest=lambda st:max((quote_timestamp(x) or 0 for x in st.get('stamps',{}).values()),default=0)
            if not api.get(key,{}).get(side) or latest(ls)>latest(es):
                api.setdefault(key,{'sell':[],'buy':[]})[side]=levels;api.stats.setdefault(key,{})[side]=ls
    return api

def chest_book_snapshot(cfg,grouped,method,external_books=None):
    if method!='Direta':return {}
    by_quality={}
    for u,i,q in grouped:
        if u and q in range(1,6):by_quality.setdefault(q,set()).add(u)
    result={}
    for q,ids in by_quality.items():
        batch=local_books(cfg,ids,q)
        eb=(external_books if q==1 else getattr(external_books,'qualities',{}).get(q)) if external_books is not None else None
        for u in ids:
            local=OrderBooks();subset=OrderBooks()
            for c in CITIES:
                k=(u,c)
                if k in batch:local[k]=batch[k];local.stats[k]=batch.stats[k]
                if eb is not None and k in eb:
                    subset[k]=copy.deepcopy(eb[k]);subset.stats[k]=copy.deepcopy(eb.stats.get(k,{}))
            result[u,q]=combine_books(subset,local) if external_books is not None else local
    return result


def all_local_books(cfg,ids,qualities=range(1,6)):
    books=local_books(cfg,ids);books.qualities={q:local_books(cfg,ids,q) for q in qualities if q!=1};return books

def fetch_books(cfg,ids,progress=lambda s:None):
    cities=set(cfg['cidades_compra']+cfg['cidades_venda']);ids=set(ids)
    data,warnings=cached_payloads(cfg,{'orderbook':ids},progress)
    hours=float(cfg.get('idade_max_ofertas_horas',6));books=combine_books(parse_books(data['orderbook'],ids,cities,hours),local_books(cfg,ids))
    books.qualities={q:combine_books(parse_books(data['orderbook'],ids,cities,hours,q),local_books(cfg,ids,q)) for q in range(2,6)} if cfg.get('_book_qualities') else {}
    if warnings and not books and not any(books.qualities.values()):raise RuntimeError(warnings[0])
    return books

def fill_levels(levels,quantity,reverse=False):
    """Retorna o total e a lista de faixas utilizadas, sem extrapolar estoque."""
    remaining=quantity;total=0.;parts=[]
    for price,amount,city in sorted(levels,key=lambda x:x[0],reverse=reverse):
        take=min(remaining,amount)
        if take>0:total+=take*price;parts.append((city,take,price));remaining-=take
        if remaining<=0:break
    return (total,parts) if remaining<=0 else None

def verify_depth(cfg,row,books,prices,requested,exact=False):
    uid=row['uid'];dest=row['dest'];plan=row['plan'];out=row['output'];focus=row['focus_unit']
    quality=row.get('quality',1)
    if quality!=1:books=getattr(books,'qualities',{}).get(quality,OrderBooks())
    needed=set(plan)|{uid};cities=set(cfg['cidades_compra']+cfg['cidades_venda'])|set(CITIES)
    guard_prices={(u,c):(prices.get((u,c),{}) if quality==1 else prices.get((u,c),{}).get('quality_quotes',{}).get(str(quality),{})) for u in needed for c in cities}
    # Build a separate book-based consensus too, when price endpoint has no reference.
    book_prices={}
    for u in needed:
        for c in cities:
            entry=dict(guard_prices.get((u,c),{}));bs=books.get((u,c),{})
            for side,f,choose in (('sell','sell_price_min',min),('buy','buy_price_max',max)):
                ls=bs.get(side,[])
                if ls:entry[f]=choose(v[0] for v in ls)
            if entry:book_prices[u,c]=entry
    guard=PriceGuard(guard_prices);book_guard=PriceGuard(book_prices)
    blocked_levels={}
    def levels(item,city,side):
        f='sell_price_min' if side=='sell' else 'buy_price_max';safe=[]
        for x in books.get((item,city),{}).get(side,[]):
            reason=guard.reason(item,city,f,x[0],book=True) or book_guard.reason(item,city,f,x[0])
            if reason:blocked_levels.setdefault((item,city,side),[]).append(reason)
            else:safe.append(x)
        return safe
    def diagnose(item,cities,side):
        notes=[]
        for city in cities:
            observed=books.get((item,city))
            stats=getattr(books,'stats',{}).get((item,city),{}).get(side,{})
            raw=len(observed.get(side,[])) if observed is not None else 0
            ref=prices.get((item,city),{}).get('reference') or 0
            if observed is None: reason='sem resposta para este mercado'
            elif not raw:
                reason=f"{stats.get('received',0)} faixas recebidas, {stats.get('stale',0)} fora do limite de idade ({cfg.get('idade_max_ofertas_horas',6):g} h), {stats.get('invalid',0)} inválidas"
            else:reason=f'{raw} faixas recentes observadas'+(' (sem referência histórica)' if not ref else '')
            blocked=blocked_levels.get((item,city,side),[])
            if blocked:reason+=f' • {len(blocked)} faixa(s) excluída(s) por preço extremo'
            notes.append(f'{city}: {reason}')
        return item+' — '+'; '.join(notes)
    supplies={}
    for item in plan:
        supplies[item]=[x for city in cfg['cidades_compra'] if not (row['op']=='Revenda' and city==dest) for x in levels(item,city,'sell')]
    bids=levels(uid,dest,'buy');asks=levels(uid,dest,'sell')
    if row['method']=='Ordem' and not asks:raise ValueError('Sem ordens de venda recentes no destino para estimar o anúncio. '+diagnose(uid,[dest],'sell'))
    if row['method']=='Direta' and not bids:raise ValueError('Sem ordens de compra recentes no destino. '+diagnose(uid,[dest],'buy'))
    tax=(cfg['imposto_premium'] if cfg['premium'] else cfg['imposto_sem_premium'])/100
    maximum=min(requested,hist.capacity(cfg,uid) if row['op']=='Revenda' else cfg['lote_max'])
    if focus>0:maximum=min(maximum,math.floor(cfg['foco_disponivel']/focus))
    vol=row['volume']
    if row['method']=='Ordem':
        maximum=min(maximum,dm.allowed_units(cfg,row.get('flow'),vol,out,row['method']=='Direta'))

    # Curvas de custo/receita acumuladas: O(log n) por consulta, sem reordenar faixas.
    class Curve:
        def __init__(self,levels,reverse=False):
            self.levels=sorted(levels,key=lambda x:x[0],reverse=reverse)
            self.quant=[0]; self.value=[0.]
            for price,amount,city in self.levels:
                self.quant.append(self.quant[-1]+amount); self.value.append(self.value[-1]+price*amount)
        def fill(self,q,detail=False):
            if q<=0:return (0.,[])
            if q>self.quant[-1]:return None
            i=bisect_left(self.quant,q)
            total=self.value[i-1]+(q-self.quant[i-1])*self.levels[i-1][0]
            parts=[(c,n,p) for p,n,c in self.levels[:i-1]]+[(self.levels[i-1][2],q-self.quant[i-1],self.levels[i-1][0])] if detail else []
            return total,parts
    curves={item:Curve(ls) for item,ls in supplies.items()}; bidcurve=Curve(bids,True)
    for item,(gross_q,net_q) in plan.items():
        if gross_q>0:maximum=min(maximum,math.floor(curves[item].quant[-1]/gross_q+1e-9))
    if row['method']=='Direta':maximum=min(maximum,bidcurve.quant[-1])
    # Capital bruto conservador, sem financiar o lote com o retorno de materiais.
    def evaluate(q,detail=False):
        capital=row['gross_fee']*q; cost=row['net_fee']*q; purchases=[]
        for item,(gross_q,net_q) in plan.items():
            need=math.ceil(gross_q*q-1e-9);fill=curves[item].fill(need,detail)
            if not fill:return None
            gross,parts=fill;avg=gross/need if need else 0
            capital+=gross;cost+=net_q*q*avg
            if detail:purchases.append((item,need,avg,gross,parts,curves[item].quant[-1]))
        if row['method']=='Direta':
            fill=bidcurve.fill(q,detail)
            if not fill:return None
            sale, sale_parts=fill;extra=0
        else:
            sale=q*min(x[0] for x in asks);sale_parts=[];extra=cfg['taxa_ordem']/100
        # Reserva a taxa de anúncio no capital necessário.
        capital+=sale*extra
        if capital>cfg['capital']:return None
        return dict(qty=q,capital=capital,cost=cost/q,price=sale/q,profit=(sale*(1-tax-extra)-cost)/q,total=sale*(1-tax-extra)-cost,focus=focus*q,purchases=purchases,sale_parts=sale_parts,roi=(sale*(1-tax-extra)-cost)/capital*100 if capital else None,days=q/(vol*cfg['participacao']/100) if row['method']=='Ordem' and vol and cfg['participacao'] else None)
    best=None
    if exact:
        if requested>0 and requested<=maximum and math.isclose(requested/out,round(requested/out),abs_tol=1e-8):
            best=evaluate(requested,True)
        if best is None:raise ValueError('Quantidade solicitada não cabe no estoque, capital, foco, liquidez ou múltiplo da receita. Nenhuma quantidade foi alterada.')
    else:
        # A viabilidade de capital é monotônica; o lucro não precisa ser.
        lo=1;hi=math.floor(maximum/out);feasible=0
        while lo<=hi:
            mid=(lo+hi)//2
            if evaluate(mid*out) is not None:feasible=mid;lo=mid+1
            else:hi=mid-1
        # Testa todos os múltiplos viáveis, inclusive arredondamentos dos insumos.
        # Se todos derem prejuízo, mostra o menor prejuízo de um lote positivo.
        # Com necessidades inteiras por fabricação, o custo marginal cresce e a
        # receita marginal decresce; o lucro é côncavo. Busca binária do pico.
        integral=all(abs(g*out-round(g*out))*max(1,feasible)<1e-10 for g,n in plan.values())
        if feasible and integral:
            lo,hi=1,feasible
            while lo<hi:
                mid=(lo+hi)//2
                if evaluate(mid*out)['total']+1e-9<evaluate((mid+1)*out)['total']:lo=mid+1
                else:hi=mid
            best=evaluate(lo*out,True)
        else:
            for i in range(1,feasible+1):
                if i%256==0:check_cancel()
                candidate=evaluate(i*out)
                if candidate is not None and (best is None or candidate['total']>best['total']+1e-9):best=candidate
            if best is not None:best=evaluate(best['qty'],True)
    if best is None:
        missing=[item for item in supplies if not supplies[item]]
        raise ValueError('Nenhum lote completo cabe no estoque observado, no capital ou nos limites de foco/liquidez.'+('\n'+ '\n'.join(diagnose(item,[c for c in cfg['cidades_compra'] if not (row['op']=='Revenda' and c==dest)],'sell') for item in missing) if missing else ''))
    best['blocked_levels']=sum(len(v) for v in blocked_levels.values())
    best['requested']=requested;best['quantity_mode']='manual exato' if exact else 'máximo lucro do plano';best['spf']=best['total']/best['focus'] if best['focus'] else None
    stats=getattr(books,'stats',{})
    used_stamps=[]
    level_risks=[]
    for item,_,_,_,parts,_ in best['purchases']:
        for c,_,paid in parts:
            ref=guard_prices.get((item,c),{}).get('reference')
            if not ref:level_risks.append('Sem referência histórica para uma ou mais cotações')
            elif paid<ref*.65 or paid>ref*1.5:level_risks.append('Divergência com histórico — confira no jogo')
        for c,_,p in parts:used_stamps.append(stats.get((item,c),{}).get('sell',{}).get('stamps',{}).get(p))
    sale_levels=best['sale_parts'] or [(dest,0,min(x[0] for x in asks))]
    for c,_,p in sale_levels:used_stamps.append(stats.get((uid,c),{}).get('buy' if row['method']=='Direta' else 'sell',{}).get('stamps',{}).get(p))
    if any(not recent(v,6) for v in used_stamps):level_risks.append('Cotação acima de 6h')
    best['level_risks']=list(dict.fromkeys(level_risks))
    used_stamps=[v for v in used_stamps if v]
    best['offer_stamp']=min(used_stamps,key=lambda v:quote_timestamp(v) if quote_timestamp(v) is not None else math.inf) if used_stamps else None
    best['partial_local']=any(stats.get((item,c),{}).get('sell',{}).get('source')=='Captura AMA parcial' for item,_,_,_,parts,_ in best['purchases'] for c,_,_ in parts) or any(stats.get((uid,c),{}).get('buy' if row['method']=='Direta' else 'sell',{}).get('source')=='Captura AMA parcial' for c,_,_ in sale_levels)
    best['buycities']=tuple(sorted({city for _,_,_,_,parts,_ in best['purchases'] for city,_,_ in parts}))
    return best

def apply_depth_result(row, data, source='automática'):
    row.update({k:data[k] for k in ('qty','capital','cost','price','profit','total','focus','roi','spf','buycities','days')})
    row['risk_notes']=list(dict.fromkeys([*row.get('risk_notes',()),*data.get('level_risks',())]))
    row['depth']=('Captura parcial' if row['method']=='Direta' else 'Compra parcial') if data.get('partial_local') else ('Livro observado' if row['method']=='Direta' else 'Compra observada')
    row['status']='Lucro' if row['profit']>0 else 'Prejuízo'
    row['validation']=row['depth']+' ('+source+')'+(' — captura local parcial, estoque não garantido' if data.get('partial_local') else '')+(' • '+'; '.join(row.get('risk_notes',[])) if row.get('risk_notes') else '')
    row['depth_report']=data
    row['stamp']=data.get('offer_stamp') or row.get('stamp')
    row['price_time']=quote_timestamp(row.get('stamp'))


def automatic_depth(cfg, rows, prices, progress=lambda s:None, fetch=None, copy_selected=False):
    """Valida alternativas selecionadas, nunca considera o estoque compartilhado entre alternativas."""
    fetch=fetch or fetch_books
    max_items=int(cfg.get('auto_orderbook_items',30)); warnings=[]
    if max_items<=0:return warnings
    # Prioriza rota com saída e margem conservadora antes de validar a profundidade.
    candidates=sorted((r for r in rows if r.get('plan') and (r.get('profit') or 0)>0 and r.get('full_limit',0)>0),key=dm.priority,reverse=True)
    selected={}; ids=set(); chosen=[]
    # Primeiro: melhor estratégia por produto; depois: melhor contraponto de foco.
    for r in candidates:
        uid=(r['uid'],r.get('quality',1))
        if uid in selected:continue
        if len(selected)>=max_items:break
        required=set(r['plan'])|{r['uid']}
        if len(ids|required)>200:continue
        selected[uid]={bool(r['focus_unit'])}; chosen.append(r); ids.update(required)
    for r in candidates:
        uid=(r['uid'],r.get('quality',1)); focused=bool(r['focus_unit'])
        if uid not in selected or focused in selected[uid]:continue
        required=set(r['plan'])|{r['uid']}
        if len(ids|required)>200:continue
        selected[uid].add(focused);chosen.append(r);ids.update(required)
    if not chosen:return warnings
    # Com os mesmos IDs já selecionados, testa até 6 alternativas adicionais por produto.
    # Mantém o teto de requisições; não promete exaustão das rotas de produção.
    chosen_keys={r['key'] for r in chosen}; counts={uid:len(focuses) for uid,focuses in selected.items()}
    for r in candidates:
        uid=(r['uid'],r.get('quality',1))
        if uid in selected and counts[uid]<8 and r['key'] not in chosen_keys and (set(r['plan'])|{r['uid']})<=ids:
            chosen.append(r);chosen_keys.add(r['key']);counts[uid]+=1
    if copy_selected:
        copies={id(r):dict(r) for r in chosen}
        chosen=[copies[id(r)] for r in chosen]
        for i,row in enumerate(rows):
            if id(row) in copies:rows[i]=copies[id(row)]
    progress(f'Validação automática: {len(chosen)} estratégias, {len(ids)} IDs únicos')
    try:books=fetch({**cfg,'_book_qualities':any(r.get('quality',1)>1 for r in chosen)},ids,progress)
    except UpdateCancelled:raise
    except Exception as ex:
        warnings.append('Livro de ofertas indisponível: '+str(ex))
        for r in chosen:r['depth']='Não verificado';r['validation']='Consulta automática indisponível; estimativa mantida: '+str(ex)
        return warnings
    failed=0;done=0
    for i,r in enumerate(chosen,1):
        progress(f'Validando lotes automaticamente: {i}/{len(chosen)}')
        try:
            # O tamanho é escolhido pelo motor, sem entrada manual.
            data=verify_depth(cfg,r,books,prices,int(cfg['lote_max']))
            apply_depth_result(r,data);done+=1
        except ValueError as ex:
            failed+=1;r['depth']='Não verificado';r['validation']='Estimativa mantida: '+str(ex)
        dm.assess(r,cfg,time.time())
    if failed:warnings.append(f'Livro de ofertas: {done} estratégias recalculadas, {failed} sem profundidade suficiente ou lote viável. Estimativas mantidas e identificadas.')
    return warnings


def depth_report_text(d,names,method):
    def fmt(v):return f'{v:,.2f}'.replace(',','_').replace('.',',').replace('_','.')
    text=f"\n\n=== VALIDAÇÃO POR PROFUNDIDADE ===\nModo: {d.get('quantity_mode','—')}\nQuantidade solicitada / teto: {d['requested']} | lote calculado: {d['qty']:g}\nCapital bruto + taxa de anúncio: {fmt(d['capital'])}\nCusto médio líquido/un: {fmt(d['cost'])}\nVenda média/un: {fmt(d['price'])}\nLucro lote: {fmt(d['total'])}\n\nCOMPRAS\n"
    for item,need,avg,gross,parts,stock in d['purchases']:
        text+=f"\n{display_name(item,names)} | necessário {need} | estoque observado {stock}\nMédia: {fmt(avg)} | total: {fmt(gross)}\n"+''.join(f'  {CITY_LABEL.get(c,c)}: {n:g} x {fmt(p)}\n' for c,n,p in parts)
    if method=='Direta':text+='\nORDENS DE COMPRA NO DESTINO\n'+''.join(f'  {n:g} x {fmt(p)}\n' for _,n,p in d['sale_parts'])
    else:text+='\nVenda por anúncio: preço estimado; comprador não garantido.\n'
    if d.get('blocked_levels'):text+=f"\nFaixas de preço extremo excluídas: {d['blocked_levels']} (não entram no cálculo).\n"
    return text+'\nOfertas comunitárias observadas, não reserva de estoque. Cada linha é uma alternativa independente. O plano de produção é fixado pela triagem; o modo automático maximiza o lucro entre as quantidades viáveis desse plano.\n'



def simulate_quantity(cfg,row,q):
    if row.get('op')=='Revenda' and q>hist.capacity(cfg,row['uid']):
        raise ValueError('O lote ultrapassa a capacidade de transporte ou o peso é desconhecido.')
    if row.get('status')=='Preço excluído' or not row.get('plan') or row.get('depth_report'):
        raise ValueError('Esta linha requer validação por ofertas ou não possui plano de produção.')
    if isinstance(q,bool) or q<=0 or int(q)!=q:raise ValueError('Informe uma quantidade inteira positiva.')
    out=row['output']
    if not math.isclose(q/out,round(q/out),abs_tol=1e-8):raise ValueError(f'A receita produz múltiplos de {out:g} unidades.')
    if q>min(cfg['lote_max'],row.get('estimate_limit',row.get('full_limit',0))):raise ValueError('Quantidade acima do limite de capital, foco, liquidez ou lote. Para venda direta sem histórico, valide as ofertas.')
    tax=(cfg['imposto_premium'] if cfg['premium'] else cfg['imposto_sem_premium'])/100
    extra=cfg['taxa_ordem']/100 if row['method']=='Ordem' else 0
    price=row['price'];cost=row['cost'];capital=(row['gross']+price*extra)*q
    focus=row['focus_unit']*q
    if capital>cfg['capital']+1e-7 or focus>cfg['foco_disponivel']+1e-7:raise ValueError('Capital ou foco insuficiente.')
    profit=price*(1-tax-extra)-cost;vol=row.get('volume')
    return dict(qty=q,capital=capital,profit=profit,total=profit*q,roi=profit*q/capital*100 if capital else None,focus=focus,spf=profit*q/focus if focus else None,days=q/(vol*cfg['participacao']/100) if row['method']=='Ordem' and vol and cfg['participacao'] else None,depth='Simulação',validation='Quantidade manual: preços da última análise, podem ter envelhecido; estoque não confirmado. '+('; '.join(row.get('risk_notes',[]))),status='Lucro' if profit>0 else 'Prejuízo')

SETTING_TIPS = {
 'servidor':'west = Américas; europe = Europa; east = Ásia. Muda o servidor de todas as consultas e do cache. Confira os bônus diários ao trocar de servidor.',
 'capital':'Prata disponível para UMA oportunidade. Limita o lote pelo custo bruto de materiais, taxas da estação, logística e taxa de anúncio. Não distribui o saldo entre várias linhas.',
 'foco_disponivel':'Pontos de foco que você tem agora, não a regeneração diária. Limita o lote com foco, reservando também o foco de refino de todos os insumos brutos planejados. Cada linha é uma alternativa independente.',
 'eficiencia_foco':'Eficiência equivalente da Árvore do Destino. A cada 10.000 pontos o custo de foco cai pela metade. Não altera RRR. Aplicada globalmente nesta versão; 0 é o cenário base conservador.',
 'taxa_nutricao_estacao':'Tarifa padrão em prata por 100 de nutrição. Pode ser substituída por cidade e por etapa. Consumo calculado pelo valor do item e pela quantidade produzida.',
 'idade_max_horas':'Idade máxima da cotação de preço em horas, medida desde o horário UTC enviado pela API. 24 aceita preços de até 24 h; acima de 6 h gera alerta. Não é intervalo entre consultas; o cache não renova a idade. Cotações mais antigas continuam visíveis como informação, sem entrar nos cálculos de lucro.',
 'idade_max_ofertas_horas':'Idade máxima das faixas de compra/venda do Order Book. 6 aceita ofertas observadas há até 6 h. Quantidades podem já ter sido negociadas.',
 'roi_minimo':'ROI mínimo no cenário conservador para receber a classificação Priorizar.',
 'lucro_minimo':'Prata mínima por lote no cenário conservador para receber a classificação Priorizar.',
 'margem_seguranca':'Simula queda percentual da receita líquida e aumento percentual dos custos. Não altera o lucro nominal.',
 'vendas_min_dia':'Ritmo conservador por dia nos últimos 7 dias UTC completos. Só bloqueia abaixo do limite se Exigir histórico e volume mínimo estiver ligado. Não equivale ao estoque atual.',
 'participacao':'Percentual estimado do volume diário que você consegue vender. Ex.: 10% de 200 vendas/dia = 20 unidades/dia. Limita anúncios e estimativas; venda direta verificada usa as ordens disponíveis.',
 'dias':'Horizonte para vender por anúncio. Lote de liquidez = vendas/dia × participação × dias. Não garante que sua ordem será executada nesse prazo.',
 'lote_max':'Limite absoluto de unidades do produto final por operação, tanto estimada quanto validada. Respeita múltiplos da quantidade produzida pela receita.',
 'lote_estimado_max':'Teto exploratório de equipamentos antes da validação (recursos/refino ×5, comidas/poções ×3; respeita lote máximo). A validação pode aumentar ou reduzir esse lote. Não é estoque confirmado.',
 'auto_orderbook_items':'Quantidade máxima de produtos distintos selecionados após triagem de lucro unitário positivo (até 8 estratégias por produto, reaproveitando até 200 IDs de insumos/produtos). 0 desativa a etapa; validação manual continua disponível.',
 'carga_kg':'Capacidade livre em kg, descontando a carga atual. Zero desativa o limite. Ao ativar, itens de peso desconhecido ficam sem lote sugerido na revenda. Atualize o mercado para recalcular.',
 'transporte_un':'Reserva manual em prata por unidade em cada etapa de produção e na revenda. Não calcula peso, distância, risco ou viagens automaticamente.',
 'imposto_premium':'Percentual descontado da receita da venda se Premium estiver ligado (padrão 4%). Não inclui a taxa de anúncio.',
 'imposto_sem_premium':'Percentual descontado da receita se Premium estiver desligado (padrão 8%). Não inclui a taxa de anúncio.',
 'taxa_ordem':'Taxa de criação de ordem de venda, em % do preço anunciado (padrão 2,5%). Reduz lucro e faz parte do capital inicial. Não se aplica à venda direta.',
 'multi_api':'Consulta AlbionKit, Albion Intel e OpenAlbion quando faltam cotações AODP; histórico ampliado também é consultado. Somente ao atualizar, com cache e limites por fonte. Também busca histórico complementar e ofertas para lacunas. Falhas das fontes ficam no painel Fontes. Preços sem data ficam informativos.',
 'premium':'Escolhe qual imposto de venda será aplicado. Não adiciona foco automaticamente; informe o saldo disponível.',
 'usar_foco':'Ligado: compara estratégias com e sem foco. Desligado: só calcula produção sem foco. A disponibilidade de foco também precisa ser positiva.',
 'exigir_volume':'Ligado: bloqueia anúncios e limita estimativas sem volume suficiente; venda direta com ofertas observadas usa a quantidade do livro. Desligado: permite avaliar sem esse mínimo. Histórico ausente/baixo gera alerta. Volume conhecido limita anúncios; se abaixo de uma fabricação, permite testar apenas uma fabricação. Venda direta sem exigência usa o estoque observado, sem teto histórico.',
 'cidades_compra':'Somente mercados marcados entram na aquisição de insumos ou revenda. Na validação as compras podem ser distribuídas por várias cidades.',
 'cidades_producao':'Somente cidades marcadas entram no cálculo de refino e craft. A especialidade de cada categoria altera o RRR; não significa que você já possui estação ou habilidade para produzir.',
 'cidades_venda':'Somente destinos marcados são avaliados para venda direta ou anúncio. O Mercado Negro não é estação de produção.',
 'save':'Salva os parâmetros no arquivo config_v2.json. Clique em Atualizar mercado para aplicar aos cálculos. A lista já exibida não muda imediatamente.',
 'bonus_cat':'Escolha uma família de produção do jogo. O bônus se aplica apenas a essa família, incluindo suas subdivisões e encantamentos.',
 'bonus_percent':'Percentual extra de produção somado ao bônus local e ao foco antes de calcular RRR. Ex.: +20 é somado ao bônus de produção, não diretamente ao percentual de retorno.'
}

def observed_quote_for_row(row,prices):
    p=prices.get((row['uid'],row.get('dest')),{});method=row.get('method')
    if row.get('quality',1)!=1:p=p.get('quality_quotes',{}).get(str(row['quality']),{})
    field={'Ordem':'sell_price_min','Direta':'buy_price_max','Anúncio':'sell_price_min','Oferta':'buy_price_max','Histórico':'history'}.get(method)
    if field is None:return {}
    obs=p.get('display_quotes',{}).get(field)
    if obs and positive_number(obs.get('price')):return obs
    if positive_number(p.get(field)):
        return {'price':p[field],'stamp':p.get(field+'_date'),'source':'API (origem não registrada)'}
    return {}

def installation_checks():
    """Local checks only. No network, no packet capture, no user data collected."""
    def scapy_check():
        import scapy
        from scapy.all import AsyncSniffer, UDP, IP, IPv6, conf, get_working_ifaces
        return scapy.__version__
    def pillow_check():
        from PIL import Image, ImageTk, __version__
        return __version__
    report={}
    def updater_check():
        import ama_updater
        assert ama_updater.parse_version('v5.1.7.15')==(5,1,7,15)
        return 'Atualizador disponível; canal: '+(ama_updater.UPDATE_REPOSITORY or 'não configurado')
    def avalon_check():
        from avalon import read_catalog, ASSETS
        rows=read_catalog()
        if len(rows)!=400 or not (ASSETS/'AVALON_ATLAS_LICENSE.txt').is_file():
            raise RuntimeError('Catálogo de Avalon incompleto.')
        return f'{len(rows)} mapas no catálogo local'
    for name,check in [('Avalon',avalon_check),('Atualizador',updater_check),('Requests',lambda:requests.__version__),('Pillow',pillow_check),('Scapy',scapy_check),('SQLite',lambda:sqlite3.sqlite_version),('Tcl/Tk',lambda:tk.Tcl().eval('info patchlevel'))]:
        try:report[name]={'ok':True,'detail':str(check())}
        except Exception as ex:report[name]={'ok':False,'detail':str(ex)}
    return report

def installation_selftest(path):
    report=installation_checks();ok=all(v['ok'] for v in report.values())
    Path(path).write_text(json.dumps({'ok':ok,'checks':report},ensure_ascii=False,indent=2),encoding='utf-8')
    return 0 if ok else 1

def network_driver_check():
    if sys.platform!='win32':return 'Não aplicável neste sistema; Npcap é um driver Windows.'
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Services\npcap'):pass
    except FileNotFoundError:return 'Npcap não identificado. Instale pelo site oficial.'
    except OSError as ex:return 'Não foi possível verificar o serviço: '+str(ex)
    try:
        from scapy.all import conf,get_working_ifaces
        conf.use_pcap=True
        if not conf.use_pcap:return 'Serviço registrado; Scapy não conseguiu usar libpcap.'
        count=len(get_working_ifaces())
        return f'Npcap registrado; libpcap disponível; {count} interface(s) ativa(s). Verifique o contador de pacotes durante o jogo.'
    except Exception as ex:return 'Npcap registrado; falha ao consultar interfaces: '+str(ex)


class MarketView:
    """Snapshot of data only; no widget calls from filtering workers."""
    def __init__(self,names,prices,previous):
        self.names=names;self.last_prices=prices;self.previous=previous;self.names_cache={}
    def name(self,uid):
        if uid not in self.names_cache:self.names_cache[uid]=display_name(uid,self.names)
        return self.names_cache[uid]

    def sheet_cell(self,r,k,status):
        if k in ('demand','rating','safe','trend','active_days','turnover'):
            flow=r.get('flow') or {}
            if k=='demand':v=flow.get('label','Sem dados')
            elif k=='rating':v=r.get('rating','—')
            elif k=='trend':v=flow.get('change')
            elif k=='active_days':v=flow.get('active')
            else:v=r.get(k)
            number=isinstance(v,(int,float))
            return {},v,number,(money(v,2 if k in ('trend','turnover') else 0) if number else v or '—')
        if k in ('kg','load','profitkg'):
            v=hist.weight_cell(r,k)
            return {},v,v is not None,money(v,2 if k=='profitkg' else 4)
        obs=observed_quote_for_row(r,self.last_prices) if k in ('raw_quote','raw_age','raw_source') else {}
        v=('Captura AMA' if str(obs.get('source','')).startswith(LOCAL_SOURCE) else obs.get('source')) if k=='raw_source' else obs.get('price') if k=='raw_quote' else quote_age(obs.get('stamp')) if k=='raw_age' and obs else None if k=='raw_age' else quote_age(r.get('stamp')) if k=='age' and r.get('price') is not None else family_label(r['cat']) if k=='cat' else (r['profit']-self.previous.get(r['key'],0) if r['profit'] is not None and self.previous.get(r['key']) is not None else None) if k=='delta' else status if k=='status' else QUALITY_LABELS.get(r.get('quality',1),'—') if k=='quality' else risk_label(r) if k=='risk' else r.get(k)
        number=isinstance(v,(int,float));txt='—' if v is None or v=='' else (f'{v:,.1f}' if k in ('roi','spf','volume','profit','cost','delta') else f'{v:,.0f}').replace(',','_').replace('.',',').replace('_','.') if number else str(v)
        return obs,v,number,txt

    def sheet_labels(self,r,k):
        if k=='uid':return (self.name(r['uid']),)
        if k in ('buycities','prodcities','dest'):
            cities=(r.get(k),) if k=='dest' else r.get(k) or ()
            if k=='prodcities' and cities and r.get('city'):
                cities=(r['city'],*cities)
            return tuple(dict.fromkeys(CITY_LABEL.get(c,c) for c in cities if c)) or (EMPTY,)
        if k=='op':
            op=r['op']
            if op not in ('Revenda','Cotação','Sem dados'):
                op+=' • '+('com foco' if r.get('final_focus') else 'sem foco final')
            return (op,)
        text=self.sheet_cell(r,k,result_label(r) if k=='status' else None)[3]
        return (EMPTY if text=='—' else text,)

    def filter(self,all_rows,params,rules,order,cancel=None):
        q,kind,cat,status,sort,enc,base,group,quality_filter,top_only,unique_routes=params
        labels={}
        sheet=Filters(self.sheet_labels);sheet.rules=dict(rules);sheet.order=order
        key={'Oportunidades':'priority','Lucro conservador':'safe','Cabeçalho':'total','Lucro lote':'total','Lucro unitário':'profit','ROI':'roi','Prata/foco':'spf','Volume':'volume','Nome':'uid'}[sort]
        rows=[]
        for i,r in enumerate(all_rows):
            if i%512==0 and cancel is not None and cancel.is_set():return None
            if top_only and r.get('rating')!='Priorizar':continue
            if kind!='Todas' and not r['op'].startswith(kind):continue
            if cat!='Todas' and r['cat']!=cat and production_family(r['cat'])!=cat:continue
            if enc!='Todos' and enc!=f'.{enchant_level(r["uid"])}':continue
            if quality_filter!='Todas' and quality_filter!=QUALITY_LABELS.get(r.get('quality',1)):continue
            if group and family_group(r['cat'])!=group:continue
            if status!='Todos' and result_label(r)!=status:continue
            if base=='Com ofertas' and r.get('depth') not in ('Livro observado','Compra observada','Captura parcial','Compra parcial'):continue
            if base not in ('Todas','Com ofertas') and r.get('depth')!=base:continue
            if q or sort=='Nome':
                uid=r['uid']
                if uid not in labels:labels[uid]=norm_text(self.name(uid))
                if q and q not in norm_text(' '.join([uid,labels[uid],r['city'],r['dest'],family_label(r['cat']),*r['buycities'],*r['prodcities']])):continue
            rows.append(r)
        base_rows=rows
        if sheet.rules:
            rules=tuple(sheet.rules.items());rows=[]
            for i,r in enumerate(base_rows):
                if i%512==0 and cancel is not None and cancel.is_set():return None
                if all(rule.allows(self.sheet_labels(r,k),k) for k,rule in rules):rows.append(r)
        else:rows=base_rows.copy()
        if cancel is not None and cancel.is_set():return None
        if unique_routes:
            best={}
            for i,r in enumerate(rows):
                if i%512==0 and cancel is not None and cancel.is_set():return None
                token=(r['uid'],r.get('quality',1))
                if token not in best or dm.priority(r)>dm.priority(best[token]):best[token]=r
            rows=list(best.values())
        if cancel is not None and cancel.is_set():return None
        if sheet.order:rows=sheet.sort(rows)
        elif sort=='Oportunidades':rows.sort(key=dm.priority,reverse=True)
        elif sort=='Nome':rows.sort(key=lambda r:labels[r['uid']])
        else:rows.sort(key=lambda r:r.get(key) if r.get(key) is not None else -math.inf,reverse=True)
        return base_rows,rows,sum(r.get('depth_report') is not None for r in rows)

def market_ui_meta(rows):
    reps={};observed=0
    for r in rows:
        uid=r['uid'];cat=r['cat']
        if uid.startswith('T4_') and not enchant_level(uid):reps.setdefault(cat,uid)
        observed+=r.get('depth_report') is not None
    return reps,observed

def cancel_tk_timers(tcl):
    """Cancel scheduled scripts, leaving each widget to delete its own Tcl commands.

    Tkinter's after_cancel deletes the script via the widget on which it is
    called. Calling root.after_cancel for a child's timer then leaves the
    child's command registry stale, so later widget destruction can fail.
    """
    for ident in tcl.splitlist(tcl.call('after','info')):
        try:tcl.call('after','cancel',ident)
        except tk.TclError:pass


class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('Albion Market Analyzer V'+AMA_LABEL+' (experimental)'); self.geometry('1550x860'); self.minsize(1000,640)
        self._closing=False
        _CANCEL.clear() # a new application instance must not inherit an old cancellation
        try:
            icon_path=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'AMA.ico'
            if sys.platform=='win32' and icon_path.is_file():self.iconbitmap(default=str(icon_path))
        except tk.TclError:pass
        self.cfg=migrate_config(load(CONFIG,{})); self.cfg['mostrar_prejuizo']=True
        self.cfg['bonus_diario'],self.unknown_bonuses=normalize_bonus_map(self.cfg['bonus_diario'])
        self.sheet=Filters(self.sheet_labels);self.sheet_rows=[];self.rows=[];self.source_report=['Atualize o mercado para ver o relatório de fontes.'];self._name_cache={};self._name_cache_owner=None;self.previous={};self.messages=queue.Queue();self._latest_progress=None;self._poll_expected=None;self._ui_peak=0.;self._update_ui_peak=0.;self.running=False;self.names={};self.page_index=0;self.filtered=[];self.visible=[]
        self.images={};self.icon_pending=set();self.icon_failed=set();self.image_slots={};self.tree_icon_slots={};self.current_icons=set();self.icon_pool=ThreadPoolExecutor(max_workers=6);self.icon_messages=queue.Queue()
        self.tip=None;self.tip_job=None;self.tip_key=None;self.selected_index=None
        global UI_FONT
        available=set(tkfont.families(self));UI_FONT=next((f for f in ('Trebuchet MS','Candara','DejaVu Sans','Arial') if f in available),'TkDefaultFont')
        self.configure(bg='#34271e');self.protocol('WM_DELETE_WINDOW',self.close)
        style=ttk.Style(self);style.theme_use('clam')
        self.option_add('*TCombobox*Listbox.background','#ead1ad');self.option_add('*TCombobox*Listbox.foreground','#382719');self.option_add('*TCombobox*Listbox.selectBackground','#776127');self.option_add('*TCombobox*Listbox.selectForeground','#fff2cf')
        style.configure('.',font=(UI_FONT,10),background='#d8b995',foreground='#3b2a1e',bordercolor='#775c41',lightcolor='#f4d9b1',darkcolor='#927151',troughcolor='#a88b69')
        style.configure('TFrame',background='#d8b995');style.configure('Shell.TFrame',background='#48362a');style.configure('Wood.TFrame',background='#48362a')
        style.configure('TLabel',background='#d8b995',foreground='#3b2a1e');style.configure('Wood.TLabel',background='#48362a',foreground='#f2d6a6')
        style.configure('TLabelframe',background='#d8b995',borderwidth=2,relief='groove');style.configure('TLabelframe.Label',background='#d8b995',foreground='#563820',font=(UI_FONT,10,'bold'))
        style.configure('TButton',background='#e2c399',foreground='#392719',padding=(9,5),borderwidth=2,relief='raised');style.map('TButton',background=[('disabled','#b9a78c'),('pressed','#b28c55'),('active','#f3d8a5')],foreground=[('disabled','#766858')])
        style.configure('Nav.TButton',padding=(12,5),anchor='w',background='#69503a',foreground='#f2d6a6',lightcolor='#9b7851',darkcolor='#38271e');style.map('Nav.TButton',background=[('active','#82603f'),('pressed','#9a794e')],foreground=[('active','#fff0cc')])
        style.configure('Active.Nav.TButton',background='#9a7134',foreground='#fff1cc',bordercolor='#d0a65e',lightcolor='#e0bd79',darkcolor='#60431f');style.map('Active.Nav.TButton',background=[('active','#b58c4c')],foreground=[('active','#fff7df')])
        style.configure('Market.TButton',background='#8b2923',foreground='#fff1ca',bordercolor='#4b382d',lightcolor='#c56e51',darkcolor='#572219',font=(UI_FONT,10,'bold'));style.map('Market.TButton',background=[('active','#a93b2c'),('disabled','#b9a78c')],foreground=[('active','#fff3cd'),('disabled','#766858')])
        style.configure('TEntry',fieldbackground='#f4dfbd',foreground='#3b2a1e',insertcolor='#3b2a1e',padding=4);style.configure('TCombobox',fieldbackground='#f0d3a8',foreground='#3b2a1e',arrowcolor='#60452f',padding=3);style.map('TCombobox',fieldbackground=[('readonly','#f0d3a8')],foreground=[('readonly','#3b2a1e')],selectbackground=[('readonly','#f0d3a8')],selectforeground=[('readonly','#3b2a1e')])
        style.configure('Treeview',rowheight=29,font=(UI_FONT,10),background='#e5c8a1',fieldbackground='#e5c8a1',foreground='#392719',borderwidth=1);style.map('Treeview',background=[('selected','#776127')],foreground=[('selected','#fff2cb')]);style.configure('Treeview.Heading',font=(UI_FONT,10,'bold'),background='#68503a',foreground='#f5d9a7');style.map('Treeview.Heading',background=[('active','#806348')])
        style.configure('TNotebook',background='#b99a75',borderwidth=1);style.configure('TNotebook.Tab',background='#b79a77',foreground='#3b2a1e',padding=(12,6));style.map('TNotebook.Tab',background=[('selected','#eacda2')],foreground=[('selected','#3b2a1e')])
        style.configure('TCheckbutton',background='#d8b995',foreground='#3b2a1e');style.map('TCheckbutton',background=[('active','#e6caa3')]);style.configure('TScrollbar',background='#9c8263',arrowcolor='#3c3026');style.configure('TProgressbar',background='#9b742f',troughcolor='#b49a78')
        style.configure('Title.TLabel',font=(UI_FONT,17,'bold'),foreground='#54351d')
        shell=ttk.Frame(self,padding=8,style='Shell.TFrame');shell.pack(fill='both',expand=True)
        side=ttk.Frame(shell,padding=(4,8),style='Wood.TFrame');side.pack(side='left',fill='y',padx=(0,8));ttk.Label(side,text='ALBION',style='Wood.TLabel',font=(UI_FONT,18,'bold')).pack(anchor='w');ttk.Label(side,text='MARKET ANALYZER / V5.1.7',style='Wood.TLabel',font=(UI_FONT,9)).pack(anchor='w',pady=(0,8))
        self.host=ttk.Frame(shell);self.host.pack(side='left',fill='both',expand=True);self.pages={};self.navbuttons={}
        self.page=ttk.Frame(self.host,padding=8);self.settings=ttk.Frame(self.host,padding=12);self.daily=ttk.Frame(self.host,padding=12)
        for name,page in [('Mercado',self.page),('Configurações',self.settings),('Bônus diário',self.daily)]:
            self.pages[name]=page;button=ttk.Button(side,text=name,style='Nav.TButton',command=lambda n=name:self.show_page(n));button.pack(fill='x',pady=2);self.navbuttons[name]=button
        self.catnav=ttk.LabelFrame(side,text='Categorias',padding=4);self.catnav.pack(fill='both',expand=True,pady=(16,0))
        self.category_tree=ttk.Treeview(self.catnav,show='tree',selectmode='browse',height=7);self.category_tree.column('#0',width=235,stretch=False);self.category_tree.pack(side='left',fill='both',expand=True)
        ns=ttk.Scrollbar(self.catnav,orient='vertical',command=self.category_tree.yview);ns.pack(side='right',fill='y');self.category_tree.configure(yscrollcommand=ns.set)
        self.category_tree.insert('','end',iid='all',text='Todas as categorias');groups={}
        for key,(group,label,_,_) in FAMILIES.items():
            if group not in groups:groups[group]='group:'+group;self.category_tree.insert('','end',iid=groups[group],text=group,open=False)
            if key in SUBCATEGORIES:
                parent=SUBCATEGORIES[key][0]
                node=groups[group] if parent=='offhands' else 'cat:'+parent
                self.category_tree.insert(node,'end',iid='cat:'+key,text=label)
            elif key!='offhands':self.category_tree.insert(groups[group],'end',iid='cat:'+key,text=label,open=False)
        self.category_assets={'cat:'+k:v for k,v in CATEGORY_ICONS.items() if self.category_tree.exists('cat:'+k)}
        self.category_assets.update({'group:'+g:v for g,v in GROUP_ICONS.items()})
        self.category_assets['all']='T4_BAG'
        for node,uid in self.category_assets.items():self.request_tree_icon(uid,node)
        self.quality_filter=tk.StringVar(value='Todas');self.enchant_filter=tk.StringVar(value='Todos');self.search=tk.StringVar();self.kind=tk.StringVar(value='Todas');self.sort=tk.StringVar(value='Oportunidades');self.cat=tk.StringVar(value='Todas');self.group_filter=None;self.result_filter=tk.StringVar(value='Todos');self.depth_filter=tk.StringVar(value='Todas')
        self.category_tree.selection_set('all');self.category_tree.bind('<<TreeviewSelect>>',self.select_category)
        ttk.Label(self.page,text='Mercado e oportunidades',style='Title.TLabel').pack(anchor='w');self.status=tk.StringVar(value='V'+AMA_LABEL+': captura contínua; registros automáticos no SQLite.')
        ttk.Label(self.page,textvariable=self.status,wraplength=1100).pack(fill='x',pady=(3,8))
        bar=ttk.Frame(self.page);bar.pack(fill='x',pady=(0,8));self.btn=ttk.Button(bar,text='Atualizar mercado',style='Market.TButton',command=self.start);self.btn.pack(side='left')
        control=ttk.Frame(self.page);control.pack(fill='x',before=bar,pady=3);ttk.Label(control,text='Atualização completa').pack(side='left',padx=5);self.cancel_btn=ttk.Button(control,text='Cancelar',command=self.cancel_update,state='disabled');self.cancel_btn.pack(side='left',padx=5);self.progressbar=ttk.Progressbar(control,mode='indeterminate',length=125);self.progressbar.pack(side='left',padx=5);self.elapsed=tk.StringVar(value='');ttk.Label(control,textvariable=self.elapsed).pack(side='left',padx=5);self.freshness=tk.StringVar(value='Nenhuma análise carregada');ttk.Label(control,textvariable=self.freshness).pack(side='left',padx=8)
        for label,var,values,width in [('Pesquisar',self.search,None,18),('Operação',self.kind,['Todas','Refino','Craft','Refinar + craft','Revenda','Cotação','Sem dados'],15),('Resultado',self.result_filter,['Todos','Lucro','Prejuízo','Sem margem','Inviável','Só cotação','Sem dados'],13),('Ordenar',self.sort,['Oportunidades','Lucro conservador','Lucro lote','Lucro unitário','ROI','Prata/foco','Volume','Nome'],14)]:
            ttk.Label(bar,text=label).pack(side='left',padx=(9,3));w=ttk.Entry(bar,textvariable=var,width=width) if values is None else ttk.Combobox(bar,textvariable=var,values=values,state='readonly',width=width);w.pack(side='left');var.trace_add('write',lambda *a:self.schedule_refresh())
        self.cols=[('uid','Item',275),('demand','Saída',165),('volume','Vendas/dia',118),('rating','Avaliação',130),('safe','Lucro conservador',165),('quality','Qualidade',100),('op','Operação',175),('buycities','Comprar',230),('prodcities','Produzir',230),('dest','Vender',150),('status','Resultado',115),('method','Venda',82),('depth','Base de cálculo',150),('risk','Atenção',150),('qty','Qtd.',75),('kg','Kg/un.',108),('load','Kg lote',118),('profitkg','Lucro/kg',140),('capital','Capital inicial',135),('cost','Custo/un',110),('price','Preço cálculo',115),('raw_quote','Cotação real',115),('raw_age','Idade cotação',110),('raw_source','Fonte cotação',155),('age','Idade cálculo',110),('reference','Ref. 7 dias',120),('profit','Lucro/un',115),('total','Lucro lote',130),('roi','ROI %',90),('focus','Foco total',110),('spf','Prata/foco',105),('trend','Tendência %',125),('active_days','Dias com vendas',144),('turnover','Giro (dias)',122),('delta','Variação/un',115),('cat','Categoria',170)]
        self.sort.trace_add('write',self.reset_sheet_order)
        self.all_cols=tuple((k,label,max(w,tkfont.Font(family=UI_FONT,size=10,weight='bold').measure(label)+71)) for k,label,w in self.cols);self.hidden_columns=set(self.cfg.get('hidden_columns',[])) if isinstance(self.cfg.get('hidden_columns',[]),list) else set();self.hidden_columns.intersection_update(k for k,_,_ in self.all_cols);self.hidden_columns.discard('uid');self.cols=[c for c in self.all_cols if c[0] not in self.hidden_columns]
        self.headers={'uid':'Nome em português do Brasil, tier e encantamento. Ícone obtido do render oficial do Albion.','op':'Tipo de operação. Raio dourado: foco na etapa final; círculo cinza: sem foco na etapa final. As etapas anteriores podem usar foco.','buycities':'Mercados onde comprar os insumos ou o item para revenda. Podem ser várias cidades; duplo clique mostra cada material.','prodcities':'Cidades de produção, incluindo as etapas de refino. A cidade final aparece primeiro. Não é necessariamente a cidade de compra.','dest':'Cidade onde vender o produto final. Mercado Negro não é local de produção.','status':'Lucro, prejuízo, falta de liquidez, lote inviável, preço suspeito, sem referência ou ausência de preços.','method':'Ordem: anúncio calculado pelo preço observado, sem garantia de venda. Direta: venda a ofertas de compra observadas (ou estimada, sem estoque validado).','qty':'Unidades estimadas, limitadas por capital, foco, lote e liquidez. Zero significa que a estratégia não atende aos limites.','capital':'Capital bruto do lote: materiais antes do retorno, estação, logística e taxa de anúncio quando aplicável.','cost':'Custo médio líquido por unidade, incluindo retorno de recursos, estação e reserva logística.','price':'Preço bruto usado no cálculo, antes de taxas. Na triagem, usa cotação observada; na venda direta validada, média ponderada das ordens observadas.','reference':'Mediana dos preços médios diários de vendas dos últimos 7 dias (mesmo ID e qualidade), local ou de pelo menos dois outros mercados. Divergências moderadas são alertas; diferenças extremas (10x ou mais) são excluídas dos cálculos.','profit':'Receita líquida após taxas menos custo líquido por unidade. Negativo = prejuízo.','total':'Lucro unitário multiplicado pelo tamanho do lote recomendado.','roi':'Lucro dividido pelo capital bruto necessário, incluindo taxa de anúncio quando aplicável, em porcentagem.','focus':'Reserva estimada de foco para o lote, incluindo o refino do estoque inicial de insumos. Pode sobrar foco quando houver reaproveitamento.','spf':'Lucro por ponto de foco usado. Não é o ganho incremental causado pelo foco.','volume':'Média diária observada na API comunitária. Pode ser incompleta.','delta':'Diferença no lucro unitário em relação à última análise comparável.','cat':'Família de produção usada no filtro e no bônus diário.'}
        self.headers.update(kg='Peso por unidade do catálogo. — indica peso desconhecido.',load='Peso do lote. A carga livre em Configurações limita a quantidade de revenda.',profitkg='Lucro unitário dividido pelo peso em kg. Ordene para comparar itens por capacidade de transporte.')
        self.headers.update(demand='Alta a partir de 100 e muito alta a partir de 1.000 un./dia no ritmo conservador com vendas em 5 de 7 dias. Média a partir de 10 un./dia. Duplo clique abre o gráfico.',
            volume='Unidades vendidas observadas nos últimos 7 dias UTC completos, divididas por 7. A cobertura da comunidade pode ser parcial.',
            rating='Priorizar exige margem conservadora, volume, referências e ofertas verificadas. Confira o cálculo em Saída.',
            safe='Simulação de queda na receita e aumento nos custos. Anúncios e vendas sem livro completo usam no máximo a referência disponível.',
            trend='Média dos últimos 3 dias completos em relação aos 4 anteriores. Requer vendas registradas em pelo menos 2 e 3 dias respectivamente.',
            active_days='Dias com vendas observadas em 7 dias completos. Ausência de dados não comprova ausência de vendas.',
            turnover='Lote dividido pelo ritmo conservador e pela sua participação. Para venda direta, o estoque do livro prevalece.')
        self.headers['depth']='Estimado: cálculo com cotações reais, sem estoque conhecido. Atualizar mercado valida automaticamente as melhores alternativas. Livro observado: compra e venda direta recalculadas; Compra observada: venda por anúncio estimada. Não verificado: consulta falhou ou lote não confirmado.'
        self.headers['price']='Preço usado na estimativa ou último preço observado (linha Cotação). Preços antigos e históricos são informativos e não entram no cálculo de lucro. Na venda direta validada, é a média ponderada das ofertas.'
        self.headers['raw_quote']='Última cotação real conhecida do mesmo item, cidade, qualidade e lado da operação. Não é limitada pela referência histórica nem pela média do lote. Clique para conferir a fonte e data.'
        self.headers['raw_source']='Origem da cotação selecionada na última análise. Captura AMA é observação parcial, não garante estoque.'
        self.headers['raw_age']='Idade da cotação real exibida ao lado, calculada pela data original UTC. Não é o horário da última atualização do programa.'
        self.headers['age']='Tempo desde a cotação mais antiga de compra ou venda usada na estimativa, ou da faixa mais antiga usada na validação. No histórico, refere-se à data do período de vendas. Não é a idade do cache.'
        self.headers['depth']+=' Informativo: última cotação ou média histórica, sem lucro projetado.'
        self.headers['risk']='Desvios frente à mediana podem retirar a operação das prioridades. Preço excluído: diferença extrema (10x ou mais) com referência ou falta de consenso; não entra no lucro. Consulte os preços por cidade.'
        self.headers['quality']='Qualidade da cotação e do produto. Revenda separada nas cinco qualidades; produção calculada na normal, sem adivinhar a chance de qualidade superior.'
        self.headers['status']='Lucro / Prejuízo / Sem margem: resultado calculado. Inviável: lote ou liquidez insuficiente. Só cotação: preço real informativo, sem cálculo válido. Sem dados: nenhum registro utilizável. Clique para ver o motivo.'
        self.headers['qty']='Clique para editar a quantidade. Enter confirma, Esc cancela. A simulação não confirma estoque; uma linha validada recalcula pelas ofertas. O automático escolhe o lote de maior lucro do plano.'
        frame=ttk.Frame(self.page);frame.pack(fill='both',expand=True);frame.rowconfigure(1,weight=1);frame.columnconfigure(0,weight=1)
        self.header=tk.Canvas(frame,height=38,bg='#60462f',highlightthickness=0);self.header.grid(row=0,column=0,sticky='ew')
        self.table=tk.Canvas(frame,bg='#d6b895',highlightthickness=0);self.table.grid(row=1,column=0,sticky='nsew')
        sy=ttk.Scrollbar(frame,orient='vertical',command=self.table.yview);sy.grid(row=1,column=1,sticky='ns');self.table.configure(yscrollcommand=lambda a,b:(sy.set(a,b),self.schedule_viewport()))
        sx=ttk.Scrollbar(frame,orient='horizontal',command=self.scroll_x);sx.grid(row=2,column=0,sticky='ew');self.table.configure(xscrollcommand=lambda a,b:(sx.set(a,b),self.schedule_viewport()))
        tools=ttk.Frame(self.page);tools.pack(fill='x',before=frame,pady=(0,4))
        self.clear_sheet_button=ttk.Button(tools,text='Limpar filtros das colunas',command=self.reset_sheet)
        self.clear_sheet_button.pack(side='left')
        self.top_only=tk.BooleanVar(value=False)
        self.unique_routes=tk.BooleanVar(value=False)
        for title,var in [('Só priorizar',self.top_only),('Melhor rota por item',self.unique_routes)]:
            ttk.Checkbutton(tools,text=title,variable=var,command=self.refresh).pack(side='left',padx=4)
        self.sheet_status=tk.StringVar(value='Clique no título de uma coluna para filtrar ou ordenar.')
        ttk.Label(tools,textvariable=self.sheet_status).pack(side='left',padx=8)
        self.total_width=sum(c[2] for c in self.cols);self.row_h=57;self._viewport_key=None;self._viewport_job=None;self.table.bind('<Configure>',lambda e:self.schedule_viewport());self.table.bind('<Map>',lambda e:self.schedule_viewport());self.draw_header();self.header.bind('<Motion>',self.header_hover);self.header.bind('<Button-1>',self.header_click);self.header.bind('<Button-3>',self.header_click);self.header.bind('<Leave>',lambda e:self.hide_tip());self.table.bind('<Double-1>',self.detail);self.table.bind('<Button-1>',self.click_cell);self.table.bind('<MouseWheel>',lambda e:self.table.yview_scroll(-int(e.delta/120),'units'));self.table.bind('<Button-4>',lambda e:self.table.yview_scroll(-3,'units'));self.table.bind('<Button-5>',lambda e:self.table.yview_scroll(3,'units'))
        foot=ttk.Frame(self.page);foot.pack(fill='x',pady=8);self.page_label=tk.StringVar(value='Página 1 / 1');self.page_input=tk.StringVar(value='1')
        self.first_btn=ttk.Button(foot,text='|<',width=4,command=lambda:self.go_page(0));self.first_btn.pack(side='left');self.prev_btn=ttk.Button(foot,text='< Anterior',command=lambda:self.go_page(self.page_index-1));self.prev_btn.pack(side='left',padx=4);ttk.Label(foot,textvariable=self.page_label).pack(side='left',padx=8);self.next_btn=ttk.Button(foot,text='Próxima >',command=lambda:self.go_page(self.page_index+1));self.next_btn.pack(side='left');self.last_btn=ttk.Button(foot,text='>|',width=4,command=lambda:self.go_page(self.page_count()-1));self.last_btn.pack(side='left',padx=4);ttk.Entry(foot,textvariable=self.page_input,width=5).pack(side='left',padx=(10,3));ttk.Button(foot,text='Ir',width=4,command=self.jump_page).pack(side='left')
        ttk.Label(foot,text='Encantamento:').pack(side='left',padx=(12,3));ttk.Combobox(foot,textvariable=self.enchant_filter,values=['Todos','.0','.1','.2','.3','.4'],state='readonly',width=7).pack(side='left');self.enchant_filter.trace_add('write',lambda *a:self.schedule_refresh())
        ttk.Label(foot,text='Qualidade:').pack(side='left',padx=(12,3));ttk.Combobox(foot,textvariable=self.quality_filter,values=['Todas',*QUALITY_LABELS.values()],state='readonly',width=11).pack(side='left');self.quality_filter.trace_add('write',lambda *a:self.schedule_refresh())
        ttk.Label(foot,text='Base:').pack(side='left',padx=(12,3));ttk.Combobox(foot,textvariable=self.depth_filter,values=['Todas','Com ofertas','Livro observado','Compra observada','Captura parcial','Compra parcial','Estimado','Simulação','Não verificado','Informativo'],state='readonly',width=17).pack(side='left');self.depth_filter.trace_add('write',lambda *a:self.schedule_refresh())
        ttk.Label(foot,text='100 por página • Qtd.: editar • Valores: detalhes').pack(side='right')
        ttk.Button(control,text='Colunas ▾',command=self.open_column_menu).pack(side='right',padx=3);ttk.Button(control,text='Saiba mais',command=self.selected_detail).pack(side='right');ttk.Button(control,text='Fontes',command=self.show_sources).pack(side='right',padx=3)
        self.details_page=ttk.Frame(self.host,padding=12);self.details_button=ttk.Button(side,text='Detalhes da operação',style='Nav.TButton',command=lambda:self.show_page('Detalhes'));self.detail_row=None;self.quantity_editor=None;self.local_pending=set();self.local_running=False;self.last_volumes=None;self.live_seed=True;self.live_last=0;self.live_expired_at=0
        self.capture=IntegratedCapture();self.capture.configure_region(self.cfg['servidor']);self.capture_city=tk.StringVar(value='Automática');self.capture_status=tk.StringVar(value='Captura AMA: aguardando identificação automática da cidade')
        capturebar=ttk.Frame(self.page);capturebar.pack(fill='x',before=control,pady=2)
        ttk.Label(capturebar,text='Cidade / mercado:').pack(side='left');self.capture_selector=ttk.Combobox(capturebar,textvariable=self.capture_city,values=['Automática']+CITIES,state='readonly',width=19);self.capture_selector.pack(side='left',padx=4);self.capture_selector.bind('<<ComboboxSelected>>',lambda e:self.confirm_capture())
        self.capture_toggle=ttk.Button(capturebar,text='Pausar',command=self.toggle_capture);self.capture_toggle.pack(side='left',padx=3);ttk.Button(capturebar,text='Registros locais',command=self.show_local).pack(side='left',padx=3)
        self.live_enabled=tk.BooleanVar(value=False);ttk.Checkbutton(capturebar,text='Recalcular ao vivo (opcional)',variable=self.live_enabled).pack(side='left',padx=6)
        ttk.Label(self.page,textvariable=self.capture_status,wraplength=1050).pack(fill='x',before=control,pady=(0,3));self.after(700,self.capture.start);self.after(1500,self.capture_tick)
        from types import SimpleNamespace
        api=SimpleNamespace(db_session=db_session, CITIES=CITIES, CITY_LABEL=CITY_LABEL, UI_FONT=UI_FONT,
                            display_name=display_name, QUALITY_LABELS=QUALITY_LABELS, money=money)
        self.ledger=History(self,api,side)
        from painel_avalon import AvalonPanel
        self.avalon_panel=AvalonPanel(self,side,ROOT)
        from painel_fama import FamePanel
        self.fame_panel=FamePanel(self,side,ROOT)
        # Acesso alternativo mesmo em telas pequenas ou com escala elevada.
        menu=tk.Menu(self);tools_menu=tk.Menu(menu,tearoff=False);tools_menu.add_command(label='Mapas de Avalon',command=self.avalon_panel.open);tools_menu.add_command(label='Fama - sessões',command=self.fame_panel.open);menu.add_cascade(label='Ferramentas',menu=tools_menu);self.configure(menu=menu)
        self.build_auto_chest(side);self.build_system_diagnostics(side);self.update_panel=UpdatePanel(self,side,ROOT);self.build_settings();self.build_daily_tab(None);self.show_page('Mercado');self.render_page();self.after(100,self.poll);self.after(100,self.poll_icons);self.after(150,self.restore_snapshot)
        if self.unknown_bonuses:self.after(200,lambda:messagebox.showwarning('Bônus antigos','Categorias antigas não reconhecidas: '+', '.join(self.unknown_bonuses)))
    def build_auto_chest(self,side):
        self.auto_session=None;self.auto_key=None;self.auto_purchase_tree=None;self.auto_last_rev=-1;self.auto_last_refresh=0;self.auto_chest_stamp=None;self.auto_query_seen=None;self.auto_query_retry_at=0;self.auto_query_busy=False;self.auto_chest_repaint=False;self.auto_started_at=time.time();self.auto_query_data={};self.auto_chest_busy=False;self.auto_chest_queue=queue.Queue();self.auto_chest_generation=0;self._saved_chests={};self._chest_candidate=None;self._chest_read_busy=False;self._chest_read_due=0;self._chest_candidate_server=None
        self.chest_page=ttk.Frame(self.host,padding=14);self.pages['Baú']=self.chest_page
        btn=ttk.Button(side,text='Baú • venda',style='Nav.TButton',command=lambda:self.show_page('Baú'));btn.pack(fill='x',pady=2,before=self.catnav);self.navbuttons['Baú']=btn
        ttk.Label(self.chest_page,text='Baú — três melhores destinos',style='Title.TLabel').pack(anchor='w')
        ttk.Label(self.chest_page,text='Abra um baú no Albion. A captura e a consulta de preços são automáticas quando a cidade é identificada. Compare os valores líquidos de venda por destino.',wraplength=900).pack(fill='x',pady=6)
        bar=ttk.Frame(self.chest_page);bar.pack(fill='x');self.chest_method=tk.StringVar(value='Direta');ttk.Label(bar,text='Venda:').pack(side='left');cb=ttk.Combobox(bar,textvariable=self.chest_method,values=['Direta','Ordem'],state='readonly',width=12);cb.pack(side='left',padx=4);cb.bind('<<ComboboxSelected>>',lambda e:self.auto_chest_refresh(True));ttk.Label(bar,text='Consulta automática ao abrir um baú.').pack(side='left',padx=8);ttk.Button(bar,text='Atualizar preços',command=self.retry_chest_quotes).pack(side='left',padx=4)
        self.chest_status=tk.StringVar(value='Aguardando abertura de baú.');ttk.Label(self.chest_page,textvariable=self.chest_status,wraplength=1000).pack(fill='x',pady=6)
        self.chest_note=tk.StringVar(value='');ttk.Label(self.chest_page,textvariable=self.chest_note,wraplength=1000).pack(fill='x',pady=3)
        style=ttk.Style(self);style.configure('Chest.Treeview',rowheight=34,font=(UI_FONT,10),background='#ffffff',fieldbackground='#ffffff',foreground='#243347',borderwidth=0);style.map('Chest.Treeview',background=[('selected','#246095')],foreground=[('selected','#ffffff')]);style.configure('Chest.Treeview.Heading',font=(UI_FONT,10,'bold'),background='#283e55',foreground='#ffffff',relief='flat');style.map('Chest.Treeview.Heading',background=[('active','#405c77')])
        self.chest_summary=tk.StringVar(value='0 itens');ttk.Label(self.chest_page,textvariable=self.chest_summary,style='Title.TLabel').pack(anchor='w',pady=(6,2))
        self.chest_tree=self.auto_table(self.chest_page,('Item','Qtd.','1º destino','Líquido 1','2º destino','Líquido 2','3º destino','Líquido 3'),(260,70,135,115,135,115,135,115));self.chest_tree.configure(style='Chest.Treeview',selectmode='browse')
        for key in ('Qtd.','Líquido 1','Líquido 2','Líquido 3'):self.chest_tree.column(key,anchor='e',stretch=False)
        self.chest_tree.tag_configure('odd',background='#edf3f8',foreground='#243347');self.chest_tree.tag_configure('even',background='#ffffff',foreground='#243347')
        self.chest_details={};self.chest_detail_text=tk.StringVar(value='Selecione uma linha para ver preço por unidade, idade e validade das cotações.')
        self.chest_tree.bind('<<TreeviewSelect>>',self.show_chest_row)
        ttk.Label(self.chest_page,textvariable=self.chest_detail_text,wraplength=1000,justify='left').pack(fill='x',pady=6)
        ttk.Label(self.chest_page,text='Direta: ordens de compra; sem estoque observado, valor apenas referencial. Ordem: anúncio, venda não garantida. * e ~ indicam referência (qualidade incerta, preço antigo, outro método ou lote não validado). Não é oferta garantida. Preços extremos excluídos. Transporte não descontado.',wraplength=1000).pack(fill='x',pady=6)
    def show_chest_row(self,event=None):
        selected=self.chest_tree.selection()
        self.chest_detail_text.set(self.chest_details.get(selected[0],'Selecione uma linha para ver as cotações.') if selected else 'Selecione uma linha para ver as cotações.')
    def auto_table(self,parent,cols,widths):
        frame=ttk.Frame(parent);frame.pack(fill='both',expand=True,pady=5);t=FilterTable(frame,columns=cols,show='headings');sy=ttk.Scrollbar(frame,command=t.yview);sx=ttk.Scrollbar(frame,orient='horizontal',command=t.xview);sy.pack(side='right',fill='y');sx.pack(side='bottom',fill='x');t.pack(fill='both',expand=True);t.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        for name,w in zip(cols,widths):t.heading(name,text=name);t.column(name,width=w,minwidth=65,anchor='w')
        t.tag_configure('odd',background='#f0d8b2');t.tag_configure('even',background='#e4c49c');t.enable_filters();return t
    def auto_chest_snapshot(self,srv):
        saved=self._saved_chests.get(srv)
        candidate=self._chest_candidate if self._chest_candidate_server==srv else None
        return candidate if candidate and (not saved or candidate[2]>saved[2]) else saved
    def read_chest_async(self,srv):
        if self._chest_read_busy:return
        self._chest_read_busy=True
        def work():
            try:self.auto_chest_queue.put(('saved',0,srv,ama_last_chest(srv)))
            except Exception as ex:self.auto_chest_queue.put(('saved_error',0,srv,str(ex)))
        self.start_local_ui_job(work)
    def auto_chest_refresh(self,force=False):
        if self.auto_chest_busy:return
        srv=self.cfg['servidor'];snap=self.auto_chest_snapshot(srv);method=self.chest_method.get();cfg=dict(self.cfg);prices=getattr(self,'last_prices',{}) if getattr(self,'last_cfg',{}).get('servidor')==srv else {}
        if not snap:
            if srv not in self._saved_chests:
                self.chest_note.set('Lendo o último baú salvo…');self.read_chest_async(srv);return
            if self.auto_chest_stamp!=(srv,'empty'):
                self.auto_chest_stamp=(srv,'empty');self.chest_tree.clear_rows();self.chest_details.clear();self.chest_summary.set('0 itens');self.chest_note.set('Nenhum baú confirmado para esta região.')
            return
        city,guid,stamp,slots=snap
        extra=self.auto_query_data.get(srv);external_books=extra[1] if extra else None
        self.chest_note.set(('PRÉVIA: contêiner ainda não confirmado como baú. ' if guid.startswith('candidato:') else '')+f'Último conteúdo observado: {CITY_LABEL.get(city,city)} • {datetime.fromtimestamp(stamp).strftime("%d/%m %H:%M:%S")} • {len(slots)} espaços. Pode ter mudado; reabra para renovar.')
        signature=(srv,guid,stamp,method,id(getattr(self,'last_prices',None)),id(extra))
        if not force and signature==self.auto_chest_stamp:return
        self.auto_chest_stamp=signature;self.auto_chest_busy=True;self.auto_chest_generation+=1;gen=self.auto_chest_generation;names=dict(self.names)
        if extra:prices=ChainMap(extra[0],prices)
        def work():
            try:
                grouped={}
                for u,i,q,n in slots:
                    u=chest_market_uid(u);grouped[u,i,q]=grouped.get((u,i,q),0)+n
                rows=[];allcfg={**cfg,'cidades_compra':CITIES,'cidades_venda':CITIES}
                quote_snapshot=chest_quote_snapshot(cfg,{u for u,i,q in grouped if u})
                books_by_item=chest_book_snapshot(allcfg,grouped,method,external_books)
                for (u,i,q),n in grouped.items():
                    b=books_by_item.get((u,q))
                    ds=chest_destinations(cfg,u,q,n,prices,method,b,quote_snapshot=quote_snapshot)
                    name=display_name(u,names) if u else f'ID {i} (sem nome confirmado)'
                    cells=[];detail=[]
                    for d in ds:
                        cells.extend((CITY_LABEL.get(d['city'],d['city'])+(' *' if d.get('reference') else ''),('~ ' if d.get('reference') else '')+money(d['net'])))
                        detail.append(f"{CITY_LABEL.get(d['city'],d['city'])}: {money(d['price'],2)}/un • {d['note']} • {quote_age(d['stamp'])} • {d['source']}")
                    cells+=['—']*(6-len(cells))
                    info=name+' • '+str(n)+' un.'+' • '+(' / '.join(detail) if detail else ('Item não identificado no catálogo.' if not u else 'Sem cotação segura nem referência datada nos últimos 90 dias para '+('a qualidade identificada.' if q in range(1,6) else 'este item.')))
                    rows.append((name,n,tuple([name,money(n)]+cells),info))
                rows.sort(key=lambda row:row[0].casefold())
                self.auto_chest_queue.put(('view',gen,srv,rows))
            except Exception as ex:self.auto_chest_queue.put(('error',gen,srv,str(ex)))
        self.start_local_ui_job(work)
    def retry_chest_quotes(self):
        if self.auto_chest_query():
            self.auto_query_retry_at=0
            snap=self.auto_chest_snapshot(self.cfg['servidor'])
            if snap:self.auto_query_seen=(self.cfg['servidor'],snap[1],snap[2])
        else:self.chest_note.set('Consulta indisponível: aguarde a atualização atual ou abra um baú.')
    def auto_chest_query(self,snap=None):
        if self.running or self.local_running or getattr(self,'depth_running',False) or getattr(self,'auto_query_busy',False):return False
        snap=snap if snap is not None else self.auto_chest_snapshot(self.cfg['servidor']);ids={chest_market_uid(u) for u,i,q,n in snap[3] if u} if snap else set()
        if not ids:self.chest_note.set('Nenhum item reconhecido no baú.');return False
        cfg=update_request_config(dict(self.cfg),'Completo');cfg.update(cidades_compra=CITIES,cidades_venda=CITIES,_all_qualities=True,_book_qualities=True);self.auto_query_busy=True;self.chest_note.set('Consultando preços dos itens do baú…');srv=cfg['servidor']
        def work():
            try:
                p,_,_=market(cfg,ids,lambda s:None)
                try:b=fetch_books(cfg,ids)
                except Exception:b=None
                self.auto_chest_queue.put(('query',0,srv,(p,b)))
            except Exception as ex:self.auto_chest_queue.put(('query_error',0,srv,str(ex)))
        threading.Thread(target=work,daemon=True).start();return True
    def begin_auto_trade(self,r):
        key=(self.cfg['servidor'],r.get('key'))
        if self.auto_key==key and self.auto_session:return
        import uuid
        self.auto_key=key;self.auto_session=uuid.uuid4().hex;targets={}
        if r.get('op')=='Revenda':targets={r['uid']:r.get('quality',1)}
        elif r.get('op') in ('Refino','Craft','Refinar + craft'):targets={u:1 for u in r.get('plan',{})}
        self.auto_trade_row=dict(r);self.auto_trade_server=self.cfg['servidor'];self.auto_trade_signature=None
        self.capture.request_tracking(self.auto_session,targets,self.auto_trade_server,(time.time(),json.dumps(r,default=str)))
    def build_auto_purchases(self,parent,r):
        self.begin_auto_trade(r);self.auto_purchase_status=tk.StringVar(value='Aguardando compra confirmada.');self.auto_purchase_total=tk.StringVar(value='');self.auto_purchase_profit=tk.StringVar(value='')
        ttk.Label(parent,text='Compras realizadas • histórico acumulado',style='DetailSection.TLabel').pack(anchor='w')
        ttk.Label(parent,text='Compras confirmadas com ID exato da oferta são registradas mesmo fora dos detalhes; se houver um único item-alvo, usa a operação aberta como vínculo quando a resposta indicar sucesso. Preço não identificado fica em branco e impede calcular o lucro do lote. Não registra uma compra apenas por evento de inventário.',wraplength=1000).pack(fill='x',pady=4)
        ttk.Label(parent,textvariable=self.auto_purchase_status,wraplength=1000).pack(fill='x',pady=5)
        ttk.Label(parent,textvariable=self.auto_purchase_total,font=(UI_FONT,13,'bold'),wraplength=1000).pack(fill='x',pady=5)
        ttk.Label(parent,textvariable=self.auto_purchase_profit,wraplength=1000).pack(fill='x',pady=5)
        self.auto_purchase_tree=self.auto_table(parent,('Data e hora','Item','Qualidade','Cidade','Qtd.','Preço/un.','Gasto','Vínculo'),(155,220,100,105,65,110,115,180));self.auto_trade_signature=None;self.auto_purchase_refresh(True)
    def auto_purchase_refresh(self,force=False):
        if not self.auto_session or self.auto_purchase_tree is None or not self.auto_purchase_tree.winfo_exists():return
        if not self.capture.lock.acquire(blocking=False):return
        try:
            a=self.capture.actions;a.expire_purchases(time.time());status=a.purchase_state
        finally:self.capture.lock.release()
        self.auto_purchase_status.set(status)
        if self.auto_trade_server!=self.cfg['servidor']:self.auto_purchase_profit.set('Região alterada. Feche os detalhes para iniciar outra operação.');return
        sig=(getattr(self.capture.actions,'trade_revision',0),id(getattr(self,'last_prices',None)),self.auto_session)
        if not force and sig==self.auto_trade_signature:return
        if self.__dict__.get('_purchase_loading',False):return
        self.auto_trade_signature=sig;self._purchase_loading=True
        r=self.auto_trade_row;server=self.auto_trade_server;session=self.auto_session
        cfg=dict(self.cfg);prices=self.__dict__.get('last_prices',{}) if self.__dict__.get('last_cfg',{}).get('servidor')==server else {}
        names=self.names
        def work():
            try:
                with db_session() as db:records=hist.purchases(db,server,r)
                summary,_=totals(records);total=-summary['cash']/10000
                qty=sum(t['qty'] for t in records);unknown=sum(t['qty'] for t in records if t['raw'] is None)
                rows=[]
                for i,t in enumerate(records):
                    a=hist.amounts(t);link=('Oferta '+t['oid']) if t['oid'] and t['raw'] is not None else t['origin']
                    rows.append((datetime.fromtimestamp(t['seen']).strftime('%d/%m/%Y %H:%M:%S'),
                        display_name(t['uid'],names),QUALITY_LABELS.get(t['quality'],t['quality']),
                        CITY_LABEL.get(t['city'],t['city']),money(t['qty']),fmt(t['raw']),fmt(-a['cash'] if a else None),link))
                text=f'{qty:,} unidades registradas • gasto identificado: {money(total,2)} pratas'+(f' • {unknown} un. sem preço identificado' if unknown else (f' • custo médio {money(total/qty,2)}/un.' if qty and r.get('op')=='Revenda' else ''))
                if not qty:profit_text='Nenhuma compra registrada para esta seleção.'
                elif unknown:profit_text='Lucro do lote indisponível: há compras registradas sem preço identificado.'
                elif r.get('op')!='Revenda':profit_text='Gasto com insumos registrado. Lucro de fabricação depende da produção, taxas e retorno efetivos; não calculado como lucro real.'
                elif any(t['session']!=session for t in records):profit_text='Total histórico do item e qualidade, em todas as cidades. Pode incluir unidades já vendidas. Consulte Histórico para ver entradas e saídas.'
                else:
                    u=r['uid'];q=r.get('quality',1);method=r.get('method');allcfg={**cfg,'cidades_compra':CITIES,'cidades_venda':CITIES}
                    b=local_books(allcfg,[u],q) if method=='Direta' else None
                    ds=ama_destinations(cfg,u,q,qty,prices,method,b,limit=None);d=next((x for x in ds if x['city']==r.get('dest')),None)
                    if d:
                        trans=cfg['transporte_un']*qty;profit=d['net']-total-trans
                        profit_text=f"Destino: {CITY_LABEL.get(d['city'],d['city'])} • venda líquida prevista: {money(d['net'],2)} • transporte configurado: {money(trans,2)}\nLucro previsto: {money(profit,2)} pratas • {d['note']}. Lucro realizado somente após venda efetiva."
                    else:profit_text='Destino planejado sem cotação válida para o lote. Nenhum lucro presumido.'
                self.messages.put(('purchase_view',(sig,rows,text,profit_text,None)))
            except Exception as exc:self.messages.put(('purchase_view',(sig,[],None,None,str(exc))))
        self.start_local_ui_job(work)

    def apply_purchase_view(self,data):
        self._purchase_loading=False
        sig,rows,total,profit,error=data
        if self.auto_session!=sig[2] or self.auto_purchase_tree is None or not self.auto_purchase_tree.winfo_exists():return
        if error:
            self.auto_purchase_status.set('Leitura temporariamente indisponível: '+error[:120]);self.auto_trade_signature=None;return
        tree=self.auto_purchase_tree;tree.clear_rows()
        for i,row in enumerate(rows):tree.insert('','end',values=row,tags=('odd' if i%2 else 'even',))
        self.auto_purchase_total.set(total);self.auto_purchase_profit.set(profit)

    def auto_tick(self,rev,revision,status,candidate):
        srv=self.cfg['servidor'];self._chest_candidate=candidate;self._chest_candidate_server=srv
        if self.auto_page in ('Histórico','Vendas') and revision!=getattr(self,'ledger_revision',0) and not _CACHE_LOCK.locked():
            try:
                self.ledger.refresh()
                self.ledger_revision=revision
            except sqlite3.Error as exc:
                self.ledger.summary.set('Histórico temporariamente indisponível: '+str(exc))
        if self.chest_status.get()!=status:self.chest_status.set(status)
        while True:
            try:kind,gen,srv,value=self.auto_chest_queue.get_nowait()
            except queue.Empty:break
            if kind in ('saved','saved_error'):
                self._chest_read_busy=False
                if kind=='saved':
                    old=self._saved_chests.get(srv)
                    self._saved_chests[srv]=value
                    if srv==self.cfg['servidor'] and (old!=value or self.auto_chest_stamp is None):
                        self.auto_chest_repaint=True
                else:self.chest_note.set('Leitura do baú indisponível; nova tentativa automática.')
                continue
            if kind.startswith('query'):
                self.auto_query_busy=False
                if srv==self.cfg['servidor']:
                    if kind=='query_error':
                        self.auto_query_seen=None;self.auto_query_retry_at=time.monotonic()+60
                        self.chest_note.set('Consulta falhou; nova tentativa em 60 s. '+value[:150])
                    else:self.auto_query_data[srv]=value;self.auto_chest_stamp=None;self.auto_chest_repaint=True
                continue
            self.auto_chest_busy=False
            if gen!=self.auto_chest_generation or srv!=self.cfg['servidor']:continue
            if kind=='error':self.chest_note.set('Não foi possível comparar: '+value[:150]);self.auto_chest_stamp=None;continue
            if self.auto_page!='Baú':
                self._chest_ready=(gen,srv,value)
                continue
            self._chest_ready=None
            self.chest_tree.clear_rows()
            self.chest_details.clear();self.chest_summary.set(f'{len(value)} linhas de itens  |  {money(sum(r[1] for r in value))} unidades  |  {sum(r[2][2]!="—" for r in value)} com destino ou referência')
            for i,(_,n,row,info) in enumerate(value):
                iid=self.chest_tree.insert('','end',values=row,tags=('odd' if i%2 else 'even',));self.chest_details[iid]=info
            self.show_chest_row()
        if self.auto_page=='Baú' and self.auto_chest_repaint and not self.auto_chest_busy:
            self.auto_chest_repaint=False;self.auto_chest_refresh(True)
        now=time.monotonic();changed=rev!=self.auto_last_rev;self.auto_last_rev=rev
        if (changed or now>=self._chest_read_due) and not self._chest_read_busy:
            self._chest_read_due=now+30;self.read_chest_async(self.cfg['servidor'])
        if changed or now-self.auto_last_refresh>=5:
            self.auto_last_refresh=now
            snap=self.auto_chest_snapshot(self.cfg['servidor'])
            if self.auto_page=='Baú':self.auto_chest_refresh(force=False)
            if snap and snap[2]>=self.auto_started_at and any(u for u,i,q,n in snap[3]):
                sig=(self.cfg['servidor'],snap[1],snap[2])
                if sig!=self.auto_query_seen and now>=self.auto_query_retry_at and self.auto_chest_query(snap):self.auto_query_seen=sig
        if self.auto_page=='Detalhes' and self.auto_session and getattr(self,'detail_tab_label',None)=='Compras realizadas':
            self.auto_purchase_refresh(force=False)

    def build_system_diagnostics(self,side):
        page=ttk.Frame(self.host,padding=14);self.pages['Diagnóstico']=page
        btn=ttk.Button(side,text='Diagnóstico',style='Nav.TButton',command=lambda:(self.show_page('Diagnóstico'),self.refresh_system_diagnostics()))
        btn.pack(fill='x',pady=2,before=self.catnav);self.navbuttons['Diagnóstico']=btn
        ttk.Label(page,text='Diagnóstico do sistema',style='Title.TLabel').pack(anchor='w')
        ttk.Label(page,text='Verifique as dependências e o funcionamento da captura. Nenhum pacote ou dado pessoal é enviado.',wraplength=900).pack(anchor='w',pady=(4,12))
        tools=ttk.Frame(page);tools.pack(fill='x',pady=4)
        ttk.Button(tools,text='Verificar novamente',command=self.refresh_system_diagnostics).pack(side='left')
        ttk.Button(tools,text='Instalar Npcap (site oficial)',command=lambda:__import__('webbrowser').open('https://npcap.com/#download')).pack(side='left',padx=6)
        ttk.Button(tools,text='Testar API principal',command=self.test_system_api).pack(side='left',padx=6)
        ttk.Button(tools,text='Fontes da última atualização',command=self.show_sources).pack(side='left',padx=6)
        ttk.Button(tools,text='Copiar diagnóstico de eventos',command=self.copy_action_report).pack(side='left',padx=6)
        self.system_diag_text=tk.Text(page,wrap='word',height=15,bg='#f0d8b2',fg='#392719',font=(UI_FONT,11),padx=12,pady=10);self.system_diag_text.pack(fill='both',expand=True,pady=8);self.system_diag_text.configure(state='disabled')
        self.system_api_result=tk.StringVar(value='API principal: ainda não testada nesta janela.')
        ttk.Label(page,textvariable=self.system_api_result,wraplength=900).pack(fill='x',pady=6)
        self._system_diag_busy=False;self._system_api_busy=False
    def copy_action_report(self):
        if self.__dict__.get('_action_copy_busy',False):return
        self._action_copy_busy=True;capture=self.capture;messages=self.messages
        def work():
            try:messages.put(('action_report',capture.action_report()))
            except Exception as ex:messages.put(('action_report_error',str(ex)))
        self.start_local_ui_job(work)
    def refresh_system_diagnostics(self):
        if self._system_diag_busy:return
        self._system_diag_busy=True
        timing=f'Interface — maior atraso observado nesta sessão: {self._ui_peak*1000:.0f} ms; durante atualização: {self._update_ui_peak*1000:.0f} ms. (Inclui atrasos do sistema/Windows.)\nOperações em memória: {len(self.rows):,}; resultados filtrados: {len(self.filtered):,}.'
        result=queue.Queue()
        def work():
            try:
                checks=installation_checks();lines=[f'{k}: {"OK" if v["ok"] else "FALHA"} — {v["detail"]}' for k,v in checks.items()]
                lines+=['',f'Python {sys.version.split()[0]} • {sys.executable}','Driver: '+network_driver_check()]
                try:
                    with db_session() as db:db.execute('SELECT 1').fetchone()
                    lines+=['Banco SQLite: acesso local OK']
                except Exception as ex:lines+=['Banco SQLite: falha — '+str(ex)]
                status,packets,n,last,rejected,enc=self.capture.snapshot()
                ui_log=ROOT/'ama_ui_errors.log'
                if ui_log.exists():
                    with ui_log.open('rb') as file:
                        file.seek(max(0,ui_log.stat().st_size-2000));lines+=['','Últimos erros da interface:',file.read().decode('utf-8','replace')]
                lines+=['',timing,'','Captura AMA: '+status,f'Pacotes recebidos: {packets} | Ofertas processadas: {n}',f'Rejeitadas: {rejected} | Mensagens cifradas: {enc}', 'Última oferta: '+(datetime.fromtimestamp(last).strftime('%d/%m/%Y %H:%M:%S') if last else 'nenhuma nesta sessão'), '', 'Se os pacotes aumentam mas as ofertas não, atravesse um portal para identificar a cidade e consulte o mercado. A captura não lê mensagens cifradas.','A coleta automática de baús e compras ainda não foi validada.','',self.capture.action_report()]
            except Exception as ex:lines=['Falha no diagnóstico: '+str(ex)]
            result.put('\n'.join(lines))
        def poll():
            try:txt=result.get_nowait()
            except queue.Empty:self.after(150,poll);return
            self._system_diag_busy=False;self.system_diag_text.configure(state='normal');self.system_diag_text.delete('1.0','end');self.system_diag_text.insert('end',txt);self.system_diag_text.configure(state='disabled')
        threading.Thread(target=work,daemon=True).start();self.after(150,poll)
    def test_system_api(self):
        if self._system_api_busy:return
        self._system_api_busy=True;self.system_api_result.set('API principal: testando consulta pública...');result=queue.Queue();region=self.cfg.get('servidor','west')
        def work():
            try:
                if region not in ('west','east','europe'):raise ValueError('Região inválida')
                r=requests.get(f'https://{region}.albion-online-data.com/api/v2/stats/prices/T4_ORE.json',params={'locations':'Martlock','qualities':'1'},timeout=(5,12));r.raise_for_status();data=r.json()
                if not isinstance(data,list):raise ValueError('Formato inesperado')
                result.put(f'API principal: HTTP {r.status_code}; {len(data)} registros retornados. Isso não garante que os preços sejam recentes.')
            except Exception as ex:result.put('API principal: consulta não concluída — '+str(ex)[:170])
        def poll():
            try:txt=result.get_nowait()
            except queue.Empty:self.after(150,poll);return
            self._system_api_busy=False;self.system_api_result.set(txt)
        threading.Thread(target=work,daemon=True).start();self.after(150,poll)

    def start_local_ui_job(self,work):
        # These workers perform local, finite reads/formatting only. Keep their
        # handles so a normal exit can let SQLite release its file handles.
        jobs=[t for t in self.__dict__.get('_local_ui_jobs',[]) if t.is_alive()]
        worker=threading.Thread(target=work,daemon=True)
        jobs.append(worker);self._local_ui_jobs=jobs;worker.start()

    def close(self):
        if self._closing or getattr(self,'_update_installing',False):return
        if hasattr(self,'update_panel'):
            if self.update_panel.on_close():return
            self.update_panel.cancel.set()
        self._closing=True
        if hasattr(self,'avalon_panel'):self.avalon_panel.shutdown()
        if hasattr(self,'fame_panel'):self.fame_panel.shutdown()
        if self.__dict__.get('_filter_cancel',None) is not None:self._filter_cancel.set()
        if self.__dict__.get('_snapshot_cancel') is not None:self._snapshot_cancel.set()
        self.capture.stop();_CANCEL.set();self.icon_pool.shutdown(wait=False,cancel_futures=True)
        # Coordinate finite local reads before destroying Tk. Do not wait
        # indefinitely for I/O or for external HTTP requests.
        end=time.monotonic()+1.5
        for job in self.__dict__.get('_local_ui_jobs',[]):
            if job.is_alive():job.join(max(0.,end-time.monotonic()))
        cancel_tk_timers(self.tk)
        self.destroy()
    def request_capture_control(self,action,*args):
        # Capture may be holding its mutex while committing a confirmed trade.
        # Never wait for that mutex in a Tk callback; process commands in order.
        commands=self.__dict__.get('_capture_commands')
        if commands is None:commands=self._capture_commands=queue.Queue()
        if action is not None:commands.put((action,args))
        if self.__dict__.get('_capture_control_busy',False):return
        self._capture_control_busy=True
        capture=self.capture;messages=self.messages
        def work():
            try:
                while True:
                    try:fn,values=commands.get_nowait()
                    except queue.Empty:break
                    getattr(capture,fn)(*values)
                    if fn=='set_context' or (fn=='set_enabled' and values[0]):capture.start()
            except Exception as ex:messages.put(('capture_control_error',str(ex)))
            finally:messages.put(('capture_control_done',None))
        self.start_local_ui_job(work)

    def confirm_capture(self):
        city=self.capture_city.get();self.request_capture_control('set_context',self.cfg['servidor'],city if city in CITIES else None)
    def pause_capture(self):
        self.request_capture_control('set_enabled',False);self._capture_enabled_ui=False;self.capture_city.set('Automática');self.capture_toggle.configure(text='Retomar')
    def toggle_capture(self):
        if self.__dict__.get('_capture_enabled_ui',True):self.pause_capture()
        else:
            self.request_capture_control('set_enabled',True);self._capture_enabled_ui=True;self.capture_city.set('Automática');self.capture_toggle.configure(text='Pausar')
    def capture_tick(self):
        try:self._capture_tick()
        except Exception:self.record_ui_error('Captura / interface')
        finally:self.after(1500,self.capture_tick)

    def _capture_tick(self):
        if getattr(self,'_update_installing',False):return
        frame=self.capture.ui_snapshot(self.cfg['servidor'])
        if frame is None:return
        ctx,source,enabled,status,packets,n,last,rejected,enc,unique,changes,rev,revision,chest_state,candidate=frame
        city=ctx[1] if ctx else 'Automática'
        if self.capture_city.get()!=city:self.capture_city.set(city)
        if not self.__dict__.get('_capture_control_busy',False):
            self._capture_enabled_ui=enabled;self.capture_toggle.configure(text='Pausar' if enabled else 'Retomar')
        label=ctx[0]+' / '+CITY_LABEL.get(ctx[1],ctx[1]) if ctx else 'Sem cidade identificada'
        self.capture_status.set(f'{label} • {source} | {packets} pacotes | {n} ofertas | {unique} itens únicos | {rejected} ignoradas | {enc} mensagens cifradas | '+status)
        self.local_pending.update(changes)
        if self.local_pending and self.last_volumes is None and not self.running:self.freshness.set('Captura salva • faça uma atualização completa para iniciar recálculos ao vivo')
        try:self.auto_tick(rev,revision,chest_state,candidate)
        except Exception as ex:self.chest_status.set('Acompanhamento indisponível: '+str(ex)[:140])
        if self.live_enabled.get() and self.auto_page in ('Mercado','Detalhes') and self.state()!='iconic' and not self.running and not self.local_running and not getattr(self,'auto_query_busy',False) and not getattr(self,'depth_running',False) and self.quantity_editor is None and self.last_volumes is not None and self.rows and getattr(self,'last_cfg',{}).get('servidor')==self.cfg['servidor'] and not self.__dict__.get('_filter_running',False) and time.monotonic()-self.live_last>=30:
            if self.local_pending or self.live_seed or time.monotonic()-self.live_last>=180:self.start_local_refresh()
    def start_local_refresh(self):
        self.local_running=True;self.live_last=time.monotonic();changed=set(self.local_pending);self.local_pending.clear();seed=self.live_seed;self.live_seed=False
        cfg=dict(self.last_cfg);prices=self.last_prices;vols=self.last_volumes
        old_rows=self.rows;old_previous=self.previous
        check_expiry=seed or time.monotonic()-self.live_expired_at>=180
        if check_expiry:self.live_expired_at=time.monotonic()
        def work():
            try:
                recipes,_=catalog()
                if seed:changed.update(u for u,c,q,f in local_price_records(cfg))
                p,touched=live_merge(cfg,prices,changed,check_expiry=check_expiry);touched={u for u in touched if any(any(p.get((u,c),{}).get(f)!=prices.get((u,c),{}).get(f) for f in ('display_quotes','sell_price_min','buy_price_max','sell_price_min_state','buy_price_max_state','reference','quality_quotes')) for c in CITIES)};targets=affected_products(recipes,touched)
                rows=analyze(cfg,recipes,p,vols,targets=sorted(targets)) if targets else []
                if rows and changed:
                    # Only local snapshots, no API request during capture.
                    automatic_depth({**cfg,'auto_orderbook_items':min(20,cfg['auto_orderbook_items'])},rows,p,fetch=lambda c,ids,progress:all_local_books(c,ids,range(1,6) if c.get('_book_qualities') else (1,)))
                    for r in rows:
                        if r.get('depth')=='Não verificado':r['depth']='Estimado';r['validation']='Cotações reais; captura parcial insuficiente para validar o lote. '+('; '.join(r.get('risk_notes',[])))
                if targets:
                    manual={r['key']:r['qty'] for r in old_rows if r['uid'] in targets and (r.get('depth')=='Simulação' or 'quantidade manual' in r.get('validation',''))}
                    for row in rows:
                        q=manual.get(row['key'])
                        if q:
                            try:row.update(simulate_quantity(cfg,row,q));dm.assess(row,cfg,time.time())
                            except ValueError:pass
                    merged=[r for r in old_rows if r['uid'] not in targets]+rows
                    previous={k:v for k,v in old_previous.items() if k.split('|',1)[0] not in targets}
                else:merged=old_rows;previous=old_previous
                self.messages.put(('live',(prices,p,targets,rows,changed,merged,previous)))
            except Exception as ex:self.messages.put(('live_error',(changed,str(ex))))
        threading.Thread(target=work,daemon=True).start()
    def show_local(self):
        win=tk.Toplevel(self);win.title('Captura local AMA — preços observados');win.geometry('1050x580')
        ttk.Label(win,text='Cidade detectada automaticamente por mudança de região ou mercado identificado. Sem identificação, nenhuma cidade é presumida. Dados locais não são enviados a ninguém.').pack(anchor='w',padx=8,pady=6)
        history=tk.BooleanVar(value=False);ttk.Checkbutton(win,text='Mostrar histórico de observações (inclui preços anteriores)',variable=history).pack(anchor='w',padx=8)
        text=tk.Text(win,wrap='none',bg='#f0d8b2',fg='#392719');text.pack(fill='both',expand=True,padx=8,pady=4)
        result=queue.Queue();busy=[False]
        def update():
            if not win.winfo_exists():return
            try:
                mode,server,rows,error=result.get_nowait();busy[0]=False
                if mode==history.get() and server==self.cfg['servidor']:
                    text.configure(state='normal');text.delete('1.0','end')
                    if error:text.insert('end',error)
                    else:
                        lines=[('Últimas 300 observações arquivadas' if mode else 'Últimas 300 ofertas únicas')+' | preço em prata | horário local\n']
                        lines.extend(f'{u} | {c} | Q{q} | {side} | {p:,.2f} | qtd {a} | {datetime.fromtimestamp(t):%d/%m %H:%M:%S} | {cs}' for u,c,q,side,p,a,t,cs in rows)
                        if not rows:lines.append('Nenhuma oferta válida capturada até agora. Confira a cidade, Npcap e o contador de pacotes.')
                        text.insert('end','\n'.join(lines))
                    text.configure(state='disabled')
            except queue.Empty:pass
            if not busy[0]:
                mode=history.get();server=self.cfg['servidor'];busy[0]=True
                def work():
                    try:
                        tab='ama_capture_history' if mode else 'ama_capture_orders'
                        with db_session() as db:
                            rows=db.execute('SELECT uid,city,quality,side,price,amount,seen,city_source FROM '+tab+' WHERE server=? ORDER BY seen DESC LIMIT 300',(server,)).fetchall()
                        result.put((mode,server,rows,None))
                    except Exception as ex:result.put((mode,server,[],str(ex)))
                threading.Thread(target=work,daemon=True).start()
            win.after(2000,update)
        update()
    def show_page(self,name):
        for n,p in self.pages.items():
            p.pack_forget();self.navbuttons[n].configure(style='Active.Nav.TButton' if n==name else 'Nav.TButton')
        self.pages[name].pack(fill='both',expand=True);self.auto_page=name
        if name=='Baú':
            ready=self.__dict__.get('_chest_ready',None)
            if ready and ready[1]==self.cfg['servidor']:
                gen,srv,value=ready;self._chest_ready=None;self.auto_chest_queue.put(('view',gen,srv,value))
            else:self.auto_chest_refresh(True)
        if name in ('Histórico','Vendas'):
            self.ledger.refresh()
            self.ledger_revision=getattr(self.capture.actions,'trade_revision',0)
        if name=='Detalhes' and self.auto_session:self.auto_purchase_refresh(True)
    def scroll_x(self,*args):
        self.header.xview(*args);self.table.xview(*args);self.hide_tip()
    def draw_header(self):
        self.header.delete('all')
        # Gold/parchment inset framed by muted metal, inspired by the game UI.
        x=0
        for k,label,w in self.cols:
            self.header.create_rectangle(x,0,x+w,38,fill='#514238',outline='#a58b61')
            for yy in range(5,33):
                t=(yy-5)/27; color='#%02x%02x%02x'%tuple(round(a+(b-a)*t) for a,b in zip((246,219,170),(188,148,98)))
                self.header.create_line(x+3,yy,x+w-3,yy,fill=color)
            self.header.create_line(x+3,5,x+w-3,5,fill='#fff0cb');self.header.create_line(x+3,33,x+w-3,33,fill='#3d3029')
            self.header.create_text(x+7,19,text=label,anchor='w',fill='#382719',font=(UI_FONT,10,'bold'))
            active=k in self.sheet.rules
            self.header.create_rectangle(x+w-58,8,x+w-27,30,fill='#205541' if active else '#fff0cb',outline='#735839')
            self.header.create_text(x+w-42,19,text=self.sheet.mark(k),fill='white' if active else '#493525',font=(UI_FONT,11,'bold'))
            if k!='uid':
                self.header.create_rectangle(x+w-23,9,x+w-5,29,fill='#e8cc9a',outline='#9d8059');self.header.create_text(x+w-14,19,text='−',fill='#493525',font=(UI_FONT,12,'bold'))
            else:self.header.create_text(x+w-14,19,text='≡',fill='#493525',font=(UI_FONT,11,'bold'))
            x+=w
        self.header.configure(scrollregion=(0,0,self.total_width,38))
    def set_hidden_columns(self,hidden):
        allowed={k for k,_,_ in self.all_cols if k!='uid'};self.hidden_columns=set(hidden)&allowed
        self.cols=[c for c in self.all_cols if c[0] not in self.hidden_columns];self.total_width=sum(c[2] for c in self.cols)
        offset=self.table.yview()[0];self.hide_tip();self.draw_header();self.render_page();self.table.yview_moveto(offset);self.scroll_x('moveto',0)
        self.cfg['hidden_columns']=sorted(self.hidden_columns)
        try:save(CONFIG,self.cfg)
        except OSError as ex:self.status.set('Colunas alteradas, mas não foi possível salvar: '+str(ex))
    def toggle_column(self,key):
        if key=='uid':return
        self.set_hidden_columns(self.hidden_columns^{key})
    def open_column_menu(self,event=None):
        self.hide_tip();old=getattr(self,'column_menu',None)
        if old is not None:old.destroy()
        menu=self.column_menu=tk.Menu(self,tearoff=False);menu.add_command(label='Mostrar todas as colunas',command=lambda:self.set_hidden_columns(set()));menu.add_separator()
        vars=self.column_menu_vars=[]
        for key,label,_ in self.all_cols:
            v=tk.BooleanVar(master=self,value=key not in self.hidden_columns);vars.append(v);menu.add_checkbutton(label=label,variable=v,state='disabled' if key=='uid' else 'normal',command=lambda k=key:self.toggle_column(k))
        try:menu.tk_popup(event.x_root if event else self.header.winfo_rootx()+15,event.y_root if event else self.header.winfo_rooty()+38)
        finally:menu.grab_release()
    def header_click(self,event):
        x=self.header.canvasx(event.x);edge=0
        for key,_,w in self.cols:
            if edge<=x<edge+w:
                if getattr(event,'num',1)==3 or key=='uid' and x>=edge+w-26:self.open_column_menu(event)
                elif x>=edge+w-26:self.toggle_column(key)
                else:
                    self.hide_tip()
                    self.open_market_filter(key,event.x_root,self.header.winfo_rooty()+38)
                break
            edge+=w
    def open_market_filter(self,key,x,y):
        if self.__dict__.get('_filter_running',False):
            self.sheet_status.set('Aguarde o filtro atual terminar; a interface continua disponível.')
            return
        title=dict((k,l) for k,l,_ in self.all_cols)[key]
        if len(self.sheet_rows)<3000:
            self.sheet.popup(self,key,title,self.sheet_rows,x,y,self.sheet_changed);return
        self._choice_generation=self.__dict__.get('_choice_generation',0)+1
        seq=self._choice_generation;gen=self.__dict__.get('_filter_generation',0)
        view=MarketView(self.names,self.__dict__.get('last_prices',{}),self.previous)
        filters=Filters(view.sheet_labels);filters.rules=dict(self.sheet.rules);filters.order=self.sheet.order
        data=self.sheet_rows
        self.sheet_status.set('Preparando valores da coluna '+title+'…')
        if self.__dict__.get('_choice_running',False):
            self._choice_pending=(seq,gen,key,title,x,y,filters,data);return
        self._choice_pending=(seq,gen,key,title,x,y,filters,data)
        self.start_choice_worker()

    def start_choice_worker(self):
        if self.__dict__.get('_choice_running',False) or self.__dict__.get('_choice_pending',None) is None:return
        seq,gen,key,title,x,y,filters,data=self._choice_pending;self._choice_pending=None;self._choice_running=True
        def work():
            try:options=filters.choices(data,key);error=None
            except Exception as exc:options=[];error=str(exc)
            self.messages.put(('filter_choices',(seq,gen,key,title,x,y,options,error)))
        threading.Thread(target=work,daemon=True).start()

    def hide_tip(self):
        if self.tip_job:self.after_cancel(self.tip_job);self.tip_job=None
        if self.tip:self.tip.destroy();self.tip=None
        self.tip_key=None
    def header_hover(self,event):
        x=self.header.canvasx(event.x);edge=0;key=None
        for k,_,w in self.cols:
            edge+=w
            if x<edge:key=k;break
        if key==self.tip_key:return
        self.hide_tip();self.tip_key=key
        if key:
            xx,yy=event.x_root,event.y_root
            self.tip_job=self.after(350,lambda:self.show_tip(key,xx,yy))
    def show_tip(self,key,x,y):
        self.tip_job=None;self.tip=tk.Toplevel(self);self.tip.wm_overrideredirect(True);self.tip.wm_geometry(f'+{max(0,min(x+10,self.winfo_screenwidth()-370))}+{max(0,min(y+20,self.winfo_screenheight()-150))}');tk.Label(self.tip,text=self.headers.get(key,'')+'\n\nClique no título para filtrar ou ordenar. − oculta a coluna. Clique direito para mostrar colunas.' if key!='uid' else self.headers.get(key,'')+'\n\nClique no título para filtrar. ≡ escolhe colunas visíveis.',bg='#f5dfb9',fg='#382719',relief='solid',borderwidth=1,wraplength=335,justify='left',padx=10,pady=8).pack()
    def page_count(self):return max(1,math.ceil(len(self.filtered)/PAGE_SIZE))
    def go_page(self,n):self.page_index=max(0,min(n,self.page_count()-1));self.render_page()
    def jump_page(self):
        try:self.go_page(int(self.page_input.get())-1)
        except ValueError:self.page_input.set(str(self.page_index+1))
    def select_row(self,event):
        i=int(self.table.canvasy(event.y)//self.row_h)
        if 0<=i<len(self.visible):
            self.selected_index=i;self.table.delete('selection');self.table.create_rectangle(1,i*self.row_h+1,self.total_width-1,(i+1)*self.row_h-1,outline='#b68b48',width=2,tags='selection')
    def request_tree_icon(self,uid,node):
        if uid in self.images:
            self.category_tree.item(node,image=getattr(self,'category_photos',{}).get(uid,self.images[uid]));return
        self.tree_icon_slots.setdefault(uid,set()).add(node)
        self.queue_icon(uid)
    def request_icon(self,uid,x,y,placeholder=True):
        if uid in self.images:self.table.create_image(x,y,image=self.images[uid],anchor='w');return
        # Placeholder discreto e identificável enquanto o render não chega.
        if placeholder:self.table.create_text(x+18,y,text='◇' if enchant_level(uid) else '·',fill='#917856',font=(UI_FONT,14,'bold'))
        if uid in self.icon_failed:return
        self.image_slots.setdefault(uid,[]).append((x,y));self.queue_icon(uid)
    def queue_icon(self,uid):
        if uid in self.icon_pending or uid in self.icon_failed:return
        self.icon_pending.add(uid)
        def fetch():
            try:
                ICON_DIR.mkdir(exist_ok=True);path=ICON_DIR/(re.sub(r'[^A-Za-z0-9_@.-]','_',uid)+'.png')
                def valid(data):
                    if not data.startswith(b'\x89PNG\r\n\x1a\n'):return False
                    if Image is not None:
                        try:
                            with Image.open(BytesIO(data)) as im:im.verify()
                        except Exception:return False
                    return True
                if path.exists():
                    data=path.read_bytes()
                    if valid(data):self.icon_messages.put((uid,data));return
                    path.unlink(missing_ok=True)
                for candidate,extra in [(c,{}) for c in render_ids(uid)]+([(uid.split('@')[0],{'enchantment':enchant_level(uid)})] if enchant_level(uid) else []):
                    try:
                        url='https://render.albiononline.com/v1/item/'+quote(candidate,safe='@_')+'.png'
                        resp=requests.get(url,params={'size':64,'quality':1,**extra},timeout=(5,12));resp.raise_for_status();data=resp.content
                        if not valid(data):continue
                        if candidate==uid and not extra:path.write_bytes(data)
                        self.icon_messages.put((uid,data));return
                    except (requests.RequestException,ValueError,OSError):continue
                self.icon_messages.put((uid,None))
            except Exception:self.icon_messages.put((uid,None))
        self.icon_pool.submit(fetch)
    def poll_icons(self):
        category_retry=False;deadline=time.perf_counter()+.012
        try:
            for _ in range(12):
                if time.perf_counter()>deadline:break
                uid,data=self.icon_messages.get_nowait();self.icon_pending.discard(uid)
                if data is None:
                    self.icon_failed.add(uid);self.image_slots.pop(uid,None)
                    if self.rows and uid in self.category_assets.values():category_retry=True
                    continue
                try:
                    if Image is not None:
                        im=Image.open(BytesIO(data)).convert('RGBA');im.thumbnail((36,36));photo=ImageTk.PhotoImage(im,master=self)
                        small=im.copy();small.thumbnail((22,22));tree_photo=ImageTk.PhotoImage(small,master=self)
                    else:
                        photo=tk.PhotoImage(data=data,master=self)
                        if max(photo.width(),photo.height())>44:photo=photo.subsample(math.ceil(max(photo.width(),photo.height())/36))
                        tree_photo=photo.subsample(2)
                    if not hasattr(self,'category_photos'):self.category_photos={}
                    self.images[uid]=photo
                    for node in self.tree_icon_slots.pop(uid,set()):
                        self.category_photos[uid]=tree_photo;self.category_tree.item(node,image=tree_photo)
                    for x,y in self.image_slots.pop(uid,[]):self.table.create_image(x,y,image=photo,anchor='w')
                    if len(self.images)>1800:
                        for old in list(self.images):
                            if old not in self.current_icons and old not in self.category_assets.values():self.images.pop(old);break
                except Exception:self.icon_failed.add(uid)
        except queue.Empty:pass
        if category_retry:self.update_category_icons()
        self.after(100,self.poll_icons)
    def city_cell(self,citylist,x,y,w):
        if not citylist:self.table.create_text(x+8,y,text='—',anchor='w',fill='#77624c');return
        citylist=list(dict.fromkeys(citylist));multi=len(citylist)>1
        # Um símbolo por cidade (em rotas extensas, a lista completa está no duplo clique).
        limit=max(1,int((w-12)//39));shown=citylist[:limit] if multi else citylist[:1]
        for i,c in enumerate(shown):
            xx=x+5+i*39;yy=y-8 if multi else y;color=CITY_COLORS.get(c,'#62717c')
            self.table.create_oval(xx+7,yy-10,xx+27,yy+10,fill=color,outline='');self.table.create_text(xx+17,yy,text=CITY_INITIAL.get(c,c[0].upper()),fill='white',font=(UI_FONT,9,'bold'))
            # Apenas a letra, sem imagens de capas ou brasões.
        c=citylist[0];text=CITY_LABEL.get(c,c)+(f'  +{len(citylist)-1} cidade(s)' if multi else '')
        self.table.create_text(x+8 if multi else x+43,y+19 if multi else y,text=text,anchor='w',fill='#47311f',font=(UI_FONT,9 if multi else 10))
    def view_model(self):
        prices=self.__dict__.get('last_prices')
        view=self.__dict__.get('_market_view',None)
        if view is None or view.names is not self.names or view.last_prices is not prices or view.previous is not self.previous:
            view=self._market_view=MarketView(self.names,prices if prices is not None else {},self.previous)
        return view

    def sheet_cell(self,r,k,status):
        return self.view_model().sheet_cell(r,k,status)

    def sheet_labels(self,r,k):
        return self.view_model().sheet_labels(r,k)

    def reset_sheet_order(self,*args):
        if self.sort.get()=='Cabeçalho':return
        if self.sheet.order:
            self.sheet.order=None
            self.draw_header()

    def reset_sheet(self):
        self.top_only.set(False);self.unique_routes.set(False);self.sort.set('Oportunidades')
        self.sheet.reset()
        self.sheet_changed()

    def sheet_changed(self):
        self.draw_header()
        self.refresh()

    def schedule_viewport(self):
        if getattr(self,'_viewport_job',None) is None:
            self._viewport_job=self.after_idle(self.draw_viewport)

    def render_page(self):
        self.cancel_quantity()
        self.selected_index=None;self.visible=self.filtered[self.page_index*PAGE_SIZE:(self.page_index+1)*PAGE_SIZE]
        self._viewport_key=None
        self.table.configure(scrollregion=(0,0,self.total_width,max(1,len(self.visible)*self.row_h)))
        self.table.yview_moveto(0)
        self.schedule_viewport()
        count=self.page_count();a=self.page_index*PAGE_SIZE+1 if self.visible else 0;b=self.page_index*PAGE_SIZE+len(self.visible)
        self.page_label.set(f'Página {self.page_index+1} / {count}   |   {a}–{b} de {len(self.filtered):,}'.replace(',','.'));self.page_input.set(str(self.page_index+1))
        for btn in (self.first_btn,self.prev_btn):btn.configure(state='normal' if self.page_index>0 else 'disabled')
        for btn in (self.next_btn,self.last_btn):btn.configure(state='normal' if self.page_index+1<count else 'disabled')

    def draw_viewport(self):
        self._viewport_job=None
        if not self.table.winfo_ismapped():return
        from viewport import row_range,columns_in_view
        first,last=row_range(len(self.visible),self.row_h,self.table.canvasy(0),self.table.winfo_height())
        columns=columns_in_view(self.cols,self.table.canvasx(0),self.table.winfo_width())
        key=(first,last,tuple(c[0] for c in columns))
        if self._viewport_key==key:return
        self._viewport_key=key
        editor=getattr(self,'quantity_window',None)
        old=[i for i in self.table.find_all() if i!=editor]
        if old:self.table.delete(*old)
        self.image_slots={};self.current_icons=set()
        for i in range(first,last):
            r=self.visible[i]
            y=i*self.row_h;mid=y+self.row_h/2;status=result_label(r);bg='#ecd0a9' if i%2==0 else '#e1c39e'
            if status in ('Só cotação','Sem dados','Inviável'):bg='#e8c69a' if i%2==0 else '#dfbd91'
            self.table.create_rectangle(0,y,self.total_width,y+self.row_h,fill=bg,outline='#c2a17c')
            for k,_,w,x in columns:
                self.table.create_line(x+w,y,x+w,y+self.row_h,fill='#c2a17c')
                if k=='uid':
                    uid=r['uid'];self.current_icons.add(uid);self.request_icon(uid,x+5,mid);name=display_name(uid,self.names);self.table.create_text(x+46,mid,text=name,width=w-50,anchor='w',fill='#382719',font=(UI_FONT,9,'bold'))
                elif k in ('buycities','prodcities','dest'):
                    cs=r[k] if k!='dest' else (r['dest'],) if r['dest'] else ();cs=([r['city']]+[c for c in cs if c!=r['city']]) if k=='prodcities' and cs else cs;self.city_cell(cs,x,mid,w)
                elif k=='op':
                    op=r['op'];has=r.get('final_focus',False);up=r.get('upfocus',False) and (r.get('focus') or 0)>0
                    if op not in ('Revenda','Cotação','Sem dados'):
                        self.table.create_oval(x+8,mid-11,x+30,mid+11,fill='#c38a24' if has else '#73675a',outline='');self.table.create_text(x+19,mid,text='ϟ' if has else '−',fill='white',font=(UI_FONT,13,'bold'))
                    self.table.create_text(x+36,mid,text=op+(' *' if up and not has else ''),width=w-38,anchor='w',font=(UI_FONT,9),fill='#493525')
                else:
                    obs,v,number,txt=self.sheet_cell(r,k,status)
                    color=('#3d6428' if status=='Lucro' else '#922e27' if status=='Prejuízo' else '#805720') if k=='status' else '#3d6428' if k in ('profit','total','roi','spf','delta') and number and v>0 else '#922e27' if k in ('profit','total','roi','spf','delta') and number and v<0 else '#47311f'
                    if k=='risk' and v=='Preço excluído':color='#922e27'
                    if k in ('demand','rating'):
                        color=('#16563c' if v in ('Alta','Muito alta','Priorizar') else '#933526' if v in ('Evitar','Baixa','Cautela') else '#74511e')
                        self.table.create_rectangle(x+4,mid-14,x+w-4,mid+14,fill={'#16563c':'#cde4c1','#933526':'#f6c4af'}.get(color,'#f6e1ba'),outline='')
                    if k=='safe' and number:color='#16563c' if v>0 else '#933526'
                    if k in ('raw_quote','raw_age','raw_source') and str(obs.get('source','')).startswith(LOCAL_SOURCE) and recent(obs.get('stamp'),5/60):color='#3d6428'
                    self.table.create_text(x+w-8 if number else x+8,mid,text=txt,anchor='e' if number else 'w',fill=color,font=(UI_FONT,10,'bold' if k in ('profit','total','rating','demand','safe') else 'normal'))

        if not self.visible:self.table.create_text(18,30,text='Nenhum resultado nesta seleção. Atualize o mercado ou mude os filtros.',anchor='w',fill='#77624c')
        if self.selected_index is not None:
            i=self.selected_index;self.table.create_rectangle(1,i*self.row_h+1,self.total_width-1,(i+1)*self.row_h-1,outline='#b68b48',width=2,tags='selection')
        if editor is not None:self.table.tag_raise(editor)
    def config_tip(self,widget,key):
        def enter(event):
            self.hide_tip();self.tip_key='setting:'+key
            self.headers[self.tip_key]=SETTING_TIPS[key]
            x,y=event.x_root,event.y_root
            self.tip_job=self.after(350,lambda:self.show_tip('setting:'+key,x,y))
        widget.bind('<Enter>',enter,add='+');widget.bind('<Leave>',lambda e:self.hide_tip(),add='+');widget.bind('<ButtonPress>',lambda e:self.hide_tip(),add='+')
    def build_settings(self):
        self.vars={}; self.cityvars={}
        ttk.Label(self.settings,text='Configurações de análise',style='Title.TLabel').pack(anchor='w')
        ttk.Label(self.settings,text='Passe o mouse sobre um campo ou opção para entender como ele afeta o resultado.').pack(anchor='w',pady=(4,8))
        outer=ttk.Frame(self.settings);outer.pack(fill='both',expand=True)
        canvas=tk.Canvas(outer,highlightthickness=0,bg='#d8b995');canvas.pack(side='left',fill='both',expand=True)
        scroll=ttk.Scrollbar(outer,orient='vertical',command=canvas.yview);scroll.pack(side='right',fill='y');canvas.configure(yscrollcommand=scroll.set)
        content=ttk.Frame(canvas);window=canvas.create_window((0,0),window=content,anchor='nw')
        content.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')));canvas.bind('<Configure>',lambda e:canvas.itemconfigure(window,width=e.width))
        left=ttk.Frame(content);left.pack(side='left',fill='both',expand=True,padx=8);right=ttk.Frame(content);right.pack(side='left',fill='both',expand=True,padx=8)
        group=ttk.LabelFrame(left,text='Parâmetros de análise',padding=10);group.pack(fill='x')
        fields=[('servidor','Servidor'),('capital','Capital disponível (prata)'),('foco_disponivel','Foco disponível'),('eficiencia_foco','Eficiência de foco (0 = base)'),('taxa_nutricao_estacao','Estação: prata / 100 nutrição'),('idade_max_horas','Idade máxima do preço (h)'),('idade_max_ofertas_horas','Idade máxima das ofertas (h)'),('vendas_min_dia','Volume mínimo diário'),('lucro_minimo','Lucro mínimo do lote'),('roi_minimo','ROI mínimo (%)'),('margem_seguranca','Margem de segurança (%)'),('participacao','Participação nas vendas (%)'),('dias','Horizonte de venda (dias)'),('lote_max','Limite de unidades por lote'),('lote_estimado_max','Teto sem estoque verificado'),('auto_orderbook_items','Produtos para validar automaticamente (0–100)'),('carga_kg','Carga livre em kg (0 = sem limite)'),('transporte_un','Reserva logística por unidade'),('imposto_premium','Imposto Premium (%)'),('imposto_sem_premium','Imposto sem Premium (%)'),('taxa_ordem','Taxa de ordem (%)')]
        self.setting_labels=dict(fields)
        for i,(k,l) in enumerate(fields):
            label=ttk.Label(group,text=l+'  ⓘ');label.grid(row=i,column=0,sticky='w',pady=2);v=tk.StringVar(value=str(self.cfg[k]));self.vars[k]=v; w=ttk.Combobox(group,textvariable=v,values=['west','europe','east'],state='readonly',width=18) if k=='servidor' else ttk.Entry(group,textvariable=v,width=20);w.grid(row=i,column=1,sticky='w',padx=8);self.config_tip(label,k);self.config_tip(w,k)
        for k,l in [('premium','Premium ativo'),('usar_foco','Comparar com e sem foco'),('exigir_volume','Exigir histórico e volume mínimo'),('multi_api','Consultar APIs complementares ao atualizar')]:
            v=tk.BooleanVar(value=self.cfg[k]);self.vars[k]=v;w=ttk.Checkbutton(left,text=l+'  ⓘ',variable=v);w.pack(anchor='w');self.config_tip(w,k)
        for k,l in [('cidades_compra','Mercados de compra'),('cidades_producao','Cidades de produção (reais)'),('cidades_venda','Mercados de venda')]:
            g=ttk.LabelFrame(right,text=l,padding=8);g.pack(fill='x',pady=4);self.cityvars[k]={};self.config_tip(g,k)
            for i,c in enumerate(PRODUCTION_CITIES if k=='cidades_producao' else ([c for c in CITIES if c!='Black Market'] if k=='cidades_compra' else CITIES)):
                v=tk.BooleanVar(value=c in self.cfg[k]);self.cityvars[k][c]=v;w=ttk.Checkbutton(g,text=c,variable=v);w.grid(row=i//3,column=i%3,sticky='w',padx=5);self.config_tip(w,k)
        w=ttk.Button(right,text='Salvar configurações',command=self.save_settings);w.pack(anchor='w',pady=8);self.config_tip(w,'save')
        ttk.Label(right,text='As especialidades das cidades são automáticas por categoria.\nUse a aba Bônus diário para selecionar as categorias do dia.\nTaxas e eficiência são estimativas ajustáveis.',wraplength=450).pack(anchor='w')
        fees=ttk.LabelFrame(right,text='Tarifas por 100 de nutrição',padding=6)
        fees.pack(fill='x',pady=5)
        self.station_vars={}
        for j,t in enumerate(('Cidade','Refino','Craft')):
            ttk.Label(fees,text=t).grid(row=0,column=j,padx=6)
        for i,city in enumerate(PRODUCTION_CITIES,1):
            ttk.Label(fees,text=city).grid(row=i,column=0,sticky='w',padx=6)
            for j,kind in enumerate(('refino','craft'),1):
                v=tk.StringVar(value=str(self.cfg.get('estacoes',{}).get(city,{}).get(kind,'')))
                self.station_vars[city,kind]=v
                ttk.Entry(fees,textvariable=v,width=10).grid(row=i,column=j,padx=4,pady=1)
        ttk.Label(fees,text='Em branco usa a tarifa geral. Zero indica estação gratuita.').grid(row=8,columnspan=3,pady=3)
    def select_category(self,event=None):
        selected=self.category_tree.selection()
        if not selected:return
        key=selected[0];self.group_filter=key[6:] if key.startswith('group:') else None
        self.cat.set(key[4:] if key.startswith('cat:') else 'Todas');self.refresh()
    def build_daily_tab(self,tabs):
        page=self.daily
        ttk.Label(page,text='Bônus diário de produção',font=(UI_FONT,16,'bold')).pack(anchor='w',pady=(0,8))
        ttk.Label(page,text='Selecione uma categoria na lista e digite a porcentagem de produção. O bônus vale para a família do jogo, incluindo suas subcategorias e encantamentos. Ex.: Mãos secundárias inclui escudos, tochas e tomos; Ferramentas não inclui vestimentas.',wraplength=950).pack(anchor='w',pady=(0,12))
        group=ttk.LabelFrame(page,text='Adicionar ou alterar bônus',padding=12);group.pack(fill='x')
        self.bonus_category=tk.StringVar(value=NONE_LABEL);self.bonus_percent=tk.StringVar(value='10');self.daily_values=dict(self.cfg['bonus_diario']);self.editing_bonus=None
        ttk.Label(group,text='Categoria').grid(row=0,column=0,sticky='w');ttk.Label(group,text='Bônus de produção (%)').grid(row=0,column=1,sticky='w',padx=8)
        w=ttk.Combobox(group,textvariable=self.bonus_category,values=[NONE_LABEL]+list(DAILY_LABELS),state='readonly',width=54);w.grid(row=1,column=0,sticky='w');self.config_tip(w,'bonus_cat')
        w=ttk.Entry(group,textvariable=self.bonus_percent,width=12);w.grid(row=1,column=1,sticky='w',padx=8);self.config_tip(w,'bonus_percent')
        ttk.Button(group,text='Adicionar / alterar',command=self.set_bonus).grid(row=1,column=2,padx=8)
        ttk.Button(group,text='Novo',command=self.new_bonus).grid(row=1,column=3,padx=4)
        self.bonus_table=FilterTable(page,columns=('group','category','value'),show='headings',height=5,selectmode='browse')
        for key,label,width in [('group','Grupo',220),('category','Categoria',260),('value','Bônus de produção',150)]:self.bonus_table.heading(key,text=label);self.bonus_table.column(key,width=width,anchor='w')
        self.bonus_table.enable_filters()
        self.bonus_table.pack(fill='x',pady=12);self.bonus_table.bind('<<TreeviewSelect>>',self.edit_bonus);self.render_bonuses()
        actions=ttk.Frame(page);actions.pack(fill='x');ttk.Button(actions,text='Remover selecionado',command=self.remove_bonus).pack(side='left');ttk.Button(actions,text='Limpar bônus',command=self.clear_bonuses).pack(side='left',padx=8);ttk.Button(actions,text='Salvar bônus',command=self.save_bonuses).pack(side='left',padx=8)
        ttk.Label(page,text='Normalmente há dois bônus por servidor, de 10% ou 20%. Confira os bônus atuais no jogo.\nOs valores são manuais; ao trocar o dia ou servidor, atualize esta lista.\nApós salvar, clique em Atualizar mercado.',wraplength=950).pack(anchor='w',pady=12)
    def render_bonuses(self):
        self.bonus_table.clear_rows()
        for k,v in self.daily_values.items():self.bonus_table.insert('','end',iid=k,values=(family_group(k),family_label(k),f'{v:g}%'))
    def set_bonus(self):
        try:
            k=DAILY_LABELS.get(self.bonus_category.get());v=float(self.bonus_percent.get().replace(',','.'))
            if not k or not math.isfinite(v) or not 0<v<=100:raise ValueError('Escolha uma categoria e informe um bônus maior que 0 e até 100%.')
            new=dict(self.daily_values)
            if self.editing_bonus and self.editing_bonus!=k:
                if k in new:raise ValueError('Essa categoria já possui bônus.')
                new.pop(self.editing_bonus,None)
            if k not in new and len(new)>=2:raise ValueError('Remova um dos dois bônus antes de adicionar outro.')
            new[k]=v;self.daily_values=new;self.render_bonuses();self.new_bonus()
        except ValueError as e:messagebox.showerror('Bônus inválido',str(e))
    def edit_bonus(self,event=None):
        selected=self.bonus_table.selection()
        if selected:
            k=selected[0];self.editing_bonus=k;self.bonus_category.set(bonus_label(k));self.bonus_percent.set(str(self.daily_values[k]))
    def new_bonus(self):
        self.editing_bonus=None;self.bonus_category.set(NONE_LABEL);self.bonus_percent.set('10')
        selected=self.bonus_table.selection()
        if selected:self.bonus_table.selection_remove(*selected)
    def remove_bonus(self):
        selected=self.bonus_table.selection()
        if selected:self.daily_values.pop(selected[0],None);self.render_bonuses();self.new_bonus()
    def clear_bonuses(self):
        self.daily_values.clear();self.render_bonuses();self.new_bonus()
    def save_bonuses(self):
        if self.running or getattr(self,'depth_running',False):
            messagebox.showinfo('Atualização em andamento','Cancele ou conclua a consulta antes de salvar os bônus.');return
        try:
            if len(self.daily_values)>2:raise ValueError('Mantenha no máximo dois bônus.')
            c={**self.cfg,'bonus_diario':dict(self.daily_values)};save(CONFIG,c);self.cfg=c
            self.freshness.set('Bônus alterados — atualize para recalcular');messagebox.showinfo('Salvo','Bônus salvos. Atualize o mercado para recalcular.')
        except (ValueError,OSError) as e:messagebox.showerror('Erro',str(e))
    def save_settings(self):
        if self.running or getattr(self,'depth_running',False):
            messagebox.showinfo('Atualização em andamento','Cancele ou conclua a consulta antes de salvar as configurações.');return
        try:
            c=dict(self.cfg)
            for k,v in self.vars.items():
                val=v.get()
                c[k]=val if k=='servidor' or isinstance(v,tk.BooleanVar) else setting_number(k,val,self.cfg.get(k),getattr(self,'setting_labels',{}).get(k))
            for k,vs in self.cityvars.items():
                c[k]=[n for n,v in vs.items() if v.get()]
                if not c[k]:raise ValueError('Selecione ao menos uma cidade em '+k)
            if not 0<c['participacao']<=100 or not c['dias'] or not c['capital'] or not c['lote_max'] or not c['lote_estimado_max']:raise ValueError('Capital, lote, dias e participação precisam ser positivos; participação até 100%.')
            if c['margem_seguranca']>=100:raise ValueError('Margem de segurança deve ser menor que 100%.')
            c['estacoes']={}
            for (city,kind),var in self.station_vars.items():
                if var.get().strip():c['estacoes'].setdefault(city,{})[kind]=setting_number('taxa_nutricao_estacao',var.get(),None,city)
            if c['servidor'] not in ('west','europe','east'):raise ValueError('Servidor inválido')
            if not 0<c['idade_max_horas']<=168:raise ValueError('Idade máxima do preço: maior que zero e até 168 horas.')
            for k in ('foco_disponivel','lote_max','lote_estimado_max','auto_orderbook_items'):
                if c[k]!=int(c[k]):raise ValueError(k+': informe um número inteiro.')
                c[k]=int(c[k])
            if not 0<c['idade_max_ofertas_horas']<=168:raise ValueError('Idade máxima das ofertas: maior que zero e até 168 horas.')
            if not 0<=c['auto_orderbook_items']<=100 or c['auto_orderbook_items']!=int(c['auto_orderbook_items']):raise ValueError('Validação automática: informe um inteiro de 0 a 100.')
            if max(c['imposto_premium'],c['imposto_sem_premium'])+c['taxa_ordem']>=100:raise ValueError('Taxas inválidas')
            if c['servidor']!=self.cfg['servidor']:self.request_capture_control('configure_region',c['servidor'])
            save(CONFIG,c);self.cfg=c
            for k,v in self.vars.items():
                if k!='servidor' and not isinstance(v,tk.BooleanVar):v.set(str(c[k]))
            self.freshness.set('Configurações alteradas — atualize para recalcular');messagebox.showinfo('Salvo','Configurações salvas. Atualize para recalcular.')
        except Exception as e:messagebox.showerror('Configuração inválida',str(e))
    def show_sources(self):
        win=tk.Toplevel(self);win.title('Fontes de dados — última consulta');win.geometry('740x480');frame=ttk.Frame(win,padding=12);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='AODP / AlbionKit / Albion Intel / OpenAlbion',style='Title.TLabel').pack(anchor='w',pady=5)
        ttk.Label(frame,text='Os serviços complementares usam dados do Albion Data Project; não são confirmações independentes. Falhas de fontes opcionais são registradas somente aqui.',wraplength=690).pack(anchor='w',pady=6)
        t=tk.Text(frame,wrap='word',bg='#f0d8b2',fg='#392719',font=(UI_FONT,10));sc=ttk.Scrollbar(frame,command=t.yview);sc.pack(side='right',fill='y');t.pack(fill='both',expand=True);t.configure(yscrollcommand=sc.set);t.insert('end','\n'.join(self.source_report));t.configure(state='disabled')
    def restore_snapshot(self):
        cancel=self._snapshot_cancel=threading.Event()
        if self.running:return
        def work():
            try:
                if CATALOG.exists():
                    try:catalog()
                    except Exception:pass
                if cancel.is_set():return
                data=snapshot_read(cancel)
                if data and not cancel.is_set():
                    now=time.time()
                    for i,row in enumerate(data['rows']):
                        if i%1024==0 and cancel.is_set():return
                        if row.get('plan'):
                            row['price_time']=quote_timestamp(row.get('stamp'))
                            dm.assess(row,data['cfg'],now)
                    data['price_map']={(u,c):v for u,c,v in data.pop('prices')}
                    volumes=data.pop('volumes',None);data['volume_map']={(u,c):v for u,c,v in volumes} if volumes is not None else None
                    data['ui_meta']=market_ui_meta(data['rows'])
                    if not cancel.is_set():self.messages.put(('snapshot',data))
            except Exception:pass  # cache opcional; não impede abrir o programa
        threading.Thread(target=work,daemon=True).start()
    def cancel_update(self):
        if self.running:_CANCEL.set();self.cancel_btn.configure(state='disabled');self.status.set('Cancelando após as consultas em andamento...')
    def tick_elapsed(self):
        if self.running:
            elapsed=int(time.monotonic()-self.started_at);self.elapsed.set(f'{elapsed//60:02d}:{elapsed%60:02d} decorridos');self.after(500,self.tick_elapsed)
    def start(self):
        if getattr(self,'auto_query_busy',False):self.status.set('Consulta do baú em andamento. Aguarde a conclusão.');return
        if self.local_running:self.status.set('Recálculo local em andamento. Clique novamente após terminar.');return
        if self.running or getattr(self,'depth_running',False):return
        mode='Completo'
        self.icon_failed.clear();self._latest_progress=None;self._update_ui_peak=0.;_CANCEL.clear()
        if self.__dict__.get('_snapshot_cancel') is not None:self._snapshot_cancel.set()
        self.running=True;self.btn.configure(state='disabled');self.cancel_btn.configure(state='normal');self.progressbar.start(12);self.started_at=time.monotonic();self.tick_elapsed();cfg=json.loads(json.dumps(self.cfg));self.status.set('Lendo catálogo...')
        self.freshness.set('Lista anterior — atualização em andamento' if self.rows else 'Consultando mercado...')
        def work():
            try:
                clean_cache();
                if not NAMES.exists():
                    try:load_names()
                    except Exception:pass
                recipes,skipped=catalog();check_cancel()
                targets=list(recipes)
                ids=set(targets);pending=list(targets)
                # Inclui toda a cadeia de materiais, mesmo fora da categoria.
                while pending:
                    uid=pending.pop()
                    for r in recipes.get(uid,[]):
                        for mat in set(r['mats'])|set(r['fixed']):
                            if mat not in ids:ids.add(mat);pending.append(mat)
                try:
                    self.messages.put(('status','Carregando nomes em português...'));names=load_names();name_warning=[]
                except Exception as ex:names={};name_warning=['Traduções indisponíveis: '+str(ex)]
                def progress(msg):check_cancel();self._latest_progress=msg
                request_cfg=update_request_config(cfg,mode);request_cfg['_all_qualities']=True
                market_cfg={**request_cfg,'cidades_compra':list(CITIES),'cidades_venda':list(CITIES)}
                p,v,w=market(market_cfg,ids,progress);self.messages.put(('sources',market_cfg.get('_source_report',[])))
                progress('Calculando todas as receitas e qualidades…')
                rows=analyze(cfg,recipes,p,v,progress,targets);check_cancel()
                old=load(HISTORY,{});context=json.dumps({'engine':'5.1.7','config':cfg},sort_keys=True)
                # Keep the previous result interactive until the new analysis is
                # ready. Avoid duplicate filtering, two live copies of the
                # market list, and rendering during validation/snapshot writing.
                progress('Validando ofertas; a lista anterior continua disponível…')
                w+=automatic_depth(request_cfg,rows,p,progress);check_cancel()
                previous={r['key']:old['items'][r['key']] for r in rows if r['key'] in old.get('items',{}) and old.get('bases',{}).get(r['key'])==r.get('depth')} if old.get('context')==context else {}
                if mode!='Categoria atual':
                    save(HISTORY,{'context':context,'items':{r['key']:r['profit'] for r in rows if r['profit'] is not None},'bases':{r['key']:r.get('depth') for r in rows if r['profit'] is not None}})
                    try:snapshot_write(rows,previous,len(targets),skipped,w+name_warning,names,p,cfg,v)
                    except Exception as ex:w.append('Não foi possível salvar a última lista: '+str(ex))
                self.messages.put(('done',(rows,previous,len(targets),skipped,w+name_warning,names,p,cfg,mode,v,market_ui_meta(rows))))
            except UpdateCancelled:self.messages.put(('cancelled',None))
            except Exception:self.messages.put(('error',traceback.format_exc()))
        threading.Thread(target=work,daemon=True).start()
    def finish_update(self):
        self.running=False;self.btn.configure(state='normal');self.cancel_btn.configure(state='disabled');self.progressbar.stop();_CANCEL.clear()
        elapsed=int(time.monotonic()-self.started_at);self.elapsed.set(f'{elapsed//60:02d}:{elapsed%60:02d} decorridos')
    def poll(self):
        now=time.perf_counter();was_running=self.running
        if self._poll_expected is not None:
            delay=max(0.,now-self._poll_expected)
            self._ui_peak=max(self._ui_peak,delay)
            if self.running:self._update_ui_peak=max(self._update_ui_peak,delay)
        latest=self._latest_progress
        if latest is not None and self.running and not _CANCEL.is_set() and self.status.get()!=latest:self.status.set(latest)
        deadline=time.perf_counter()+.018;kind=None
        try:
            for _ in range(80):
                if time.perf_counter()>=deadline:break
                kind,data=self.messages.get_nowait()
                if kind=='market_filter':
                    gen,keep,result,error=data;self._filter_running=False;self._filter_cancel=None
                    if gen==self.__dict__.get('_filter_generation',0):
                        if error:self.sheet_status.set('Filtro indisponível: '+error[:100])
                        else:self.apply_market_filter(gen,keep,result)
                    self.start_market_filter()
                elif kind=='action_report':
                    self._action_copy_busy=False;self.clipboard_clear();self.clipboard_append(data);self.system_api_result.set('Diagnóstico copiado. Nenhum arquivo criado.')
                elif kind=='action_report_error':
                    self._action_copy_busy=False;self.system_api_result.set('Diagnóstico indisponível: '+data[:150])
                elif kind=='capture_control_done':
                    self._capture_control_busy=False
                    # A command may have been queued after the worker observed
                    # an empty queue but before Tk received its completion.
                    if not self._capture_commands.empty():self.request_capture_control(None)
                elif kind=='capture_control_error':self.capture_status.set('Comando de captura indisponível: '+data[:150])
                elif kind=='purchase_view':self.apply_purchase_view(data)
                elif kind=='filter_choices':
                    seq,gen,key,title,x,y,options,error=data;self._choice_running=False
                    if seq==self.__dict__.get('_choice_generation',0) and gen==self.__dict__.get('_filter_generation',0) and self.auto_page=='Mercado':
                        if error:self.sheet_status.set('Valores indisponíveis: '+error[:100])
                        else:self.sheet.popup(self,key,title,self.sheet_rows,x,y,self.sheet_changed,options=options)
                    self.start_choice_worker()
                elif kind=='snapshot':
                    if self.running or self.rows:continue
                    self.rows=data['rows'];self.previous=data['previous'];self.names=data['names'];self.last_prices=data['price_map'];self.last_cfg=data['cfg'];self.last_volumes=data['volume_map'];self.cached_view=True
                    self._category_reps,_=data['ui_meta'];self._category_rep_owner=id(self.rows)
                    self.update_category_icons();self.refresh();self.freshness.set('Lista salva (não atual): '+data['stamp'][:16].replace('T',' ')+' UTC')
                elif kind=='live_error':
                    self.local_running=False;self.local_pending.update(data[0]);self.live_last=time.monotonic()+15;self.status.set('Captura preservada; recálculo local indisponível: '+data[1][:100])
                elif kind=='live':
                    self.local_running=False;old,p,targets,new,changed,merged,previous=data
                    if self.last_prices is not old or self.running or getattr(self,'depth_running',False) or self.quantity_editor is not None or self.last_cfg['servidor']!=self.cfg['servidor']:
                        self.local_pending.update(changed);continue
                    self.last_prices=p
                    if targets:
                        # Operações afetadas são novamente triadas; validação de estoque antiga não é reaproveitada.
                        self.rows=merged;self.previous=previous;self.refresh(keep_page=True)
                        self.freshness.set('Dados locais aplicados '+datetime.now().strftime('%H:%M:%S')+' • '+str(len(targets))+' itens recalculados (histórico da última consulta)')
                        if self.detail_row is not None and self.detail_row['uid'] in targets:
                            match=next((r for r in new if r['key']==self.detail_row['key']),None)
                            if match is not None:
                                self.detail_row=match;self.detail_stale=False;self.detail_notice.configure(text='Há novas cotações para esta operação. Clique em Reabrir detalhes para atualizar.')
                            elif match is None:
                                self.detail_stale=True;self.detail_notice.configure(text='A operação deixou de estar disponível após novas cotações. Volte ao mercado para escolher outra.')
                elif kind=='sources':self.source_report=data
                elif kind=='status':
                    if not self.running or not _CANCEL.is_set():self.status.set(data)
                elif kind=='error':
                    self.finish_update();self.freshness.set('Lista anterior/parcial — atualização falhou');self.status.set('Falha na atualização');messagebox.showerror('Erro',data)
                elif kind=='cancelled':
                    self.finish_update();self.freshness.set('Lista anterior/parcial — atualização cancelada');self.status.set('Atualização cancelada; cache recebido preservado.')
                elif kind in ('primary','preview','done'):
                    self.rows,self.previous,n,skipped,w,self.names,self.last_prices,self.last_cfg,mode,self.last_volumes,meta=data;self.cached_view=False
                    self._category_reps,observed=meta;self._category_rep_owner=id(self.rows)
                    self.update_category_icons()
                    if self.detail_row is not None:
                        match=next((r for r in self.rows if r['key']==self.detail_row['key']),None)
                        self.detail_stale=match is None
                        if match is not None:self.detail_row=match
                        self.detail_notice.configure(text='Cotações atualizadas. Clique em Reabrir detalhes.' if match is not None else 'Operação não disponível na nova lista. Volte ao mercado.')
                    if kind=='done':self.finish_update();self.live_seed=True
                    self.refresh()
                    if kind=='primary':self.freshness.set('Prévia AODP — consultando fontes complementares...')
                    elif kind=='preview':self.freshness.set('Prévia estimada — validando ofertas...')
                    else:
                        self.freshness.set(('Somente categoria • ' if mode=='Categoria atual' else '')+'Análise '+datetime.now().strftime('%H:%M')+(' • preços consultados; histórico '+('novo' if mode=='Completo' else 'em cache quando válido')))
                        self.status.set(f'{n} produtos | {len(self.rows)} operações | {observed} lotes observados | {skipped} receitas ignoradas | {len(w)} avisos')
                        if w:
                            critical=[x for x in w if not x.startswith('Livro de ofertas:')]
                            if critical:self.status.set(self.status.get()+' • Dados parciais; consulte Diagnóstico > Fontes.')
        except queue.Empty:pass
        except Exception:
            self.record_ui_error('Fila principal')
            # A bad final result must not leave the update button locked.
            if kind in ('done','error','cancelled') and self.running:self.finish_update()
            self.status.set('Falha em uma operação da interface; detalhes no diagnóstico.')
        finally:
            self._schedule_market_poll(now,was_running)

    def record_ui_error(self,stage):
        try:
            with open(ROOT/'ama_ui_errors.log','a',encoding='utf-8') as log:
                log.write(datetime.now().isoformat(timespec='seconds')+' '+stage+'\n'+traceback.format_exc()+'\n')
        except OSError:pass

    def _schedule_market_poll(self,now,was_running):
        finished=time.perf_counter();duration=finished-now
        self._ui_peak=max(self._ui_peak,duration)
        if was_running or self.running:self._update_ui_peak=max(self._update_ui_peak,duration)
        self._poll_expected=finished+.1
        self.after(100,self.poll)
    def update_category_icons(self):
        if self.__dict__.get('_category_rep_owner',None)!=id(self.rows):
            reps={}
            for r in self.rows:
                uid=r['uid'];cat=r['cat']
                if uid.startswith('T4_') and not enchant_level(uid):reps.setdefault(cat,uid)
            self._category_reps=reps;self._category_rep_owner=id(self.rows)
        else:reps=self._category_reps
        for cat,uid in reps.items():
            node='cat:'+cat;old=self.category_assets.get(node)
            if (old in self.icon_failed or not old) and uid not in self.icon_failed:
                if self.category_tree.exists(node):self.category_assets[node]=uid;self.request_tree_icon(uid,node)
    def schedule_refresh(self):
        if getattr(self,"refresh_job",None):self.after_cancel(self.refresh_job)
        self.refresh_job=self.after(180,self.refresh)
    def refresh(self,keep_page=False):
        if self.__dict__.get('refresh_job') is not None:
            self.after_cancel(self.refresh_job);self.refresh_job=None
        if not hasattr(self,'table'):return
        self._filter_generation=self.__dict__.get('_filter_generation',0)+1
        gen=self._filter_generation
        sort=self.sort.get() if self.sheet.order or self.sort.get()!='Cabeçalho' else 'Lucro lote'
        params=(norm_text(self.search.get()),self.kind.get(),self.cat.get(),self.result_filter.get(),sort,
                self.enchant_filter.get(),self.depth_filter.get(),self.group_filter,self.quality_filter.get(),
                self.top_only.get(),self.unique_routes.get())
        request=(gen,self.rows,MarketView(self.names,self.__dict__.get('last_prices',{}),self.previous),
                 params,dict(self.sheet.rules),self.sheet.order,keep_page)
        if self.__dict__.get('_filter_cancel',None) is not None:self._filter_cancel.set()
        if len(self.rows)<3000 and not self.__dict__.get('_filter_running',False):
            self._filter_request=None
            self.apply_market_filter(gen,keep_page,request[2].filter(request[1],params,request[4],request[5]))
        else:
            # Single worker, latest request wins; typing and frequent data refreshes
            # cannot create a backlog or replace a newer filter result.
            self._filter_request=request
            self.sheet_status.set('Filtrando operações em segundo plano…')
            self.start_market_filter()

    def start_market_filter(self):
        if self.__dict__.get('_filter_running',False) or self.__dict__.get('_filter_request',None) is None:return
        gen,rows,view,params,rules,order,keep_page=self._filter_request
        self._filter_request=None;self._filter_running=True
        cancel=self._filter_cancel=threading.Event()
        def work():
            try:result=view.filter(rows,params,rules,order,cancel);error=None
            except Exception as exc:result=None;error=str(exc)
            self.messages.put(('market_filter',(gen,keep_page,result,error)))
        threading.Thread(target=work,daemon=True).start()

    def apply_market_filter(self,gen,keep_page,result):
        if gen!=self._filter_generation or result is None:return
        self.sheet_rows,rows,observed=result
        self._display_rows_owner=id(self.rows)
        titles={key:title for key,title,_ in self.all_cols}
        names=[titles[k] for k in self.sheet.rules]
        parts=[]
        if names:parts.append(f'{len(rows)} de {len(self.sheet_rows)} • Filtros: '+', '.join(names))
        if self.sheet.order:
            k,desc=self.sheet.order
            parts.append('Ordenação: '+titles[k]+(' ↓' if desc else ' ↑'))
        if self.sheet.order:
            if self.sort.get()!='Cabeçalho':self.sort.set('Cabeçalho')
        elif self.sort.get()=='Cabeçalho':self.sort.set('Lucro lote')
        self.sheet_status.set('   |   '.join(parts) or 'Clique no título para filtrar ou ordenar. O fundo verde indica filtro ativo.')
        self.clear_sheet_button.configure(state='normal' if parts or self.top_only.get() or self.unique_routes.get() else 'disabled')
        offset=self.table.yview()[0] if keep_page else 0;self.filtered=rows;self.page_index=min(self.page_index,self.page_count()-1) if keep_page else 0;self.render_page();self.table.yview_moveto(offset)
        if not self.running:self.status.set(f"{len(rows):,} resultados filtrados • {observed} com ofertas observadas • Demais resultados são estimativas ou sem dados.".replace(',','.'))
    def cell_at(self,event):
        i=int(self.table.canvasy(event.y)//self.row_h);x=self.table.canvasx(event.x);left=0
        if not 0<=i<len(self.visible):return None,None,0,0
        for key,_,width in self.cols:
            if left<=x<left+width:return i,key,left,width
            left+=width
        return i,None,0,0
    def market_rows_current(self):
        if self.__dict__.get('_display_rows_owner',id(self.rows))!=id(self.rows):
            self.status.set('Novos resultados recebidos; aguarde o filtro para abrir ou editar a operação.')
            return False
        return True
    def click_cell(self,event):
        if not self.market_rows_current():return 'break'
        i,key,left,width=self.cell_at(event)
        if i is None:return
        self.cancel_quantity();self.select_row(event)
        if key=='qty':self.edit_quantity(i,left,width);return 'break'
        if key in ('demand','rating','safe','active_days','trend','turnover','capital','cost','price','raw_quote','raw_age','raw_source','age','reference','profit','total','roi','focus','spf','volume','depth','delta'):
            self.open_detail(self.visible[i],key);return 'break'
    def detail(self,event):
        if not self.market_rows_current():return 'break'
        i,key,_,_=self.cell_at(event)
        if i is not None and key!='qty':self.open_detail(self.visible[i],key)
        return 'break'
    def selected_detail(self):
        if not self.market_rows_current():return
        i=self.selected_index
        if i is not None and 0<=i<len(self.visible):self.open_detail(self.visible[i])
        else:messagebox.showinfo('Detalhes','Selecione uma operação na tabela.')
    def cancel_quantity(self):
        if getattr(self,'quantity_editor',None) is not None:
            widget=self.quantity_editor;self.quantity_editor=None;widget.destroy()
        if getattr(self,'quantity_window',None) is not None:
            self.table.delete(self.quantity_window);self.quantity_window=None
    def edit_quantity(self,i,left,width):
        if self.running or self.local_running or getattr(self,'depth_running',False):self.status.set('Aguarde a consulta atual antes de editar quantidades.');return
        r=self.visible[i]
        if not r.get('plan'):self.status.set('Cotação informativa: não há receita ou preço válido para simular lucro.');return
        self.cancel_quantity();entry=ttk.Entry(self.table,justify='right');self.quantity_editor=entry
        self.quantity_window=self.table.create_window(left+2,i*self.row_h+5,window=entry,anchor='nw',width=width-4,height=self.row_h-10)
        entry.insert(0,str(int(r['qty'])));entry.select_range(0,'end');entry.focus_set()
        def commit(event=None):
            if self.quantity_editor is not entry:return 'break'
            try:q=int(entry.get().strip());assert q>0
            except (ValueError,AssertionError):self.status.set('Informe uma quantidade inteira positiva.');return 'break'
            self.cancel_quantity();self.change_quantity(r,q);return 'break'
        entry.bind('<Return>',commit);entry.bind('<Escape>',lambda e:self.cancel_quantity());entry.bind('<FocusOut>',lambda e:self.cancel_quantity())
    def redraw_quantity(self):
        if self.sheet.rules or self.sheet.order or self.sort.get()=='Oportunidades' or self.top_only.get() or self.unique_routes.get():
            self.refresh(True)
            return
        offset=self.table.yview()[0];self.render_page();self.table.yview_moveto(offset)
    def change_quantity(self,r,q,validate=False):
        if self.running or self.local_running or getattr(self,'depth_running',False):return
        if not r.get('plan'):return
        cfg=dict(self.last_cfg)
        cfg['carga_kg']=self.cfg.get('carga_kg',0)
        if r.get('op')=='Revenda' and q>hist.capacity(cfg,r['uid']):
            messagebox.showerror('Carga',f"Limite de {hist.capacity(cfg,r['uid'])} unidades. Confira o peso e a capacidade livre.")
            return
        if not 0<q<=cfg['lote_max'] or not math.isclose(q/r['output'],round(q/r['output']),abs_tol=1e-8):
            messagebox.showerror('Quantidade',f"Informe um múltiplo de {r['output']:g} entre 1 e {cfg['lote_max']}.");return
        if not validate and not r.get('depth_report'):
            fields=[(r['uid'],r['dest'],'sell_price_min' if r['method']=='Ordem' else 'buy_price_max')]
            # All material IDs must still have at least one fresh compatible acquisition quote.
            valid_sale=all(recent(r.get('sale_stamp'),cfg['idade_max_horas']) for u,c,k in fields)
            valid_mats=all(u in r.get('input_quotes',{}) and recent(r['input_quotes'][u].get('stamp'),cfg['idade_max_horas']) for u in r['plan'])
            if not valid_sale or not valid_mats:
                messagebox.showwarning('Preços vencidos','Atualize o mercado antes de simular a quantidade. Há cotações fora da validade.');return
            try:r.update(simulate_quantity(cfg,r,q));dm.assess(r,cfg,time.time())
            except ValueError as ex:messagebox.showerror('Quantidade',str(ex));return
            self.previous.pop(r['key'],None);self.redraw_quantity();self.status.set('Simulação manual sobre os preços da última análise — estoque não confirmado; lista mantém a ordem até novo filtro.')
            if self.detail_row is r and self.details_page.winfo_ismapped():self.open_detail(r,'qty')
            return
        if getattr(self,'cached_view',False):messagebox.showinfo('Ofertas','Atualize o mercado antes de validar a quantidade com ofertas.');return
        self.depth_running=True;self.btn.configure(state='disabled');self.status.set('Recalculando a quantidade solicitada com o livro de ofertas...');messages=queue.Queue();prices=self.last_prices
        def work():
            try:messages.put((True,verify_depth(cfg,r,fetch_books({**cfg,'_fresh_books':True,'_book_qualities':r.get('quality',1)>1},set(r['plan'])|{r['uid']}),prices,q,exact=True)))
            except Exception as ex:messages.put((False,str(ex)))
        def poll_result():
            try:ok,data=messages.get_nowait()
            except queue.Empty:self.after(100,poll_result);return
            self.depth_running=False;self.btn.configure(state='normal')
            if not ok:messagebox.showwarning('Quantidade não validada',data+'\nA linha anterior foi mantida.');return
            if any(x is r for x in self.rows):
                apply_depth_result(r,data,'quantidade manual');dm.assess(r,cfg,time.time());self.previous.pop(r['key'],None);self.redraw_quantity();self.status.set('Quantidade exata recalculada — ofertas observadas, não garantidas.')
                if self.detail_row is r and self.details_page.winfo_ismapped():self.open_detail(r,'qty')
        threading.Thread(target=work,daemon=True).start();self.after(100,poll_result)
    def open_detail(self,r,field=None,tab_label=None):
        self.detail_row=r;self.detail_stale=False
        if 'Detalhes' not in self.pages:
            self.pages['Detalhes']=self.details_page;self.navbuttons['Detalhes']=self.details_button;self.details_button.pack(fill='x',pady=3,before=self.catnav)
        for w in self.details_page.winfo_children():w.destroy()
        cfg=getattr(self,'last_cfg',self.cfg);prices=getattr(self,'last_prices',{});label=result_label(r)
        color={'Lucro':'#3d6428','Prejuízo':'#922e27'}.get(label,'#805720')
        style=ttk.Style(self)
        style.configure('DetailPaper.TFrame',background='#ecd0a9');style.configure('DetailPaper.TLabel',background='#ecd0a9',foreground='#392719')
        style.configure('DetailSection.TLabel',background='#ecd0a9',foreground='#654421',font=(UI_FONT,12,'bold'))
        top=ttk.Frame(self.details_page);top.pack(fill='x');ttk.Button(top,text='← Voltar ao mercado',command=lambda:self.show_page('Mercado')).pack(side='left')
        ttk.Button(top,text='Fechar detalhes',command=self.close_detail).pack(side='right');ttk.Button(top,text='Reabrir detalhes',command=lambda:self.close_detail() if self.detail_stale else self.open_detail(self.detail_row,tab_label=getattr(self,'detail_tab_label',None))).pack(side='right',padx=4)
        ttk.Button(top,text='Preços salvos',command=lambda:self.ledger.prices(r)).pack(side='left',padx=4)
        def register(kind):
            self.ledger.form(kind,seed=dict(uid=r['uid'],quality=r.get('quality',1),city=r.get('dest'),qty=r.get('qty') or 1))
        ttk.Button(top,text='Registrar venda',command=lambda:register('Venda')).pack(side='left')
        ttk.Button(top,text='Novo anúncio',command=lambda:register('Anúncio')).pack(side='left')
        self.detail_notice=ttk.Label(self.details_page,text='',foreground='#805720');self.detail_notice.pack(fill='x')
        header=tk.Frame(self.details_page,bg='#48362a',padx=14,pady=12,highlightbackground='#a88653',highlightthickness=1);header.pack(fill='x',pady=(10,8))
        tk.Label(header,text=display_name(r['uid'],self.names),bg='#48362a',fg='#fff1ca',font=(UI_FONT,19,'bold'),anchor='w').pack(side='top',fill='x')
        tk.Label(header,text=r['op']+'  •  '+family_label(r['cat'])+'  •  Qualidade: '+QUALITY_LABELS.get(r.get('quality',1),'—'),bg='#48362a',fg='#e5c999',anchor='w',font=(UI_FONT,10)).pack(fill='x')
        tabs=ttk.Notebook(self.details_page);tabs.pack(fill='both',expand=True)
        def panel(name):
            f=ttk.Frame(tabs,padding=12,style='DetailPaper.TFrame');tabs.add(f,text=name);return f
        def section(parent,text):ttk.Label(parent,text=text,style='DetailSection.TLabel').pack(anchor='w',pady=(8,5))
        def hint(parent,text):ttk.Label(parent,text=text,style='DetailPaper.TLabel',wraplength=840,justify='left').pack(anchor='w',fill='x',pady=4)
        def text_area(parent,content):
            wrap=ttk.Frame(parent,style='DetailPaper.TFrame');wrap.pack(fill='both',expand=True,pady=4)
            t=tk.Text(wrap,wrap='word',padx=12,pady=12,font=(UI_FONT,10),bg='#f4dfbd',fg='#392719',selectbackground='#776127',selectforeground='#fff2cb',relief='flat',borderwidth=0);scroll=ttk.Scrollbar(wrap,command=t.yview);scroll.pack(side='right',fill='y');t.pack(fill='both',expand=True);t.configure(yscrollcommand=scroll.set);t.insert('end',content);t.configure(state='disabled');return t
        def table(parent,cols,widths,height=8):
            wrap=ttk.Frame(parent,style='DetailPaper.TFrame');wrap.pack(fill='both',expand=True,pady=5)
            t=FilterTable(wrap,columns=cols,show='headings',height=height);sy=ttk.Scrollbar(wrap,command=t.yview);sy.pack(side='right',fill='y');sx=ttk.Scrollbar(wrap,orient='horizontal',command=t.xview);sx.pack(side='bottom',fill='x');t.pack(fill='both',expand=True);t.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
            for name,w in zip(cols,widths):t.heading(name,text=name);t.column(name,width=w,minwidth=70,anchor='w' if name in ('Cidade','Material','Compra em') else 'e')
            t.tag_configure('odd',background='#f0d8b2');t.tag_configure('even',background='#e4c49c');t.enable_filters();return t
        general=panel('Visão geral')
        demand_tab=panel('Saída')
        section(demand_tab,'Vendas observadas • '+CITY_LABEL.get(r.get('dest'),r.get('dest') or 'Sem destino'))
        hint(demand_tab,dm.summary(r,cfg))
        flow=r.get('flow')
        if flow:
            graph=tk.Canvas(demand_tab,height=155,bg='#f9e8cb',highlightthickness=0)
            graph.pack(fill='x',pady=4)
            def plot(event):
                graph.delete('all')
                step=event.width/7
                top=max(v or 0 for v in flow['counts']) or 1
                for i,count in enumerate(flow['counts']):
                    x=step*(i+.5);height=96*(count or 0)/top
                    if count:
                        graph.create_rectangle(x-step*.29,125-height,x+step*.29,125,fill='#30684f' if i>=4 else '#947049',outline='')
                    graph.create_text(x,114-height,text=money(count) if count else '—',fill='#402c17',font=(UI_FONT,9,'bold'))
                    graph.create_text(x,140,text=datetime.fromtimestamp((flow['day']-7+i)*86400,timezone.utc).strftime('%d/%m'),fill='#493525')
            graph.bind('<Configure>',plot)
        hint(demand_tab,f"Cenário conservador: receita líquida −{cfg.get('margem_seguranca',3):g}% e custo +{cfg.get('margem_seguranca',3):g}%. Para anúncio ou venda sem livro completo, o preço também é limitado à referência disponível. O volume diário limita o efeito de picos e de quedas recentes. A cobertura pode ser parcial.")
        hint(demand_tab,"Priorizar exige margem, volume e ofertas observadas. Confira as ordens antes de negociar. Vendas diretas dependem das ordens de compra disponíveis.")

        metrics=tk.Frame(general,bg='#ecd0a9');metrics.pack(fill='x',pady=(0,8))
        for i,(title,value,fg) in enumerate([('RESULTADO',label,color),('LUCRO DO LOTE',money(r.get('total')),'#3d6428' if (r.get('total') or 0)>0 else '#922e27' if (r.get('total') or 0)<0 else '#54351d'),('CAPITAL NECESSÁRIO',money(r.get('capital')),'#54351d'),('RETORNO (ROI)',money(r.get('roi'),1)+('%' if r.get('roi') is not None else ''),'#54351d')]):
            metrics.columnconfigure(i,weight=1,uniform='metric');card=tk.Frame(metrics,bg='#f4dfbd',highlightthickness=1,highlightbackground='#b69970',padx=10,pady=10);card.grid(row=0,column=i,sticky='nsew',padx=3)
            tk.Label(card,text=title,bg='#f4dfbd',fg='#76583c',font=(UI_FONT,9,'bold')).pack(anchor='w');tk.Label(card,text=value,bg='#f4dfbd',fg=fg,font=(UI_FONT,16,'bold')).pack(anchor='w',pady=(4,0))
        section(general,'Onde realizar a operação')
        route=ttk.Frame(general,style='DetailPaper.TFrame');route.pack(fill='x')
        for i,(title,value) in enumerate([('1. Comprar',', '.join(CITY_LABEL.get(c,c) for c in r.get('buycities',())) or '—'),('2. Produzir',', '.join(CITY_LABEL.get(c,c) for c in r.get('prodcities',())) or 'Não se aplica'),('3. Vender',CITY_LABEL.get(r.get('dest'),r.get('dest')) or '—')]):
            route.columnconfigure(i,weight=1,uniform='route');f=ttk.Frame(route,style='DetailPaper.TFrame',padding=6);f.grid(row=0,column=i,sticky='nsew');ttk.Label(f,text=title,style='DetailSection.TLabel').pack(anchor='w');ttk.Label(f,text=value,style='DetailPaper.TLabel',wraplength=240).pack(anchor='w')
        kg=hist.WEIGHTS.get(r['uid'])
        if r.get('op')=='Revenda':
            text=(f"Peso {money(kg,4)} kg/un.  •  Lote {money(kg*r['qty'],3)} kg  •  Lucro/kg {money(hist.weight_cell(r,'profitkg'),2)}" if kg else 'Peso indisponível no catálogo.')
            if self.cfg.get('carga_kg'):text+=f"  •  Limite por carga e lote {hist.capacity(self.cfg,r['uid'])} un."
            ttk.Label(general,text=text,style='DetailSection.TLabel').pack(anchor='w')
        section(general,'Valores da operação')
        values=ttk.Frame(general,style='DetailPaper.TFrame');values.pack(fill='x')
        for i,(title,k,dec) in enumerate([('Quantidade','qty',0),('Custo por unidade','cost',2),('Venda por unidade (cálculo)','price',2),('Lucro por unidade','profit',2),('Foco necessário','focus',0),('Vendas por dia','volume',1)]):
            row,col=divmod(i,2);values.columnconfigure(col,weight=1);f=ttk.Frame(values,style='DetailPaper.TFrame',padding=(6,3));f.grid(row=row,column=col,sticky='ew');ttk.Label(f,text=title,style='DetailPaper.TLabel').pack(side='left');ttk.Label(f,text=money(r.get(k),dec),style='DetailPaper.TLabel',font=(UI_FONT,11,'bold')).pack(side='right')
        if r.get('plan'):
            actions=ttk.Frame(general,style='DetailPaper.TFrame');actions.pack(fill='x',pady=8);qv=tk.StringVar(value=str(int(r['qty'] or r.get('output',1))))
            ttk.Label(actions,text='Simular quantidade:',style='DetailPaper.TLabel').pack(side='left');ent=ttk.Entry(actions,textvariable=qv,width=9);ent.pack(side='left',padx=5)
            def submit(validate):
                if self.detail_stale:return
                if self.detail_row is not r:self.open_detail(self.detail_row,tab_label='Visão geral');return
                try:q=int(qv.get());assert q>0
                except (ValueError,AssertionError):messagebox.showerror('Quantidade','Informe um inteiro positivo.');return
                self.change_quantity(r,q,validate)
            ent.bind('<Return>',lambda e:submit(False));ttk.Button(actions,text='Recalcular',command=lambda:submit(False)).pack(side='left',padx=4);ttk.Button(actions,text='Validar com ofertas',command=lambda:submit(True)).pack(side='left',padx=4)
        section(general,'Como interpretar')
        hint(general,f"Motivo: {r.get('status','—')}  •  Base: {r.get('depth','—')}  •  Venda: {r.get('method') or '—'}")
        hint(general,{'Lucro':'Operação com margem positiva nos dados disponíveis. Não garante venda nem estoque.', 'Prejuízo':'O custo calculado supera a receita líquida.','Sem margem':'Receita e custo praticamente iguais.','Inviável':'O lote não atende aos limites de capital, foco ou liquidez.','Só cotação':'Existe um preço observado, mas não há base suficiente para calcular uma operação confiável.','Sem dados':'Não há dados suficientes nos mercados analisados.'}[label])
        if r.get('risk_notes'):hint(general,'Atenção: '+'; '.join(r['risk_notes']))
        hint(general,'Cotação mais antiga usada: '+quote_age(r.get('stamp'))+'  |  '+str(r.get('validation','')))
        citytab=panel('Preços por cidade');hint(citytab,'Compare o mesmo item e encantamento em todos os mercados. Preços observados não garantem disponibilidade atual. Selecione uma cidade para ver as duas fontes e as datas exatas.')
        control=ttk.Frame(citytab,style='DetailPaper.TFrame');control.pack(fill='x')
        ids=list(dict.fromkeys([r['uid'],*r.get('plan',{})]));labels=[display_name(u,self.names)+'  ['+u+']' for u in ids];itemv=tk.StringVar(value=labels[0]);qualv=tk.StringVar(value=QUALITY_LABELS.get(r.get('quality',1),'Normal'))
        ttk.Label(control,text='Item:',style='DetailPaper.TLabel').pack(side='left');ic=ttk.Combobox(control,textvariable=itemv,values=labels,state='readonly',width=38);ic.pack(side='left',padx=5)
        qualities=['Normal','Boa','Excepcional','Excelente','Obra-prima'];ttk.Label(control,text='Qualidade:',style='DetailPaper.TLabel').pack(side='left',padx=(10,0));qc=ttk.Combobox(control,textvariable=qualv,values=qualities,state='readonly',width=13);qc.pack(side='left',padx=5)
        ct=table(citytab,('Cidade','Menor anúncio','Idade anúncio','Maior compra','Idade compra','Histórico real'),(150,125,105,125,105,125));ct.tag_configure('stale',foreground='#805720');ct.tag_configure('excluded',foreground='#922e27')
        selected=ttk.Label(citytab,text='',style='DetailPaper.TLabel',wraplength=850,justify='left');selected.pack(fill='x',anchor='w',pady=5)
        citydata={}
        def current_uid():return ids[labels.index(itemv.get())]
        def show_city(event=None):
            sel=ct.selection()
            if not sel:
                selected.configure(text='Selecione uma cidade visível para consultar as fontes.')
                return
            c=sel[0];data=citydata.get(c,{})
            lines=[CITY_LABEL.get(c,c)+' — comparação das fontes (UTC)']
            for f,title in [('sell_price_min','Anúncio'),('buy_price_max','Compra'),('history','Histórico')]:
                v=data.get(f,{})
                for source in ('local','api'):
                    obs=v.get(source,{})
                    if obs:lines.append(f"{title} / {'AMA' if source=='local' else obs.get('source','API')}: {money(obs['price'],2)} • {obs.get('stamp') or 'sem data'}"+(' • oferta vencida' if obs.get('active') is False else ''))
                if v.get('excluded'):lines.append(v['excluded']+' — não usado no lucro.')
            if len(lines)==1:lines.append('Nenhum registro real disponível nesta cidade para a qualidade selecionada.')
            selected.configure(text='\n'.join(lines))
        city_jobs=queue.Queue();city_seq=[0];city_busy=[False];city_pending=[None]
        def start_city():
            if city_busy[0] or city_pending[0] is None:return
            seq,uid,quality,latest=city_pending[0];city_pending[0]=None;city_busy[0]=True
            def work():
                try:city_jobs.put((seq,city_comparison(cfg,uid,quality,latest),None))
                except Exception as ex:city_jobs.put((seq,None,str(ex)))
            self.start_local_ui_job(work)
            self.after(80,poll_city)
        def poll_city():
            if not ct.winfo_exists():return
            try:seq,values,error=city_jobs.get_nowait()
            except queue.Empty:self.after(80,poll_city);return
            city_busy[0]=False
            if seq==city_seq[0]:
                if error:selected.configure(text='Não foi possível ler o banco local: '+error[:140])
                else:paint_city(values)
            start_city()
        def update_city(event=None):
            city_seq[0]+=1
            city_pending[0]=(city_seq[0],current_uid(),qualities.index(qualv.get())+1,getattr(self,'last_prices',{}))
            selected.configure(text='Consultando preços locais em segundo plano…')
            start_city()
        def paint_city(values):
            prior=ct.selection();ct.clear_rows();citydata.clear();citydata.update(values)
            def val(d):return money(d.get('price'),2 if d.get('price') and d['price']%1 else 0)
            def age(d):return (quote_age(d.get('stamp'))+(' • vencida' if d.get('active') is False else '')) if d else '—'
            for i,c in enumerate(CITIES):
                a,b,h=[citydata[c][f]['selected'] for f in (*LOCAL_FIELDS,'history')]
                xa=citydata[c]['sell_price_min'].get('excluded');xb=citydata[c]['buy_price_max'].get('excluded')
                ct.insert('','end',iid=c,values=(CITY_LABEL.get(c,c),val(a), 'Excluído' if xa else age(a),val(b),'Excluído' if xb else age(b),val(h)),tags=('odd' if i%2 else 'even',)+(('excluded',) if xa or xb else ()))
            ct.selection_set(prior[0] if prior and prior[0] in CITIES else r['dest'] if r.get('dest') in CITIES else CITIES[0]);show_city()
        def open_raw_api():
            import webbrowser
            from urllib.parse import urlencode
            url=f"https://{cfg['servidor']}.albion-online-data.com/api/v2/stats/prices/{quote(current_uid(),safe='@_')}.json?"+urlencode({'locations':','.join(CITIES),'qualities':'1,2,3,4,5'})
            webbrowser.open(url)
        ttk.Button(control,text='Recarregar registros',command=update_city).pack(side='left',padx=4);ttk.Button(control,text='Conferir API',command=open_raw_api).pack(side='left',padx=4)
        ic.bind('<<ComboboxSelected>>',lambda e:(qualv.set(QUALITY_LABELS.get(r.get('quality',1),'Normal') if current_uid()==r['uid'] else 'Normal'),update_city()));qc.bind('<<ComboboxSelected>>',update_city);ct.bind('<<TreeviewSelect>>',show_city)
        materials=panel('Materiais e ofertas');hint(materials,'Materiais do plano para cada unidade produzida. A quantidade líquida considera o retorno de recursos; o estoque inicial utiliza a quantidade bruta.')
        if r.get('plan'):
            mt=table(materials,('Material','Compra em','Qtd. líquida/un','Qtd. bruta/un','Qtd. bruta lote'),(310,150,120,120,135),height=5)
            for i,(u,amounts) in enumerate(r['plan'].items()):
                city=r.get('input_quotes',{}).get(u,{}).get('city','—');mt.insert('','end',values=(display_name(u,self.names),CITY_LABEL.get(city,city),money(amounts[1],2),money(amounts[0],2),money(amounts[0]*(r.get('qty') or 0),2)),tags=('odd' if i%2 else 'even',))
        else:hint(materials,'Não há plano de produção ou compra calculável para esta linha.')
        detail=re.sub(r'\bT[0-9]+_[A-Z0-9_]+(?:@[0-9]+)?',lambda m:display_name(m.group(),self.names),r['detail'])
        if r.get('depth_report'):detail+=depth_report_text(r['depth_report'],self.names,r['method'])
        else:detail+='\n\nSem profundidade validada. Ofertas locais são observações parciais, não estoque total.'
        text_area(materials,detail)
        technical=panel('Fontes e cálculo');tax=(cfg['imposto_premium'] if cfg['premium'] else cfg['imposto_sem_premium'])/100;extra=cfg['taxa_ordem']/100 if r['method']=='Ordem' else 0
        lines=[f"Item: {r['uid']}",f"Motivo detalhado: {r.get('status')} | {r.get('validation','')}",f"Base: {r.get('depth')} | Método: {r.get('method')}",f"Data mais antiga usada (UTC): {r.get('stamp') or '—'}",'']
        if r.get('plan') and r.get('price') is not None:lines.extend([f"Receita líquida/un = {money(r['price'],2)} × (1 − {tax:.2%} − {extra:.2%}) = {money(r['price']*(1-tax-extra),2)}",'Lucro/un = receita líquida − custo líquido. ROI = lucro do lote / capital inicial × 100.',''])
        obs=observed_quote_for_row(r,prices);lines.extend([f"Cotação real: {money(obs.get('price'),2)} | {obs.get('stamp') or '—'} | {obs.get('source','—')}",f"Preço usado na linha: {money(r.get('price'),2)} | Referência histórica: {money(r.get('reference'),2)}",'Compra e venda usam cotações reais datadas. Histórico e consenso regional filtram extremos (10x ou mais); preços originais não são modificados. Valores validados usam profundidade observada filtrada.',''])
        for u,info in r.get('input_quotes',{}).items():lines.append(f"Insumo {display_name(u,self.names)} — {info['city']} | {info.get('stamp') or 'sem data'} UTC | {quote_age(info.get('stamp'))}")
        if r['key'] in self.previous and self.previous[r['key']] is not None and r.get('profit') is not None:lines.append(f"Lucro/un anterior: {money(self.previous[r['key']],2)} | Variação: {money(r['profit']-self.previous[r['key']],2)}")
        lines+=['','As APIs externas compartilham dados comunitários AODP. A captura AMA é local. Valores antigos são informativos; nenhuma oferta garante execução. Cada linha é uma alternativa independente.']
        if field in self.headers:lines.extend(['','Coluna selecionada: '+self.headers[field]])
        text_area(technical,'\n'.join(lines))
        default='Preços por cidade' if field in ('price','raw_quote','raw_age','raw_source','age','reference','volume','quality') else 'Materiais e ofertas' if field in ('cost','depth') else 'Visão geral'
        if field in ('demand','volume','rating','safe','trend','active_days','turnover'):default='Saída'
        purchases=panel('Compras realizadas');self.build_auto_purchases(purchases,r)
        lookup={'Visão geral':general,'Saída':demand_tab,'Preços por cidade':citytab,'Materiais e ofertas':materials,'Fontes e cálculo':technical,'Compras realizadas':purchases}
        self.detail_tab_label=tab_label if tab_label in lookup else default;tabs.select(lookup[self.detail_tab_label]);loaded=[False]
        def tab_change(event=None):
            self.detail_tab_label=tabs.tab(tabs.select(),'text')
            if self.detail_tab_label=='Preços por cidade' and not loaded[0]:loaded[0]=True;update_city()
            if self.detail_tab_label=='Compras realizadas':self.auto_purchase_refresh(True)
        tabs.bind('<<NotebookTabChanged>>',tab_change);tab_change();self.show_page('Detalhes')
    def close_detail(self):
        self.capture.request_tracking(None,{})
        self.auto_session=None;self.auto_key=None;self.auto_purchase_tree=None
        self.show_page('Mercado');self.details_page.pack_forget();self.details_button.pack_forget();self.pages.pop('Detalhes',None);self.navbuttons.pop('Detalhes',None);self.detail_row=None
if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--verificar-bibliotecas':sys.exit(installation_selftest(sys.argv[2]))
    if len(sys.argv)==3 and sys.argv[1]=='--verificar-interface':
        # Test Tk and the packaged icon without launching market or capture workers.
        try:
            test=tk.Tk();test.withdraw();test.iconbitmap(default=str(Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'AMA.ico'));test.update();test.destroy()
            Path(sys.argv[2]).write_text('OK',encoding='utf-8');sys.exit(0)
        except Exception as ex:
            Path(sys.argv[2]).write_text(str(ex),encoding='utf-8');sys.exit(1)
    if sys.platform=='win32':
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('AlbionMarketAnalyzer')
        except Exception:pass
    App().mainloop()
