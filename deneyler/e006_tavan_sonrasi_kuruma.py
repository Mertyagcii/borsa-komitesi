"""e006: tek hisse dinamikleri. Son tavandan beri geçen gün, son tavan kapanışından bu yana getiri (tavan sonrası devam/geri verme), hacim kuruması (5g/30g hacim).
Yalnız t gününe kadar olan veri."""
import numpy as np
import pandas as pd

ID = "e006_tavan_sonrasi_kuruma"
HIPOTEZ = "Son tavandan beri geçen süre, son tavan fiyatına göre konum ve hacim kuruması (kısa/uzun hacim oranı), tavan serisi ve sayaçlarının görmediği zamanlama bilgisi taşır."


def ozellik(df):
    c, h, v = df.close.astype(float), df.high.astype(float), df.volume.astype(float)
    ret = c / c.shift() - 1
    tav = ((ret >= 0.095) & (c >= h * 0.999)).to_numpy()
    n = len(c); dsl = np.full(n, 120.0); lastc = np.full(n, np.nan); last = -1
    cv = c.to_numpy()
    for i in range(n):
        if tav[i]:
            last = i
        if last >= 0:
            dsl[i] = min(i - last, 120); lastc[i] = cv[last]
    out = pd.DataFrame(index=df.index)
    out["dslT"] = np.log1p(dsl)
    out["sinceT"] = pd.Series((cv / lastc - 1).clip(-0.5, 1.0) * 100, index=df.index).fillna(0.0)   # tavan yoksa 0
    out["vdry"] = np.log((v.rolling(5).mean() / v.rolling(30).mean()).clip(0.02, 20))
    return out
