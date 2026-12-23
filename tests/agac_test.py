import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
import pandas as pd
import deney_agac as G
import deney_kosucu as D
import tavan_model as T

bad = []
def chk(ad, ok):
    print(("OK   " if ok else "HATA ") + ad)
    if not ok: bad.append(ad)

def sentetik(dogrusal_degil, seed=3, gun=420, hisse=40):
    rng = np.random.default_rng(seed)
    d = pd.bdate_range("2020-01-01", periods=gun)
    A = pd.DataFrame({"date": np.repeat(d, hisse)})
    for f in T.FEATS:
        A[f] = rng.normal(size=len(A))
    if dogrusal_degil:   # etkileşim: lojistik göremez, ağaç görür
        z = 3.0 * (A[T.FEATS[0]] * A[T.FEATS[1]]) - 3.2
    else:                # saf gürültü
        z = np.full(len(A), -2.5)
    A["y"] = (rng.random(len(A)) < 1 / (1 + np.exp(-z))).astype(float)
    A["ok"] = True
    return A

A = sentetik(True)
# 1) bloklarda gelecek sızıntısı yok
sizinti = any(tr.date.max() >= te.date.min() for _, tr, te in G.blocks(A, T.FEATS))
chk("bloklar: eğitim tarihleri test başlangıcından önce (sızıntı yok)", not sizinti)
# 2) doğrusal olmayan gerçek sinyali ağaç bulur, çıktı şeması güvenli
o = G.karsilastir(A, T, D, boot=60)
chk("şema: otomatik terfi yok ve gerekli alanlar var", o.get("otomatikTerfi") is False and all(k in o for k in ("aucLojistik", "aucAgac", "dAuc", "p", "isaret", "karar", "n")))
chk("etkileşim sinyalinde ağaç lojistikten belirgin iyi (dAUC > 0.05)", o["dAuc"] is not None and o["dAuc"] > 0.05 and o["isaret"] is True)
# 3) sabit tohum: iki koşu aynı
o2 = G.karsilastir(A, T, D, boot=60)
chk("tekrarlanabilir (aynı tohum, aynı sonuç)", (o["dAuc"], o["p"], o["aucAgac"]) == (o2["dAuc"], o2["p"], o2["aucAgac"]))
# 4) saf gürültüde sahte umut yok
g = G.karsilastir(sentetik(False, seed=5), T, D, boot=60)
chk("gürültüde 'umut var' çıkmaz", g["karar"] != "umut var")
# 5) süre bütçesi 0: ölçülemedi, çökmez
z = G.karsilastir(A, T, D, budget_s=-1, boot=20)
chk("bütçe dolunca çökmeden 'ölçülemedi'", z["karar"] == "ölçülemedi" and z["dAuc"] is None)
sys.exit(1 if bad else 0)
