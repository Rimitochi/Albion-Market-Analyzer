"""Geometria da área visível do Canvas de mercado (sem dependência de Tk)."""
import math

def row_range(count, row_height, top, height, margin=2):
    start = max(0, min(count, math.floor(top / row_height) - margin))
    end = max(start, min(count, math.ceil((top + max(1, height)) / row_height) + margin))
    return start, end

def columns_in_view(cols, left, width, margin=120):
    start, end = max(0, left-margin), left+max(1,width)+margin
    x = 0
    out = []
    for key, label, w in cols:
        if x + w > start and x < end:
            out.append((key, label, w, x))
        x += w
    return tuple(out)
