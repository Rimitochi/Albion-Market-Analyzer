"""Sessões de fama por personagem. Nenhuma leitura da memória ou ação no jogo."""
from contextlib import closing
from collections import Counter
import unicodedata
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

import requests

DB_NAME = "fama_v1.sqlite3"
SERVERS = {"west": ("Americas", "https://gameinfo.albiononline.com/api/gameinfo"),
           "europe": ("Europa", "https://gameinfo-ams.albiononline.com/api/gameinfo"),
           "east": ("Ásia", "https://gameinfo-sgp.albiononline.com/api/gameinfo")}
# PvE/Avalon é subconjunto de PvE.Total; nunca somar ambos.
METRICS = {"pve": "Combate / up (PvE)", "avalon": "PvE • Avalon",
           "gathering": "Coleta", "crafting": "Craft / refino",
           "fishing": "Pesca", "farming": "Plantação / criação",
           "pvp": "PvP • fama de abates"}
PATHS = {"pve": ("LifetimeStatistics", "PvE", "Total"),
         "avalon": ("LifetimeStatistics", "PvE", "Avalon"),
         "gathering": ("LifetimeStatistics", "Gathering", "All", "Total"),
         "crafting": ("LifetimeStatistics", "Crafting", "Total"),
         "fishing": ("LifetimeStatistics", "FishingFame"),
         "farming": ("LifetimeStatistics", "FarmingFame"),
         "pvp": ("KillFame",)}
MAX_FAME = 10**16
POLL_SECONDS = 120
MIN_QUERY_SECONDS = 30


def lookup(data, path):
    for key in path:
        if not isinstance(data, dict):
            return None
        if key in data:data=data[key]
        else:data=next((v for k,v in data.items() if isinstance(k,str) and k.casefold()==key.casefold()),None)
    return data


def nonnegative(value):
    # Os contadores da API são inteiros. Não converter erro, bool ou ausência em zero.
    return value if type(value) is int and 0 <= value <= MAX_FAME else None


def positive_input(value):
    s = str(value).strip()
    if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+", s) or len(s) > 26:
        raise ValueError("Informe uma quantidade inteira de fama (ex.: 125.000).")
    n = nonnegative(int(s.replace(".", "")))
    if not n:
        raise ValueError("Informe uma quantidade positiva de fama.")
    return n


