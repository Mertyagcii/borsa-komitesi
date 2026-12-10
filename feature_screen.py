"""Yeni fiyat/hacim özellikleri ek tahmin gücü veriyor mu, ve hangi UFUKTA? (ücretsiz veriyle tavan arama)
Aday özellikler (hepsi t anında bilinen OHLCV'den): gece/gün içi getiri ayrışması, MAX/MIN (piyango etkisi), çarpıklık, kapanışın aralıktaki konumu (CLV),
yükseliş/düşüş günü hacim oranı, Amihud likidite dışı, oynaklık sıkışması, boşluk sayısı, hacim eğilimi, artık (idiyosinkratik) oynaklık, kısa vade dönüş.
Ölçü: her gün hisse sıralaması ile ileri fazla getiri sıralaması arasındaki Spearman korelasyonu (IC), zaman ortalaması ve t (etkin n = gün/ufuk).
Ufuklar: 1, 5, 10, 21 işlem günü. Kural: ilk %60'ta seçim (BH-FDR q=0,10), son %40'ta AYNI işaret + |t|>1,65 şartı; hayatta kalanlar mevcut özellikler kontrol edilerek
(Fama-MacBeth) ek bilgi açısından sınanır. Çıktı: feature_screen.json. Eğitim amaçlıdır; getiri vaadi değildir."""
import json
import math
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import tavan_model as T
import yon_model as Y

HERE = T.HERE
OUT = HERE / "feature_screen.json"
TR = timezone(timedelta(hours=3))
HS = (1, 5, 10, 21)
SPLIT = 0.60
MIN_TL = 2e7
CONTROLS = ["ret5", "ret21", "ret63", "dist52", "rv", "ltl", "atr"]


def frame(name, df):
    c, o, h, l, v = (df[x].astype(float) for x in ("close", "open", "high", "low", "volume"))
    pc = c.shift(); ret = c / pc - 1
    f = Y.stock_frame(name, df)                                  # mevcut yön motoru özellikleri (kontrol olarak)
    f["on"] = np.log(o / pc); f["id"] = np.log(c / o)
    f["on21"] = f["on"].rolling(21).sum(); f["id21"] = f["id"].rolling(21).sum()
    f["on5"] = f["on"].rolling(5).sum(); f["id5"] = f["id"].rolling(5).sum()
    f["max21"] = ret.rolling(21).max(); f["min21"] = ret.rolling(21).min(); f["max5"] = ret.rolling(5).max()
    f["skew63"] = ret.rolling(63).skew()
    clv = (2 * c - h - l) / (h - l).replace(0, np.nan)
    f["clv5"] = clv.rolling(5).mean(); f["clv21"] = clv.rolling(21).mean()
    up = (c > pc).astype(float)
    f["upvol21"] = (v * up).rolling(21).sum() / v.rolling(21).sum()
    f["amihud"] = np.log((ret.abs() / (c * v).replace(0, np.nan)).rolling(21).mean().clip(lower=1e-14))
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    f["squeeze"] = tr.rolling(5).mean() / tr.rolling(21).mean()
    f["gaps21"] = ((o / pc - 1).abs() > 0.02).astype(float).rolling(21).sum()
    f["vtrend"] = v.rolling(5).mean() / v.rolling(63).mean()
    f["_ret"] = ret
    nxt = o.shift(-1) / c - 1                                   # ertesi açılış boşluğu: tavan/taban açılışında emir dolmaz -> o satırlar sınama dışı
    for H in HS:                                                # UYGULANABİLİR getiri: sinyal kapanışta, emir ertesi AÇILIŞTA, çıkış H. işlem günü kapanışı (1g = açılıştan kapanışa)
        f[f"f{H}"] = ((c.shift(-H) / o.shift(-1) - 1) * 100).where(nxt.abs() < 0.09)
    return f


CAND = ["on21", "id21", "on5", "id5", "max21", "min21", "max5", "skew63", "clv5", "clv21", "upvol21", "amihud", "squeeze", "gaps21", "vtrend", "idvol63"]


def build(data):
    A = pd.concat([frame(n, d) for n, d in data.items() if len(d) > 320]); A["date"] = A.index
    A = A[A.ok & (A.tl >= MIN_TL)].copy()
    mk = A.groupby("date")._ret.transform("mean")
    A["_idr"] = A._ret - mk
    A["idvol63"] = A.groupby("name")._idr.transform(lambda s: s.rolling(63).std())
    for H in HS:
        A[f"x{H}"] = A[f"f{H}"] - A.groupby("date")[f"f{H}"].transform("mean")
    return A


def ic_series(A, f, H):
    s = A.dropna(subset=[f, f"x{H}"])
    g = s.groupby("date")
    rk = g[f].rank(pct=True); rx = s.groupby("date")[f"x{H}"].rank(pct=True)
    d = pd.DataFrame({"date": s.date.values, "a": (rk - 0.5).values, "b": (rx - 0.5).values})
    num = d.assign(p=d.a * d.b).groupby("date").p.mean(); den = d.assign(a2=d.a ** 2, b2=d.b ** 2).groupby("date")[["a2", "b2"]].mean()
    return (num / np.sqrt(den.a2 * den.b2)).dropna()


