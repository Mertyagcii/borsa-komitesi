"""Altın veri regresyon testi: sabit tohumlu sentetik piyasada tavan modeli eğitim kodu beklenen ölçü aralığında kalmalı.
Amaç: eğitim koduna (özellik tanımı, walk-forward, kalibrasyon) yapılan bir değişiklik sessizce doğruluğu bozarsa test düşer. Gerçek veri kullanılmaz; sayılar piyasa başarısı değil kodun kararlılığı içindir."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
import pandas as pd
import tavan_model as T

bad = []
def chk(ad, ok, ek=""):
    print(("OK   " if ok else "HATA ") + ad + (" " + ek if ek else ""))
    if not ok: bad.append(ad)

def piyasa(seed=11, n_stock=60, n_day=620):
    rng = np.random.default_rng(seed); idx = pd.bdate_range("2023-01-02", periods=n_day); data = {}
    for k in range(n_stock):
        vol = rng.uniform(0.012, 0.035); base = rng.uniform(5, 60); c = base; rows = []; momentum = 0.0
        for i in range(n_day):
            hot = 1 if (rng.random() < 0.02 or momentum > 0) else 0      # "dikkat çeken" rejim: hacim artar, tavan olasılığı yükselir
            p_t = 0.30 if hot else 0.004
            tavan = rng.random() < p_t
            r = 0.10 if tavan else rng.normal(0, vol)
            o = c * (1 + rng.normal(0, 0.004)); cl = c * (1 + r); hi = max(o, cl) * (1 + abs(rng.normal(0, 0.003))); lo = min(o, cl) * (1 - abs(rng.normal(0, 0.003)))
            if tavan: hi = cl
            v = rng.uniform(2e6, 8e6) * (3.0 if hot else 1.0)
            rows.append((o, hi, lo, cl, v)); c = cl; momentum = 1 if (tavan and rng.random() < 0.6) else 0
        data["S%02d" % k] = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx)
    return data

A = T.build(piyasa())
chk("özellikler üretilir (12 özellik, NaN dışı satır var)", all(f in A.columns for f in T.FEATS) and int(A[T.FEATS].notna().all(axis=1).sum()) > 20000)
O = T.walk_forward(A, T.FEATS)
chk("walk-forward çıktı üretir", O is not None and len(O) > 10000)
m = T.metrics(O)
GOLD_AUC = (0.55, 0.70)   # tohum 11'de ölçülen ≈ 0,61; kod değişikliği bunu bu aralığın dışına itiyorsa incelenmeli
chk("AUC beklenen aralıkta (sentetik sinyal bulunmalı)", GOLD_AUC[0] <= m["auc"] <= GOLD_AUC[1], f"auc={m['auc']}")
chk("Brier tabandan iyi (beceri > 0)", m["brier"] < m["brierBase"], f"brier={m['brier']} taban={m['brierBase']}")
chk("taban oran makul (%0,5-%10)", 0.005 < m["base"] < 0.10, f"base={m['base']}")
O2 = T.walk_forward(A, T.FEATS)
chk("tekrarlanabilir: aynı girdi aynı olasılıklar", np.allclose(O.p.to_numpy(), O2.p.to_numpy()))
iso = T.pav_calibration(O.p.to_numpy(), O.y.to_numpy())
cal = T.apply_iso(iso, O.p.to_numpy())
chk("kalibrasyon tekdüze (sıralama bozulmaz)", bool(np.all(np.diff([b for _, b in iso]) >= -1e-9)))
chk("kalibre ortalama olasılık taban orana yakın", abs(float(cal.mean()) - m["base"]) < 0.01, f"{cal.mean():.4f} vs {m['base']}")
sys.exit(1 if bad else 0)