def profile_stamp(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        n = stamp.timestamp()
        return n if 946684800 <= n <= time.time() + 86400 else None
    except (ValueError, OSError, OverflowError):
        return None


def profile_snapshot(payload, expected_id):
    if not isinstance(payload, dict) or payload.get("Id") != expected_id:
        raise ValueError("Resposta de outro personagem ou perfil inválido.")
    name = payload.get("Name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Perfil sem nome de personagem.")
    values = {k: nonnegative(lookup(payload, path)) for k, path in PATHS.items()}
    # Some API responses use a numeric total directly, or Total alongside
    # resource types. Never count resource subcategories twice.
    stats=lookup(payload,("LifetimeStatistics",))
    for key, paths in {"pve":(("PvE",),), "gathering":(("Gathering","Total"),("Gathering","All"),("Gathering",)),
                       "crafting":(("Crafting",),), "fishing":(("Fishing","Total"),("Fishing",)),
                       "farming":(("Farming","Total"),("Farming",))}.items():
        if values[key] is None:
            for path in paths:
                val=nonnegative(lookup(stats,path))
                if val is not None:values[key]=val;break
    for key, aliases in {"pve":("PvEFame","PveFame"),"gathering":("GatheringFame",),
                         "crafting":("CraftingFame",),"fishing":("FishingFame",),"farming":("FarmingFame",)}.items():
        if values[key] is None:
            for alias in aliases:
                found=nonnegative(lookup(stats,(alias,)))
                if found is None:found=nonnegative(lookup(payload,(alias,)))
                if found is not None:values[key]=found;break
    if all(v is None for v in values.values()):
        raise ValueError("A API não retornou contadores de fama utilizáveis.")
    return {"id": expected_id, "name": name, "values": values,
            "stamp": profile_stamp(lookup(payload, ("LifetimeStatistics", "Timestamp")))}


class ProfileAPI:
    def __init__(self, get=None):
        self.get = get or requests.get

    def _json(self, server, path, params=None):
        if server not in SERVERS:
            raise ValueError("Servidor inválido.")
        response = self.get(SERVERS[server][1] + path, params=params,
                            timeout=(5, 12), headers={"Accept": "application/json",
                                                      "User-Agent": "AlbionMarketAnalyzer"})
        if response.status_code == 429:
            raise ValueError("Limite de consultas da API; aguarde alguns minutos.")
        response.raise_for_status()
        return response.json()

    def find(self, server, name):
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("Informe o nome exato do seu personagem.")
        data = self._json(server, "/search", {"q": name})
        candidates = data.get("players") if isinstance(data, dict) else None
        if not isinstance(candidates, list):
            raise ValueError("Pesquisa indisponível ou em formato inesperado.")
        matches = {p["Id"] for p in candidates if isinstance(p, dict)
                   and isinstance(p.get("Name"), str) and p["Name"].casefold() == name.casefold()
                   and isinstance(p.get("Id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", p["Id"])}
        if len(matches) != 1:
            raise ValueError("Personagem não encontrado de forma única. Confira o nome e o servidor.")
        snap = self.fetch(server, matches.pop())
        if snap["name"].casefold() != name.casefold():
            raise ValueError("O nome retornado não é o personagem solicitado.")
        return snap

    def fetch(self, server, player_id):
        if not isinstance(player_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", player_id):
            raise ValueError("ID de personagem inválido.")
        return profile_snapshot(self._json(server, "/players/" + player_id), player_id)


def new_session(server, name, metric, activity, snapshot=None, now=None, multi=False, mode=None):
    now = time.time() if now is None else now
    name = name.strip()
    if server not in SERVERS or metric not in METRICS or not name or len(name) > 80:
        raise ValueError("Confira o personagem, servidor e categoria.")
    mode = "api" if snapshot else (mode or "manual")
    if mode not in ("api","manual","ocr"):raise ValueError("Fonte inválida.")
    base = {k: None for k in METRICS}
    if snapshot:
        base = dict(snapshot["values"])
        if base.get(metric) is None and not multi:
            raise ValueError("A API não informou a fama da categoria escolhida. Selecione outra ou use o modo manual.")
        name = snapshot["name"]
    else:
        if multi:base={k:0 for k in METRICS}
        base[metric] = 0
        if metric == "avalon":
            base["pve"] = 0  # apenas a parcela PvE de Avalon registrada manualmente
    return {"id": uuid4().hex, "server": server, "name": name, "metric": metric,
            "activity": activity.strip()[:100], "mode": mode,
            "player_id": snapshot["id"] if snapshot else None,
            "start": now, "last": now, "end": None, "state": "active",
            "baseline": base, "latest": dict(base),
            "stamp": snapshot["stamp"] if snapshot else None,
            "last_note": "", "multi": bool(multi), "samples": 1 if snapshot else 0}


def observe(session, snapshot, now=None):
    """Atualiza apenas contadores já conhecidos na linha de base e monotônicos."""
    if session["state"] != "active" or session["mode"] != "api":
        raise ValueError("Não há sessão por API ativa.")
    if snapshot["id"] != session["player_id"]:
        raise ValueError("Perfil diferente do personagem da sessão.")
    new = deepcopy(session)
    stamp, prev_stamp = snapshot["stamp"], session["stamp"]
    now = time.time() if now is None else now
    if stamp is not None and prev_stamp is not None and stamp < prev_stamp:
        raise ValueError("A API retornou uma leitura anterior à última aceita.")
    ignored = 0
    missing = 0
    for key in METRICS:
        old = session["latest"].get(key)
        value = snapshot["values"].get(key)
        if old is None:
            if session.get("multi") and value is not None:
                new["baseline"][key]=value;new["latest"][key]=value
            continue
        if value is None:
            missing += 1
        elif value < old:
            ignored += 1
        else:
            new["latest"][key] = value
    # Campo ausente/reduzido não vira zero, nem altera a linha de base.
    new["last"] = max(session["last"], now)
    if stamp is not None:
        new["stamp"] = stamp
    new["samples"] += 1
    parts = []
    if stamp is not None and stamp==prev_stamp and new["latest"]==session["latest"]:
        parts.append("Perfil ainda não atualizado pela API")
    if missing:
        parts.append(f"{missing} campo(s) ausente(s)")
    if ignored:
        parts.append(f"{ignored} contador(es) menor(es) ignorado(s)")
    new["last_note"] = "; ".join(parts)
    return new


def add_manual(session, amount, now=None, metric=None):
    if session["state"] != "active" or session["mode"] not in ("manual","ocr"):
        raise ValueError("O lançamento manual só está disponível na sessão manual.")
    n = positive_input(amount)
    new = deepcopy(session)
    key = metric or session["metric"]
    if key not in METRICS or (metric and not session.get("multi") and metric!=session["metric"]):raise ValueError("Categoria inválida.")
    for k in ({key, "pve"} if key == "avalon" else {key}):
        total = nonnegative((new["latest"].get(k) or 0) + n)
        if total is None:
            raise ValueError("O total de fama excede o limite suportado.")
        new["latest"][k] = total
    new["last"] = max(new["last"], time.time() if now is None else now)
    new["samples"] += 1
    return new


# Keep a short, durable audit trail, not an unbounded list of screenshots.
SCREEN_LOG_LIMIT=200
SCREEN_SEEN_LIMIT=4096

def apply_screen_batch(session,events):
    """Atomically apply confirmed OCR events by ID. A UI retry is idempotent."""
    if session["mode"]!="ocr" or session["state"]!="active":
        raise ValueError("Nenhuma sessão de tela ativa.")
    new=deepcopy(session)
    seen=list(new.get("screen_ids",[]));known=set(seen)
    log=list(new.get("screen_log",[]))
    for serial,key,amount,raw,stamp in events:
        if type(serial) is not int or serial<=0 or key not in ("pve","gathering"):
            raise ValueError("Leitura de fama inválida.")
        if serial in known:continue
        n=positive_input(amount)
        total=nonnegative((new["latest"].get(key) or 0)+n)
        if total is None:raise ValueError("Total de fama excede o limite.")
        new["latest"][key]=total;new["last"]=max(new["last"],float(stamp))
        new["samples"]+=1
        known.add(serial);seen.append(serial)
        log.append({"id":serial,"metric":key,"amount":n,"raw":str(raw)[:340],"stamp":float(stamp),"undone":False})
        new["last_note"]="Leitura confirmada: "+str(n)+" • "+METRICS[key]
    new["screen_ids"]=seen[-SCREEN_SEEN_LIMIT:]
    new["screen_log"]=log[-SCREEN_LOG_LIMIT:]
    return new

def undo_screen_event(session,serial):
    if session["mode"]!="ocr" or session["state"]!="active":
        raise ValueError("Só é possível corrigir a sessão de tela ativa.")
    new=deepcopy(session)
    row=next((r for r in new.get("screen_log",[]) if r["id"]==serial),None)
    if not row or row.get("undone"):raise ValueError("Leitura não encontrada ou já removida.")
    key=row["metric"]
    if gain(new,key)<row["amount"]:raise ValueError("O lançamento excede o total desta categoria.")
    new["latest"][key]-=row["amount"];row["undone"]=True
    new["last_note"]="Leitura "+str(serial)+" retirada manualmente."
    return new


def gain(session, metric=None):
    key = metric or session["metric"]
    a, b = session["baseline"].get(key), session["latest"].get(key)
    return None if a is None or b is None else max(0, b - a)


def duration(session, now=None):
    end = session["end"]
    if end is None:
        end = session["last"] if now is None else now
    return max(0, end - session["start"])


def hourly(session, now=None, metric=None):
    seconds = duration(session, now)
    result = gain(session,metric)
    return None if seconds < 60 or result is None else round(result * 3600 / seconds)


def finish(session, now=None):
    new = deepcopy(session)
    new["state"] = "finished"
    new["end"] = max(session["last"], time.time() if now is None else now)
    return new


def visible_events(text, fallback=None):
    """Recognize explicit +N fame notifications; no guesses from bare numbers."""
    events=Counter()
    for raw in str(text or '').splitlines():
        line=''.join(c for c in unicodedata.normalize('NFKD',raw.casefold()) if not unicodedata.combining(c))
        if not re.search(r'\b(?:fama|fame)\b',line):continue
        # No totals/historical statistics; require a gain marker and exactly one number.
        nums=re.findall(r'(?<![0-9.,])\+\s*([0-9]+(?:[., ][0-9]{3})*)(?![0-9.,])',line)
        if len(nums)!=1:continue
        n=nonnegative(int(re.sub(r'[., ]','',nums[0])))
        if not n:continue
        categories=set()
        for k,pattern in {'gathering':r'colet|gather', 'pve':r'combate|pve|combat|monstro|mob',
                          'crafting':r'craft|refin|fabric', 'fishing':r'pesc|fish',
                          'farming':r'plant|farm|criacao', 'pvp':r'pvp|abate|kill'}.items():
            if re.search(pattern,line):categories.add(k)
        key=next(iter(categories)) if len(categories)==1 else fallback if not categories else None
        if key in METRICS:events[key,n]+=1
    return events


def red_fame_events(image, lines, category):
    """Visible red fame icon immediately between + and the primary amount.
    The icon alone does not prove what activity produced fame: the user
    chooses combat or collection. Other icons and parenthesized bonuses are
    deliberately not counted.
    """
    out=Counter()
    if category not in ("pve","gathering"):return out
    rgb=image.convert('RGB')
    for line in lines:
        words=sorted(line.get('words',[]),key=lambda w:w.get('x',0))
        if len(words)<2:continue
        # Only the first marked gain on a line. No amounts inside parentheses.
        if not re.fullmatch(r'\s*\+\s*',str(words[0].get('text',''))):continue
        plus=words[0];num=None;m=None
        for candidate in words[1:4]:
            value=str(candidate.get('text','')).strip()
            if '(' in value and not value[0].isdigit():break
            m=re.match(r'^([0-9]+(?:[.,][0-9]{3})*)(?:$|[ (])',value)
            if m:num=candidate;break
        if num is None:continue
        n=nonnegative(int(re.sub(r'[.,]','',m.group(1))))
        if not n:continue
        h=max(8.,float(num.get('h',0)));x0=float(plus['x'])+float(plus['w'])
        x1=float(num['x']);gap=x1-x0
        if not .30*h<=gap<=2.4*h:continue
        y0=min(float(plus['y']),float(num['y']))-.20*h
        y1=max(float(plus['y'])+float(plus['h']),float(num['y'])+h)+.20*h
        box=(max(0,round(x0)),max(0,round(y0)),min(rgb.width,round(x1)),min(rgb.height,round(y1)))
        if box[0]>=box[2] or box[1]>=box[3]:continue
        pixels=list(rgb.crop(box).getdata())
        red=sum(r>=135 and r>=g*1.55 and r>=b*1.38 and r-g>=55 for r,g,b in pixels)
        if red>=max(6,len(pixels)*.13):out[category,n]+=1
    return out


class VisibleFame:
    """Track notification occurrences; baseline the first frame & avoid repeats."""
    def __init__(self):
        self.previous=None
        self.absent=Counter()
    def reset(self):
        self.previous=None;self.absent.clear()
    def read(self,text,fallback=None,icons=None):
        current=visible_events(text,fallback)
        for key,n in (icons or {}).items():current[key]=max(current.get(key,0),n)
        if self.previous is None:
            self.previous=current;return Counter()
        added=Counter()
        for key,count in current.items():
            if count>self.previous.get(key,0):added[key]=count-self.previous.get(key,0)
            self.absent.pop(key,None)
        for key,count in list(self.previous.items()):
            if current.get(key,0)<count:
                self.absent[key]+=1
                if self.absent[key]<2:current[key]=count
                else:self.absent.pop(key,None)
        self.previous=current
        return added


def apply_visible(session,events,now=None):
    current=session
    for (metric,amount),count in events.items():
        if count>0:current=add_manual(current,amount*count,now,metric)
    return current


class FameStore:
    """Cada linha pertence a uma sessão independente. SQLite preserva outras instâncias."""
    def __init__(self, root):
        self.path = Path(root) / DB_NAME
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS fame_sessions "
                       "(id TEXT PRIMARY KEY, started REAL NOT NULL, payload TEXT NOT NULL)")

    def save(self, session, timeout=3):
        raw = json.dumps(session, ensure_ascii=False, allow_nan=False)
        with closing(sqlite3.connect(self.path, timeout=timeout)) as db, db:
            db.execute("INSERT INTO fame_sessions VALUES(?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (session["id"], session["start"], raw))

    def history(self):
        with closing(sqlite3.connect(self.path, timeout=3)) as db:
            rows = db.execute("SELECT payload FROM fame_sessions ORDER BY started DESC").fetchall()
        return [json.loads(row[0]) for row in rows]