def tstat(x, H):
    x = np.asarray(x, float); x = x[~np.isnan(x)]
    if len(x) < 30:
        return 0.0
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(max(len(x) / H, 2)) + 1e-12))


def bh(pv, q=0.10):
    m = len(pv); order = np.argsort(pv); mx = 0
    for rank, i in enumerate(order, 1):
        if pv[i] <= q * rank / m:
            mx = rank
    return np.argsort(np.argsort(pv)) + 1 <= mx


def fm_partial(A, f, H, dates_mask):
    """Gün gün x ~ 1 + kontrol sıraları + f sırası : f katsayısı (ek bilgi)."""
    B = A[dates_mask].dropna(subset=CONTROLS + [f, f"x{H}"])
    co = []
    for d, s in B.groupby("date"):
        if len(s) < 60:
            continue
        cols = [np.ones(len(s))] + [(s[c].rank(pct=True) - 0.5).to_numpy() for c in CONTROLS + [f]]
        co.append(np.linalg.lstsq(np.column_stack(cols), s[f"x{H}"].to_numpy(), rcond=None)[0][-1])
    return np.array(co)


def run():
    data, src = T.load()
    if not data:
        print("cache yok"); return 1
    A = build(data)
    dates = np.sort(A.date.unique()); cut = dates[int(len(dates) * SPLIT)]
    rows = []
    for H in HS:
        for f in CAND:
            ic = ic_series(A, f, H)
            tr_, te_ = ic[ic.index < cut], ic[ic.index >= cut]
            rows.append({"f": f, "H": H, "ic": round(float(ic.mean()), 4), "ic_tr": round(float(tr_.mean()), 4), "t_tr": round(tstat(tr_.values, H), 2), "ic_te": round(float(te_.mean()), 4), "t_te": round(tstat(te_.values, H), 2)})
    pv = np.array([math.erfc(abs(r["t_tr"]) / math.sqrt(2)) for r in rows]); sel = bh(pv)
    for r, s in zip(rows, sel):
        r["fdr_tr"] = bool(s)
        r["holds"] = bool(s and np.sign(r["ic_te"]) == np.sign(r["ic_tr"]) and abs(r["t_te"]) > 1.65)
    surv = [r for r in rows if r["holds"]]
    for r in surv:
        co_tr = fm_partial(A, r["f"], r["H"], A.date < cut); co_te = fm_partial(A, r["f"], r["H"], A.date >= cut)
        r["partial_tr_t"] = round(tstat(co_tr, r["H"]), 2); r["partial_te_t"] = round(tstat(co_te, r["H"]), 2)
        r["adds_info"] = bool(r["partial_tr_t"] * r["partial_te_t"] > 0 and abs(r["partial_te_t"]) > 1.65)
    best = {}
    for H in HS:
        rr = [r for r in rows if r["H"] == H]
        best[H] = {"maxAbsIC_te": round(max(abs(r["ic_te"]) for r in rr), 4), "survivors": sum(1 for r in rr if r["holds"]), "addsInfo": sum(1 for r in rr if r.get("adds_info"))}
    out = {"generated": datetime.now(TR).isoformat(timespec="seconds"), "dataTo": str(pd.Timestamp(dates[-1]).date()), "source": src, "split": str(pd.Timestamp(cut).date()),
           "tested": len(rows), "survivors": len(surv), "addsInfo": sum(1 for r in surv if r["adds_info"]), "byHorizon": best, "rows": sorted(rows, key=lambda r: -abs(r["t_te"])),
           "note": "IC = günlük Spearman sıra korelasyonu. İlk %60'ta FDR ile seçilir, son %40'ta işaret + |t|>1,65 aranır; hayatta kalanlar mevcut özellikler kontrol edilerek sınanır. Eğitim amaçlı."}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(rows)} (özellik x ufuk) sınandı; eğitimde FDR geçip sınamada tutan: {len(surv)}; mevcut özelliklere EK bilgi veren: {out['addsInfo']}; veri → {out['dataTo']}, bölme {out['split']}")
    for H, b in best.items():
        print(f"  ufuk {H:>2}g: sınamada en yüksek |IC| {b['maxAbsIC_te']:.4f} | tutan {b['survivors']} | ek bilgi {b['addsInfo']}")
    for r in surv:
        print(f"  {r['f']:9} {r['H']:>2}g IC eğitim {r['ic_tr']:+.4f} (t {r['t_tr']:+.1f}) sınama {r['ic_te']:+.4f} (t {r['t_te']:+.1f}) | kısmi t {r['partial_tr_t']:+.1f}/{r['partial_te_t']:+.1f} -> {'EK BİLGİ' if r['adds_info'] else 'mevcutla örtüşüyor'}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
