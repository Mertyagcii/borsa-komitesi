"""Etkileşim araması: tek tek değil, İKİ özelliğin birlikte tanımladığı bölgelerde (ör. "hacim yüksek + zirveye yakın") 5 günlük
fazla getiri (aynı gün likit evren ortalamasına göre) ve yükseliş olasılığı sistematik olarak var mı?
Dürüstlük kuralı: bölgeler İLK %60'lık dönemde seçilir (FDR, gün kümelemeli t), seçilenler hiç görülmemiş SON %40'ta sınanır.
Eğitimde "keşfedilen" bölgelerin sınama dönemindeki gerçek davranışı = gerçek (aşırı uyumsuz) kanıt. Çıktı: interaction_research.json
Kullanım: python interaction_research.py   (eğitim amaçlıdır; getiri vaadi değildir)"""
import itertools
import json
import math
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import tavan_model as T
import yon_model as Y

HERE = T.HERE
OUT = HERE / "interaction_research.json"
TR = timezone(timedelta(hours=3))
H = 5
SPLIT = 0.60
FEATS = Y.FEATS                    # 14 sıralı özellik + 4 piyasa özelliği
MIN_N = 400                        # hücre başına en az gözlem (eğitim döneminde)
Q = 0.10


def cell_stats(B, mask):
    s = B[mask]
    dm = s.groupby("date").ex.mean()
    if len(dm) < 30:
        return None
    neff = max(len(dm) / H, 2)
    t = float(dm.mean() / (dm.std(ddof=1) / math.sqrt(neff) + 1e-12))
    return {"n": int(len(s)), "gun": int(len(dm)), "ex": float(s.ex.mean()), "up": float((s.fwd > 0).mean()), "beat": float((s.ex > 0).mean()), "t": t}


def bh(pv, q=Q):
    m = len(pv); order = np.argsort(pv); mx = -1
    for rank, i in enumerate(order, 1):
        if pv[i] <= q * rank / m:
            mx = rank
    ok = np.zeros(m, bool)
    for rank, i in enumerate(order, 1):
        ok[i] = rank <= mx
    return ok


def run():
    data, src = T.load()
    if not data:
        print("cache yok"); return 1
    A = Y.build(data).dropna(subset=["fwd", "ex"] + FEATS).copy()
    dates = np.sort(A.date.unique()); cut = dates[int(len(dates) * SPLIT)]
    # sıralı özellikleri üçe böl (düşük/orta/yüksek); piyasa özelliklerini gün bazında tercil olarak ayır
    lab = ["düşük", "orta", "yüksek"]
    cols = {}
    for f in FEATS:
        if f.startswith("r_"):
            cols[f] = pd.cut(A[f], [-0.01, 1 / 3, 2 / 3, 1.01], labels=lab)
        else:
            dm = A.groupby("date")[f].first()
            q1, q2 = dm.quantile([1 / 3, 2 / 3])
            cols[f] = pd.cut(A[f], [-1e9, q1, q2, 1e9], labels=lab)
    tr, te = A[A.date < cut], A[A.date >= cut]
    rows = []
    pairs = list(itertools.combinations(FEATS, 2))
    for fa, fb in pairs:
        ca, cb = cols[fa], cols[fb]
        for la in lab:
            for lb in lab:
                m = ((ca == la) & (cb == lb)).to_numpy()
                mt = m[(A.date < cut).to_numpy()]
                if mt.sum() < MIN_N:
                    continue
                st = cell_stats(tr, mt)
                if not st:
                    continue
                rows.append({"a": fa, "la": la, "b": fb, "lb": lb, "mask": m, **{k: st[k] for k in ("n", "gun", "ex", "up", "beat", "t")}})
    pv = np.array([math.erfc(abs(r["t"]) / math.sqrt(2)) for r in rows])
    keep = bh(pv)
    sel = [r for r, k in zip(rows, keep) if k]
    out_rows = []
    for r in sel:
        m_te = r["mask"][(A.date >= cut).to_numpy()]
        st = cell_stats(te, m_te) if m_te.sum() >= 100 else None
        out_rows.append({"a": r["a"], "la": r["la"], "b": r["b"], "lb": r["lb"], "train": {k: round(r[k], 3) for k in ("n", "gun", "ex", "up", "beat", "t")},
                         "test": None if not st else {k: round(st[k], 3) for k in ("n", "gun", "ex", "up", "beat", "t")}})
    held = [r for r in out_rows if r["test"] and np.sign(r["test"]["ex"]) == np.sign(r["train"]["ex"])]
    sig_held = [r for r in held if abs(r["test"]["t"]) > 1.65]
    base_up = float((te.fwd > 0).mean())
    out = {"generated": datetime.now(TR).isoformat(timespec="seconds"), "dataTo": str(pd.Timestamp(dates[-1]).date()), "source": src, "H": H, "split": str(pd.Timestamp(cut).date()),
           "tested": len(rows), "selected": len(sel), "selectedTested": sum(1 for r in out_rows if r["test"]), "sameSign": len(held), "sameSignSig": len(sig_held),
           "baseUpTest": round(base_up, 3), "top": sorted(out_rows, key=lambda r: -abs(r["train"]["t"]))[:30],
           "note": "Bölgeler ilk %60'ta seçilir, son %40'ta sınanır. Sınamada işaret tutarsa ve |t|>1,65 ise 'iz'; çoğu keşif sınamada kaybolur (aşırı uyum). Eğitim amaçlı."}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(rows)} bölge sınandı (eğitim), {len(sel)} FDR geçti, sınamada ölçülebilen {out['selectedTested']}, aynı işaret {len(held)}, aynı işaret + |t|>1,65: {len(sig_held)}")
    print(f"son %40 temel yükseliş oranı: {base_up:.3f}; veri → {out['dataTo']}; bölme {out['split']}")
    for r in out["top"][:15]:
        tt = r["test"]
        print(f"{r['a']}={r['la']:6} & {r['b']}={r['lb']:6} | eğitim n={r['train']['n']:6} fazla {r['train']['ex']:+.2f} t={r['train']['t']:+.1f} | sınama " + (f"n={tt['n']} fazla {tt['ex']:+.2f} t={tt['t']:+.1f} yükseliş {tt['up']:.3f}" if tt else "yok"))
    return 0


if __name__ == "__main__":
    sys.exit(run())
