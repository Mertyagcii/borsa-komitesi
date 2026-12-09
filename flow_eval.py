"""Yeni veri alanı (takas/AKD/derinlik türevleri) tahmin gücünü ARTIRIYOR MU? Otomatik, FDR'li, eğitim amaçlı.
Fikir: mevcut yön motorunun örneklem-dışı puanı (raw, yon_model A hedefi) kontrol edilir; yeni özelliğin ek bilgisi Fama-MacBeth ile ölçülür:
  gün gün:  ex (aynı gün evrene göre 5g fazla getiri) ~ z(raw) + z(özellik)   ->  özellik katsayısının zaman ortalaması ve t'si (etkin n = gün/5).
Kanıt eşiği (hepsi birlikte): en az MIN_DAYS gün, Benjamini-Hochberg (q=0,10) geçsin, iki yarıda AYNI işaret, ve |t| >= T_MIN.
Çıktı: flow_eval.json (yalnızca toplulaştırılmış sayılar; hisse/gün verisi yok -> lisans nedeniyle yayınlanabilir). python flow_eval.py"""
import json
import math
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import flow_data as F

HERE = F.HERE
OUT = HERE / "flow_eval.json"
TR = timezone(timedelta(hours=3))
MIN_DAYS = 60
T_MIN = 2.5
H = 5


def zrank(s):
    return s.rank(pct=True) - 0.5


def fm(L, f):
    """Gün gün kesit regresyonu: ex ~ 1 + z(raw) + z(f). Döner: günlük f katsayıları (Seri)."""
    co = {}
    for d, s in L.groupby("date"):
        s = s.dropna(subset=["ex", "raw", f])
        if len(s) < 40 or s[f].nunique() < 5:
            continue
        M = np.column_stack([np.ones(len(s)), zrank(s.raw).to_numpy(), zrank(s[f]).to_numpy()])
        co[d] = np.linalg.lstsq(M, s.ex.to_numpy(), rcond=None)[0][2]
    return pd.Series(co).sort_index()


def tval(c):
    c = c.dropna()
    if len(c) < 15:
        return 0.0
    neff = max(len(c) / H, 2)
    return float(c.mean() / (c.std(ddof=1) / math.sqrt(neff) + 1e-12))


def bh(pv, q=0.10):
    m = len(pv); order = np.argsort(pv); mx = -1
    for rank, i in enumerate(order, 1):
        if pv[i] <= q * rank / m:
            mx = rank
    return np.array([rank <= mx for rank in np.argsort(np.argsort(pv)) + 1]) if mx > 0 else np.zeros(m, bool)


def evaluate(L, feats, min_days=MIN_DAYS, t_min=T_MIN):
    """L: sütunlar date, name, ex, raw + özellikler. Döner: [{f, days, coef, t, t1, t2, verdict}] ."""
    rows = []
    for f in feats:
        c = fm(L, f)
        if len(c) < min_days:
            rows.append({"f": f, "days": int(len(c)), "verdict": f"yetersiz tarih ({len(c)}/{min_days} gün)"})
            continue
        h = len(c) // 2
        rows.append({"f": f, "days": int(len(c)), "coef": round(float(c.mean()), 4), "t": round(tval(c), 2), "t1": round(tval(c.iloc[:h]), 2), "t2": round(tval(c.iloc[h:]), 2)})
    ev = [r for r in rows if "t" in r]
    if ev:
        pv = np.array([math.erfc(abs(r["t"]) / math.sqrt(2)) for r in ev]); ok = bh(pv)
        for r, o in zip(ev, ok):
            same = r["t1"] * r["t2"] > 0 and np.sign(r["t1"]) == np.sign(r["t"])
            r["fdr"] = bool(o)
            r["verdict"] = "KANITLI" if o and same and abs(r["t"]) >= t_min else "zayıf iz" if o else "ayırt etmiyor"
    return rows


def baseline_table():
    """Mevcut motorun örneklem-dışı puanı (yon_model A) + ex. Geçmiş uzun olduğundan sağlam; yalnızca yeni veri olan günler değerlendirmeye girer."""
    import tavan_model as T
    import yon_model as Y
    data, _ = T.load()
    if not data:
        return None
    A = Y.build(data).dropna(subset=Y.FEATS + ["ex", "yA"])
    W = Y.walk_forward(A, "yA", Y.FEATS)
    return None if W is None else W[["date", "name", "ex", "raw"]]


def main():
    if not F.OUT.exists():
        res = {"status": "veri yok", "detail": "private_data/flow_features.csv yok; API/CSV bağlanınca flow_data.py ile üretilir", "features": []}
        print("flow_eval: " + res["detail"])
    else:
        fe = pd.read_csv(F.OUT, parse_dates=["date"])
        base = baseline_table()
        if base is None:
            print("flow_eval: temel tablo yok (cache)"); return 1
        L = base.merge(fe, on=["date", "name"], how="inner")
        cols = [c for c in fe.columns if c not in ("date", "name")]
        rows = evaluate(L, cols)
        res = {"status": "değerlendirildi", "days": int(L.date.nunique()), "rows": int(len(L)), "features": rows, "minDays": MIN_DAYS, "tMin": T_MIN}
        for r in rows:
            print(f"{r['f']:14} {r['verdict']:28} gün={r['days']} " + (f"katsayı={r['coef']:+.4f} t={r['t']:+.2f} (yarılar {r['t1']:+.2f}/{r['t2']:+.2f})" if "t" in r else ""))
    res.update({"generated": datetime.now(TR).isoformat(timespec="seconds"), "note": "Yalnızca toplulaştırılmış sonuç; ham/türetilmiş veri yayınlanmaz (lisans). Kanıt eşiği: ≥60 gün, FDR, iki yarıda aynı işaret, |t|≥2,5."})
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
