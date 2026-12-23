"""e007: doğrusal olmama / etkileşim. Mevcut model lojistik-doğrusal; bilinen güçlü ilişkilerin etkileşimleri (güçlü gün x kapanış gün üstünde, hacim x getiri, tavana yakın günler, tavan serisi x kapanış konumu...)."""
import numpy as np
import pandas as pd

ID = "e007_etkilesim"
HIPOTEZ = "Getiri x kapanış konumu, getiri x göreli hacim, tavana yakın (%7-9,5) gün bayrağı, getiri karesi, seri x konum ve sayaç x likidite etkileşimleri doğrusal modelin kaçırdığı ayrımı yakalar."


def ozellik(df):
    c, h, l, v = df.close.astype(float), df.high.astype(float), df.low.astype(float), df.volume.astype(float)
    ret = c / c.shift() - 1
    tav = ((ret >= 0.095) & (c >= h * 0.999)).astype(int)
    arr = tav.to_numpy(); st = np.zeros(len(arr)); run = 0
    for i, a in enumerate(arr):
        run = run + 1 if a else 0; st[i] = run
    st = np.minimum(st, 6)
    r1 = ret.clip(-0.11, 0.11) * 100
    pos = ((c - l) / (h - l).replace(0, np.nan)).fillna(0.5).clip(0, 1)
    rvol = np.log1p((v / v.rolling(30).mean()).clip(0, 30))
    ltl = -np.log((c * v.rolling(30).mean()).clip(lower=1e4))
    cnt20 = tav.rolling(20).sum()
    return pd.DataFrame({"r1xpos": r1 * pos, "r1xrvol": r1 * rvol, "r1sq": r1 ** 2 / 10, "yakin": ((ret >= 0.07) & (ret < 0.095)).astype(float),
                         "stxpos": st * pos, "cnt20xltl": cnt20 * ltl}, index=df.index)
