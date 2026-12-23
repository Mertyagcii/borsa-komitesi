"""e005: piyasa geneli rejim. Aynı gün tüm hisselerdeki tavan sıklığı / yükselen oranı / medyan getiri (t kapanışında bilinir; ileriye bakma yok).
Hipotez: tek-hisse özellikleri aynı kalsa bile piyasa genelinde tavan sıklığı yüksek günlerde taban oran kayar (seviye kayması); doğrusal modelde sabit terim bunu yakalayamaz."""
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

ID = "e005_piyasa_rejimi"
HIPOTEZ = "Piyasa genelindeki günlük tavan sıklığı (bugün ve 20 gün ortalaması), yükselen hisse oranı ve medyan getiri, tek hisse özelliklerinin ötesinde ertesi gün tavan olasılığının seviyesini kaydırır."
_M = {}


def _piyasa():
    if "m" in _M:
        return _M["m"]
    data = pickle.loads((Path(__file__).parent.parent / "cache" / "ohlcv_wide.pkl").read_bytes())
    R, T = {}, {}
    for k, df in data.items():
        if k.startswith("XU") or len(df) <= 130:
            continue
        df = df.sort_index(); c, h = df.close.astype(float), df.high.astype(float)
        ret = c / c.shift() - 1
        R[k] = ret; T[k] = ((ret >= 0.095) & (c >= h * 0.999)).astype(float).where(ret.notna())
    R, T = pd.DataFrame(R), pd.DataFrame(T)
    n = R.notna().sum(axis=1).replace(0, np.nan)
    m = pd.DataFrame({"mkTav": np.log1p(T.sum(axis=1) / n * 100), "mkUp": (R > 0).sum(axis=1) / n * 100, "mkMed": R.median(axis=1).clip(-0.08, 0.08) * 100})
    m["mkTav20"] = m.mkTav.rolling(20, min_periods=10).mean()
    _M["m"] = m
    return m


def ozellik(df):
    m = _piyasa().reindex(df.index)
    return m[["mkTav", "mkTav20", "mkUp", "mkMed"]]
