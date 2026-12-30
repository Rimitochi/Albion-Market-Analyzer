"""Sessões de fama por personagem. Nenhuma leitura da memória ou ação no jogo."""
from contextlib import closing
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
METRICS = {"pve": "PvE • total", "avalon": "PvE • Avalon",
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
        data = data.get(key)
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


def new_session(server, name, metric, activity, snapshot=None, now=None):
    now = time.time() if now is None else now
    name = name.strip()
    if server not in SERVERS or metric not in METRICS or not name or len(name) > 80:
        raise ValueError("Confira o personagem, servidor e categoria.")
    mode = "api" if snapshot else "manual"
    base = {k: None for k in METRICS}
    if snapshot:
        base = dict(snapshot["values"])
        if base.get(metric) is None:
            raise ValueError("A API não informou a fama da categoria escolhida. Selecione outra ou use o modo manual.")
        name = snapshot["name"]
    else:
        base[metric] = 0
        if metric == "avalon":
            base["pve"] = 0  # apenas a parcela PvE de Avalon registrada manualmente
    return {"id": uuid4().hex, "server": server, "name": name, "metric": metric,
            "activity": activity.strip()[:100], "mode": mode,
            "player_id": snapshot["id"] if snapshot else None,
            "start": now, "last": now, "end": None, "state": "active",
            "baseline": base, "latest": dict(base),
            "stamp": snapshot["stamp"] if snapshot else None,
            "last_note": "", "samples": 1 if snapshot else 0}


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
    if missing:
        parts.append(f"{missing} campo(s) ausente(s)")
    if ignored:
        parts.append(f"{ignored} contador(es) menor(es) ignorado(s)")
    new["last_note"] = "; ".join(parts)
    return new


def add_manual(session, amount, now=None):
    if session["state"] != "active" or session["mode"] != "manual":
        raise ValueError("O lançamento manual só está disponível na sessão manual.")
    n = positive_input(amount)
    new = deepcopy(session)
    key = session["metric"]
    for k in ({key, "pve"} if key == "avalon" else {key}):
        total = nonnegative(new["latest"][k] + n)
        if total is None:
            raise ValueError("O total de fama excede o limite suportado.")
        new["latest"][k] = total
    new["last"] = max(new["last"], time.time() if now is None else now)
    new["samples"] += 1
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


def hourly(session, now=None):
    seconds = duration(session, now)
    result = gain(session)
    return None if seconds < 60 or result is None else round(result * 3600 / seconds)


def finish(session, now=None):
    new = deepcopy(session)
    new["state"] = "finished"
    new["end"] = max(session["last"], time.time() if now is None else now)
    return new


class FameStore:
    """Cada linha pertence a uma sessão independente. SQLite preserva outras instâncias."""
    def __init__(self, root):
        self.path = Path(root) / DB_NAME
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS fame_sessions "
                       "(id TEXT PRIMARY KEY, started REAL NOT NULL, payload TEXT NOT NULL)")

    def save(self, session):
        raw = json.dumps(session, ensure_ascii=False, allow_nan=False)
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute("INSERT INTO fame_sessions VALUES(?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (session["id"], session["start"], raw))

    def history(self):
        with closing(sqlite3.connect(self.path, timeout=3)) as db:
            rows = db.execute("SELECT payload FROM fame_sessions ORDER BY started DESC").fetchall()
        return [json.loads(row[0]) for row in rows]
