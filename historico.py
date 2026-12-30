"""Histórico local. Valores armazenados em décimos de milésimo de prata."""
from decimal import Decimal, ROUND_HALF_UP
import math
import time

WEIGHTS = {}


def read_weight(node, base):
    for entry in (node, base):
        try:
            v = float(entry.get('@weight'))
            if math.isfinite(v) and v > 0:
                return v
        except (TypeError, ValueError):
            pass


def capacity(cfg, uid):
    kg = cfg.get('carga_kg', 0)
    if not kg:
        return cfg['lote_max']
    unit = WEIGHTS.get(uid)
    if not unit:
        return 0
    return min(int(Decimal(str(kg)) // Decimal(str(unit))), cfg['lote_max'])


def weight_cell(row, column):
    w = WEIGHTS.get(row['uid'])
    if not w:
        return None
    if column == 'kg':
        return w
    if column == 'load':
        return w * row['qty'] if row.get('qty') else None
    if row.get('profit') is not None:
        return row['profit'] / w


def reconcile_purchases(db):
    """Repair missing mirrored purchases once; never overwrite manual corrections."""
    marker="ama_finance_ready_2"
    if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (marker,)).fetchone():return
    cols='server,uid,quality,city,qty,raw,seen,session,token,oid'
    dest='ama_trades(kind,origin,'+cols+')'
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (marker,)).fetchone():return
        db.execute(f"INSERT OR IGNORE INTO {dest} SELECT 'Compra',source,{cols} FROM ama_auto_purchases")
        db.execute("DROP TRIGGER IF EXISTS ama_record_trade")
        values=','.join('NEW.'+s for s in cols.split(','))
        db.execute(f"""CREATE TRIGGER ama_record_trade AFTER INSERT ON ama_auto_purchases
            BEGIN INSERT OR IGNORE INTO {dest} VALUES('Compra',NEW.source,{values}); END""")
        db.execute("CREATE TABLE ama_finance_ready_2 (version INTEGER)")


def setup(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='ama_finance_ready_1'").fetchone():
        reconcile_purchases(db)
        return
    # All migration statements share a transaction, including backfill and marker.
    try:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='ama_finance_ready_1'").fetchone():
            db.commit()
            return
        db.execute("""CREATE TABLE ama_trades(
            id INTEGER PRIMARY KEY, server TEXT NOT NULL, kind TEXT NOT NULL,
            uid TEXT NOT NULL, quality INTEGER NOT NULL, city TEXT NOT NULL,
            qty INTEGER NOT NULL, raw INTEGER, seen REAL NOT NULL,
            tax REAL DEFAULT 0, fee REAL DEFAULT 0, interest REAL DEFAULT 0,
            other INTEGER DEFAULT 0, origin TEXT, session TEXT, token TEXT,
            oid TEXT, method TEXT DEFAULT 'Direta', parent INTEGER,
            UNIQUE(session,token))""")
        db.execute('CREATE INDEX trade_item ON ama_trades(server,kind,uid,quality,seen)')
        db.execute('CREATE INDEX trade_time ON ama_trades(server,kind,seen)')
        db.execute('CREATE INDEX sales_parent ON ama_trades(parent)')
        cols = 'server,uid,quality,city,qty,raw,seen,session,token,oid'
        dest = 'ama_trades(kind,origin,'+cols+')'
        db.execute(f"INSERT INTO {dest} SELECT 'Compra',source,{cols} FROM ama_auto_purchases")
        values = ','.join('NEW.'+s for s in cols.split(','))
        db.execute(f"""CREATE TRIGGER ama_record_trade AFTER INSERT ON ama_auto_purchases
            BEGIN INSERT OR IGNORE INTO {dest} VALUES('Compra',NEW.source,{values}); END""")
        db.execute("""CREATE TABLE ama_prices(server TEXT,uid TEXT,city TEXT,quality INTEGER,
            field TEXT,price REAL,ts REAL,source TEXT,
            PRIMARY KEY(server,uid,quality,ts,city,field,price)) WITHOUT ROWID""")
        db.execute("""INSERT OR IGNORE INTO ama_prices
            SELECT server,uid,city,quality,field,price,ts,source FROM ama_quality_quotes
            WHERE ts IS NOT NULL AND price>0""")
        db.execute("""INSERT OR IGNORE INTO ama_prices
            SELECT q.server,q.uid,q.city,1,q.field,q.price,q.ts,COALESCE(o.source,'Arquivo anterior')
            FROM last_quotes q LEFT JOIN quote_origins o USING(server,uid,city,field,price,stamp)
            WHERE q.ts IS NOT NULL AND q.price>0""")
        db.execute('CREATE INDEX IF NOT EXISTS ama_local_item_time ON ama_capture_history(server,uid,quality,seen)')
        db.execute('CREATE TABLE ama_finance_ready_1 (version INTEGER)')
        db.execute('CREATE TABLE ama_finance_ready_2 (version INTEGER)')
        db.commit()
    except Exception:
        db.rollback()
        raise


def prices(db, rows):
    db.executemany("INSERT OR IGNORE INTO ama_prices VALUES (?,?,?,?,?,?,?,?)", rows)


def quotes(db, server, uid, quality, offset=0, count=301):
    return db.execute("""SELECT city, field, price, ts, source FROM ama_prices
        WHERE server=? AND uid=? AND quality=?
        UNION ALL SELECT city, CASE side WHEN 'offer' THEN 'sell_price_min' ELSE 'buy_price_max' END,
        price,seen,'Oferta local' FROM ama_capture_history WHERE server=? AND uid=? AND quality=?
        ORDER BY 4 DESC,1,2,3,5 LIMIT ? OFFSET ?""",
        (server,uid,quality,server,uid,quality,count,offset)).fetchall()


def amounts(t):
    # An order pays the creation fee once. Fills pay only tax on the amount sold.
    if t['raw'] is None:
        return None
    gross = t['raw'] * t['qty']
    def percent(key):
        return int((Decimal(gross)*Decimal(str(t[key]))/100).to_integral_value(rounding=ROUND_HALF_UP))
    tax, fee, interest = map(percent, ('tax','fee','interest'))
    costs = tax + fee + interest + t['other']
    cash = {'Compra':-gross,'Venda':gross,'Anúncio':0}[t['kind']] - costs
    return dict(gross=gross,tax=tax,fee=fee,interest=interest,other=t['other'],costs=costs,cash=cash)


def rows(db, server, kind=None, uid=None, quality=None):
    sql = """SELECT t.*, t.qty-COALESCE((SELECT SUM(qty) FROM ama_trades p WHERE p.parent=t.id),0) remaining
             FROM ama_trades t WHERE server=?"""
    args = [server]
    if kind:
        sql+=' AND kind=?'
        args.append(kind)
    if uid:
        sql+=' AND uid=? AND quality=?'
        args.extend((uid,quality))
    cur = db.execute(sql+' ORDER BY seen DESC,id DESC', args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names,r)) for r in cur]


