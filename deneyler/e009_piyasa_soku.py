"""e009: piyasa geneli tavan SOKU. Teşhis: canlıda en büyük sapma günü (2026-12-14) piyasada tavan sayısının bir günde ~8'den ~47'ye fırladığı gündü; ertesi gün tavan sayısı normale döndü ve
60 hissenin tamamı p>=%53 olarak puanlanıp çoğu tutmadı. Aynı gün tavan yapan hissenin "bireysel" bilgisi, piyasa şokunda zayıf (ortak yükseliş).
Özellik: şok = bugünkü piyasa tavan sıklığı (log) - 20 gün ortalaması; tav0 x şok etkileşimi. Yalnız t kapanışında bilinir (piyasa = tüm hisselerin o günkü getirisi, ileriye bakma yok).
e005'ten farkı: seviye değil SAPMA ve kendi tavanıyla etkileşim."""
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

ID = "e009_piyasa_soku"
HIPOTEZ = "Piyasada bugünkü tavan sıklığının 20 günlük ortalamasından sapması (şok) ve bunun hissenin kendi tavanıyla etkileşimi, ortak piyasa şoklarında bireysel sinyalin zayıfladığını yakalar."
_M = {}


def _piyasa():
    if "m" in _M:
        return _M["m"]
    data = pickle.loads((Path(__file__).parent.parent / "cache" / "ohlcv_wide.pkl").read_bytes())
    T = {}
    for k, df in data.items():
        if k.startswith("XU") or len(df) <= 130:
            continue
        df = df.sort_index(); c, h = df.close.astype(float), df.high.astype(float)
        ret = c / c.shift() - 1
        T[k] = ((ret >= 0.095) & (c >= h * 0.999)).astype(float).where(ret.notna())
    T = pd.DataFrame(T)
    mk = np.log1p(T.sum(axis=1) / T.notna().sum(axis=1).replace(0, np.nan) * 100)
    m = pd.DataFrame({"mkTav": mk})
    m["shock"] = (mk - mk.rolling(20, min_periods=10).mean()).clip(-1.5, 1.5)
    _M["m"] = m
    return m


def ozellik(df):
    m = _piyasa().reindex(df.index)
    c, h = df.close.astype(float), df.high.astype(float)
    tav = ((c / c.shift() - 1 >= 0.095) & (c >= h * 0.999)).astype(float)
    return pd.DataFrame({"mkShock": m.shock, "tavXshock": tav * m.shock}, index=df.index)
