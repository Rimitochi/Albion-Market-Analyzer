"""Indicadores do mercado por produto, qualidade e cidade de destino."""
from statistics import median
from math import floor
import time

LEVELS = ('Priorizar', 'Conferir', 'Cautela', 'Evitar', 'Sem cálculo')


def profile(bucket, today=None):
    """Sete dias UTC completos. Uma observação por dia, nunca soma entre fontes."""
    today = int(time.time() // 86400) if today is None else today
    counts = []
    values = []
    for day in range(today-7, today):
        rec = bucket.get(day)
        if rec:
            _, count, price = rec[0]
            if count > 0 and price > 0:
                counts.append(count)
                values.append(price)
                continue
        counts.append(None)
    if not values:
        return None
    n = len(values)
    daily = [x or 0 for x in counts]
    observed = sum(daily)/7
    # Limita o efeito de um dia isolado e leva em conta uma queda recente.
    typical = median(x for x in daily if x)
    rate = min(sum(min(x, 2*typical) for x in daily)/7, sum(daily[-3:])/3)
    old, new = sum(daily[:4])/4, sum(daily[4:])/3
    change = None
    if sum(bool(x) for x in daily[:4])>=3 and sum(bool(x) for x in daily[4:])>=2:
        change = (new / old - 1)*100
    if not new:
        label = 'Sem sinal recente'
    elif n<3:
        label = 'Poucos dados'
    elif n>=5 and rate>=1000:
        label = 'Muito alta'
    elif n>=5 and rate>=100:
        label = 'Alta'
    elif rate>=10:
        label = 'Média'
    else:
        label = 'Baixa'
    return dict(label=label, active=n, avg=observed, rate=rate, change=change,
                median=median(values), counts=counts, day=today)


def allowed_units(cfg, flow, volume, out, direct=False):
    """Sem observação recente, a triagem mantém apenas uma amostra exploratória."""
    rate = flow['rate'] if flow else volume
    if cfg['exigir_volume'] and (not rate or rate < cfg['vendas_min_dia']):
        return 0
    if rate is None:
        return out if not direct else cfg['lote_max']
    return max(0 if cfg['exigir_volume'] else out, floor(rate*cfg['participacao']/100*cfg['dias']))


def assess(r, cfg, now=None):
    if not r.get('plan'):
        return
    f = r.get('flow')
    qty, price, cost = r['qty'], r['price'], r['cost']
    order = r['method']=='Ordem'
    verified = bool(r.get('depth_report')) and r.get('depth') not in ('Não verificado','Captura parcial','Compra parcial')
    tax = cfg['imposto_premium' if cfg['premium'] else 'imposto_sem_premium']
    net = 1-(tax+(cfg['taxa_ordem'] if order else 0))/100
    stress = cfg.get('margem_seguranca',3)/100
    ref = f['median'] if f else r.get('reference')
    # Risco de preço: não extrapolar um anúncio caro para todo o lote.
    conservative = min(price,ref) if ref and (order or not verified) else price
    unit = conservative*net*(1-stress) - cost*(1+stress)
    safe = unit*qty
    rate = f['rate'] if f else 0
    per_day = rate*cfg['participacao']/100
    days = qty/per_day if per_day and qty else None
    risk = r.get('risk_notes',())
    old = any('acima de 6h' in note for note in risk)
    if now is not None and r.get('price_time') is not None:
        old |= now-r['price_time']>21600
    unreliable = any('Divergência' in note for note in risk)
    unusually_high = (ref and price>ref*1.5) or (r.get('roi') or 0)>150
    if not qty or r['profit']<=0:
        level,why=3,'Sem lucro ou sem lote viável'
    elif unit<=0:
        level,why=3,'Margem desaparece no cenário conservador'
    elif unreliable or unusually_high:
        level,why=2,'Preço ou retorno fora da faixa habitual'
    elif f and now is not None and f['day']!=int(now//86400):
        level,why=2,'Atualize a janela de vendas'
    elif old:
        level,why=2,'Cotação acima de seis horas'
    elif not f or f['active']<3 or not rate:
        level,why=2,'Histórico insuficiente ou sem sinal recente'
    elif rate<cfg['vendas_min_dia'] or (days and days>cfg['dias'] and (order or not verified)):
        level,why=2,'Saída insuficiente para o lote ou prazo'
    elif safe<cfg.get('lucro_minimo',1000) or safe*100 < r['capital']*cfg.get('roi_minimo',5):
        level,why=1,'Abaixo do lucro ou ROI mínimo conservador'
    elif any('Sem referência' in note for note in risk):
        level,why=1,'Falta referência para alguma cotação'
    elif not verified or not r.get('price_time'):
        level,why=1,'Confira o estoque e os preços no jogo'
    else:
        level,why=0,'Margem e saída compatíveis com as ofertas observadas'
    r.update(safe=safe, rating=LEVELS[level], rationale=why, turnover=days)
    if order:r['days']=days
    # Projeção por dia, com piso de um dia para evitar ganho fictício por repetição.
    r['priority']=(4-level,safe/max(1,days or 1) if order or not verified else safe,safe)


def priority(r):
    return tuple(r.get('priority') or (0,0,0))


def summary(r, cfg):
    f=r.get('flow')
    if not f:
        result='Saída sem histórico diário suficiente nesta cidade e qualidade.'
    else:
        trend='sem tendência confiável' if f['change'] is None else f"variação {f['change']:+.0f}%"
        values='  ·  '.join('—' if v is None else f'{v:g}' for v in f['counts'])
        result=(f"Saída {f['label'].lower()}  •  {f['active']}/7 dias com vendas  •  {f['avg']:.1f} un./dia  •  {trend}\n"
                f"Dias completos UTC, do mais antigo ao último  •  {values}   (— sem venda observada)\n"
                f"Ritmo conservador {f['rate']:.1f}/dia  •  sua parcela de {cfg['participacao']:g}% ≈ {f['rate']*cfg['participacao']/100:.1f}/dia")
        if r.get('turnover'):
            result+=f"  •  giro estimado {r['turnover']:.2f} dia(s)"
    if r.get('rating'):
        result+=f"\n{r['rating']}  •  {r['rationale']}  •  lucro conservador {r['safe']:.2f} pratas"
    return result


def station(cfg, recipe, city):
    group='refino' if recipe['ref'] else 'craft'
    rate=cfg.get('estacoes',{}).get(city,{}).get(group,cfg['taxa_nutricao_estacao'])
    usage=0 if recipe['id'].startswith(('T1_','T2_')) else recipe['value']*recipe['out']*.1125*rate/100
    return usage+recipe.get('silver',0),rate