def purchases(db, server, op):
    if op.get('op') not in ('Refino','Craft','Refinar + craft'):
        return rows(db,server,'Compra',op['uid'],op.get('quality',1))
    # Inputs from different recipes must not be combined into one lot.
    cur = db.execute("""SELECT t.* FROM ama_trades t JOIN ama_auto_sessions s USING(session,server)
        WHERE t.server=? AND kind='Compra' AND CASE WHEN json_valid(s.operation)
        THEN json_extract(s.operation,'$.key') END=? ORDER BY t.seen DESC,t.id DESC""",
        (server,op.get('key')))
    names = [c[0] for c in cur.description]
    return [dict(zip(names,r)) for r in cur]


def save_trade(db, server, kind, uid, quality, city, qty, raw, tax=0, fee=0,
               interest=0, other=0, method='Direta', parent=None, seen=None, edit=None):
    if kind not in ('Compra','Venda','Anúncio') or not uid or not city or quality not in range(1,6):
        raise ValueError('Confira a operação, item, qualidade e cidade.')
    if not (type(qty) is int and 1 <= qty < 2**31 and type(raw) is int and 0 < raw < 2**63
            and type(other) is int and 0 <= other < 2**63):
        raise ValueError('Confira a quantidade, o preço e os custos adicionais.')
    if any(not math.isfinite(v) or v < 0 or v > 100 for v in (tax,fee,interest)):
        raise ValueError('Informe percentuais de 0 a 100.')
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    if parent:
        order = db.execute("""SELECT qty-COALESCE((SELECT SUM(qty) FROM ama_trades WHERE parent=o.id
            AND id<>?),0),seen FROM ama_trades o WHERE id=? AND server=? AND uid=? AND quality=?
            AND city=? AND kind='Anúncio'""",(edit or -1,parent,server,uid,quality,city)).fetchone()
        if not order or kind!='Venda' or qty>order[0] or fee or (seen is not None and seen<order[1]):
            raise ValueError('Confira o saldo do anúncio, a data e a taxa já paga.')
    if kind=='Anúncio' and tax:
        raise ValueError('O imposto só é cobrado na venda.')
    if edit:
        filled = db.execute('SELECT COALESCE(SUM(qty),0) FROM ama_trades WHERE parent=?',(edit,)).fetchone()[0]
        if filled>qty:
            raise ValueError('A quantidade é menor que o total já vendido.')
        cur=db.execute("""UPDATE ama_trades SET qty=?,raw=?,tax=?,fee=?,interest=?,other=?,
            origin='Ajustado manualmente' WHERE id=? AND server=? AND kind=? AND uid=?
            AND city=? AND quality=? AND parent IS ?""",
            (qty,raw,tax,fee,interest,other,edit,server,kind,uid,city,quality,parent))
        if not cur.rowcount:
            raise ValueError('Registro não encontrado neste servidor.')
        return edit
    return db.execute("""INSERT INTO ama_trades(server,kind,uid,quality,city,qty,raw,
        seen,tax,fee,interest,other,origin,method,parent) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (server,kind,uid,quality,city,qty,raw,time.time() if seen is None else seen,
        tax,fee,interest,other,'Manual',method,parent)).lastrowid


def bookmark(db, server, current, now=None):
    """Guarda o instante da consulta sem alterar o carimbo da cotação original."""
    when = time.time() if now is None else now
    def collect():
        for (uid, city), entry in current.items():
            for quality, data in [(1,entry), *entry.get('quality_quotes',{}).items()]:
                for key in ('sell_price_min','buy_price_max','history'):
                    obs = data.get('display_quotes',{}).get(key) or {}
                    price = obs.get('price') or data.get(key)
                    if not isinstance(price,(int,float)) or not math.isfinite(price) or price<=0:
                        continue
                    stamp=obs.get('stamp') or data.get(key+'_date') or 'sem data'
                    source=obs.get('source') or 'mercado'
                    yield (server,uid,city,int(quality),key,price,when,f'Salvo • {source} • original {stamp}')
    before=db.total_changes
    prices(db,collect())
    return db.total_changes-before
