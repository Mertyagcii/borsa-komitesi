import numpy as np
import pandas as pd

ID = "e004_abd_seansi"
HIPOTEZ = "Önceki ABD seansının getirisi (S&P 500), VIX seviyesi ve dolar/TL değişimi BIST'te ertesi gün tavan olasılığını açıklar (küresel risk iştahı)."
GEREKLI_VERI = True


def _seri(G, k):
    s = (G or {}).get("s", {}).get(k)
    return pd.Series(s["c"], index=pd.to_datetime(s["d"])) if s else None


def ozellik(df, G):
    spx, vix, fx = _seri(G, "spx"), _seri(G, "vix"), _seri(G, "usdtry")
    if spx is None or vix is None or fx is None:
        raise RuntimeError("küresel veri yok (global_gunluk.json)")
    idx = pd.to_datetime(df.index)
    # BIST gününün (t) kapanışında bilinen son ABD seansı: t günü ABD kapanışı BIST kapanışından SONRA olur, bu yüzden bir önceki takvim gününe kadar olan değerler kullanılır (ileriye bakma yok).
    def at(s, f):
        x = f(s); x = x.copy(); x.index = x.index + pd.Timedelta(days=1)
        return x.reindex(idx, method="ffill").to_numpy()
    return pd.DataFrame({"spx1": at(spx, lambda s: (s.pct_change() * 100).clip(-6, 6)), "vixl": at(vix, lambda s: np.log(s)), "fx1": at(fx, lambda s: (s.pct_change() * 100).clip(-8, 8))}, index=df.index)
