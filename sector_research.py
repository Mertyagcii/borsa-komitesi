"""Sektör bilgisi 5 günlük fazla getiriyi (aynı gün likit evren ortalamasına göre) öngörüyor mu?
Üç aday sinyal (hepsi t anında bilinen veriyle):
  sek_mom21  : hissenin sektörünün (likit evren, eşit ağırlık) son 21 günlük getirisi            -> sektör momentumu / rotasyon
  sek_mom5   : sektörün son 5 günlük getirisi                                                     -> kısa vade devam/dönüş
  rel5_sek   : hissenin 5g getirisi - sektör 5g getirisi                                          -> sektörüne göre geride/önde kalma (dönüş mü devam mı)
Her sinyal gün içinde sıralanıp 5 dilime (kintil) ayrılır; kintil getirileri ve (Q5 - Q1) farkı ilk %60 / son %40 ayrı raporlanır.
Çıktı: sector_research.json. Eğitim amaçlıdır; getiri vaadi değildir. Kullanım: python sector_research.py"""
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import tavan_model as T
import yon_model as Y

HERE = T.HERE
OUT = HERE / "sector_research.json"
TR = timezone(timedelta(hours=3))
H = 5
SPLIT = 0.60


def sector_map():
    for p in (HERE / "site" / "data.json", HERE / "data.json"):
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            return {s["name"]: s.get("sector") for s in d.get("stocks", []) if s.get("sector")}
    return {}


def tstat(dm):
    dm = dm.dropna()
    neff = max(len(dm) / H, 2)
    return float(dm.mean() / (dm.std(ddof=1) / math.sqrt(neff) + 1e-12)) if len(dm) > 20 else 0.0


def run():
    data, src = T.load()
    sm = sector_map()
    if not data or not sm:
        print("veri/sektör haritası yok"); return 1
    A = Y.build(data).dropna(subset=["fwd", "ex", "ret5", "ret21"]).copy()
    A["sec"] = A.name.map(sm)
    A = A.dropna(subset=["sec"])
    g = A.groupby(["date", "sec"])
    cnt = g.ret21.transform("count")
    A = A[cnt >= 5].copy()                                       # sektörde en az 5 likit hisse
    g = A.groupby(["date", "sec"])
    # kendini dışarıda bırakan sektör ortalaması (hissenin kendi getirisi sinyali şişirmesin)
    n = g.ret21.transform("count")
    for k in ("ret21", "ret5"):
        A["sek_" + k] = (g[k].transform("sum") - A[k]) / (n - 1)
    A["rel5_sek"] = A.ret5 - A.sek_ret5
    A["rel21_sek"] = A.ret21 - A.sek_ret21
    dates = np.sort(A.date.unique()); cut = dates[int(len(dates) * SPLIT)]
    sig = {"sek_mom21": "sek_ret21", "sek_mom5": "sek_ret5", "rel5_sek": "rel5_sek", "rel21_sek": "rel21_sek"}
    res = {}
    for name, col in sig.items():
        A["q"] = A.groupby("date")[col].rank(pct=True)
        A["qi"] = np.minimum((A.q * 5).astype(int), 4) + 1
        out = {"quintiles": {}}
        for part, B in (("egitim", A[A.date < cut]), ("sinama", A[A.date >= cut]), ("tum", A)):
            qs = {}
            for qi in range(1, 6):
                s = B[B.qi == qi]
                dm = s.groupby("date").ex.mean()
                qs[qi] = {"n": int(len(s)), "ex": round(float(s.ex.mean()), 3), "up": round(float((s.fwd > 0).mean()), 3), "beat": round(float((s.ex > 0).mean()), 3), "t": round(tstat(dm), 2)}
            d51 = B[B.qi == 5].groupby("date").ex.mean() - B[B.qi == 1].groupby("date").ex.mean()
            out["quintiles"][part] = {"q": qs, "q5_q1": round(float(d51.mean()), 3), "q5_q1_t": round(tstat(d51), 2)}
        res[name] = out
    obj = {"generated": datetime.now(TR).isoformat(timespec="seconds"), "dataTo": str(pd.Timestamp(dates[-1]).date()), "source": src, "H": H, "split": str(pd.Timestamp(cut).date()),
           "signals": res, "note": "Sektör ortalaması hissenin kendisini dışarıda bırakır. Eğitim ilk %60, sınama son %40. Eğitim amaçlı."}
    OUT.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"veri → {obj['dataTo']}, bölme {obj['split']}")
    for name, o in res.items():
        a, b = o["quintiles"]["egitim"], o["quintiles"]["sinama"]
        print(f"{name:10} Q5-Q1 eğitim {a['q5_q1']:+.2f} (t {a['q5_q1_t']:+.1f}) | sınama {b['q5_q1']:+.2f} (t {b['q5_q1_t']:+.1f}) | sınama Q1 fazla {b['q'][1]['ex']:+.2f} yük {b['q'][1]['up']:.3f}  Q5 fazla {b['q'][5]['ex']:+.2f} yük {b['q'][5]['up']:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
