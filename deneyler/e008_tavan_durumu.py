"""e008: tavan DURUMU (bugün tavan mı?) x model. Teşhis (ileri doğrulama, 2025-02..2026-12): tek bir doğrusal model iki farklı dünyayı karıştırıyor.
Bugün tavan KAPATMAMIŞ hisselerde yüksek p (>=%20) gerçekte yarısı kadar tutuyor (öngörü %27, gerçek %14); tavan serisi >=3 ve düşük hacimli (kilit) günlerde ise az öngörüyor (öngörü %39, gerçek %64-82).
Yalnız t gününe kadarki bilgi: tav0 = bugün tavan, tav0 x göreli hacim (kilit etkisi: düşük hacimli tavan = satıcı yok), seri >= 3 (doğrusal olmayan devam)."""
import numpy as np
import pandas as pd

ID = "e008_tavan_durumu"
HIPOTEZ = "Bugün tavan olup olmadığı, tavan günündeki göreli hacim (kilit etkisi) ve seri>=3 bayrağı, doğrusal modelin iki rejimi (tavandan devam / tavan öncesi) karıştırmasını düzeltir."


def ozellik(df):
    c, h, v = df.close.astype(float), df.high.astype(float), df.volume.astype(float)
    ret = c / c.shift() - 1
    tav = ((ret >= 0.095) & (c >= h * 0.999)).astype(int)
    arr = tav.to_numpy(); st = np.zeros(len(arr)); run = 0
    for i, a in enumerate(arr):
        run = run + 1 if a else 0; st[i] = run
    rvol = np.log1p((v / v.rolling(30).mean()).clip(0, 30))
    return pd.DataFrame({"tav0": tav.astype(float), "tav0xrvol": tav * rvol, "stk3": (st >= 3).astype(float)}, index=df.index)
