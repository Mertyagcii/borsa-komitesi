"""Gece deneyi (CANLIYA GİRMEZ): ağaç tabanlı model (HistGradientBoosting) ile mevcut lojistik tavan modelini AYNI ileri doğrulama bloklarında karşılaştırır.
Aynı özellikler (tavan_model.FEATS), aynı bloklar (genişleyen pencere, her blokta yalnız geçmişle eğitim), aynı test satırları; tohum sabit (7).
Ölçüt: AUC, Brier becerisi, gün-blok bootstrap farkı (deney_kosucu.paired), iki yarıda işaret kararlılığı. OTOMATİK TERFİ YOK: yalnız deney_agac.json yazar; model/canlı dosyalara dokunmaz.
Kullanım: python deney_agac.py [--out yol.json] [--budget-s 1200]"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
SEED, BUDGET_S = 7, 20 * 60
HGB = dict(max_iter=150, learning_rate=0.05, max_depth=3, min_samples_leaf=200, l2_regularization=1.0, early_stopping=False, random_state=SEED)


def blocks(A, feats, block=40, min_train=250):
    """tavan_model.walk_forward ile aynı blok sınırları ve aynı eğitim/test koşulları; (i, tr, te) üretir."""
    L = A[A.ok & A[feats].notna().all(axis=1) & A.y.notna()]
    dates = np.array(sorted(L.date.unique()))
    for i in range(min_train, len(dates), block):
        tr = L[L.date < dates[i]]
        te = L[(L.date >= dates[i]) & (L.date < (dates[i + block] if i + block < len(dates) else pd.Timestamp("2100-01-01")))]
        if len(tr) < 5000 or tr.y.sum() < 50 or te.empty:
            continue
        yield i, tr, te


def walk_forward_both(A, T, feats=None, budget_s=BUDGET_S, t0=None, block=40, min_train=250):
    """Her blokta aynı geçmişle iki model eğitir: lojistik (tavan_model ile aynı kırpma/standartlaştırma) ve HistGradientBoosting. Dönüş: (O_lojistik, O_ağaç, tamamlanan blok, toplam blok)."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    feats = feats or T.FEATS; t0 = t0 or time.time()
    L = A[A.ok & A[feats].notna().all(axis=1) & A.y.notna()]
    total = len(range(min_train, len(L.date.unique()), block))
    o1, o2, done = [], [], 0
    for i, tr, te in blocks(A, feats, block, min_train):
        if time.time() - t0 > budget_s:
            print("süre bütçesi doldu; tamamlanan bloklarla karşılaştırılıyor"); break
        lo, hi = tr[feats].quantile(T.CLIP_Q).to_numpy(), tr[feats].quantile(1 - T.CLIP_Q).to_numpy()
        Xtr, Xte = np.clip(tr[feats].to_numpy(), lo, hi), np.clip(te[feats].to_numpy(), lo, hi)
        mu, sd = Xtr.mean(axis=0), np.where(Xtr.std(axis=0) == 0, 1, Xtr.std(axis=0))
        b = T.fit_logit((Xtr - mu) / sd, tr.y.to_numpy())
        a = te.copy(); a["p"] = T.predict(b, (Xte - mu) / sd); a["blk"] = i
        m = HistGradientBoostingClassifier(**HGB).fit(tr[feats].to_numpy(), tr.y.to_numpy().astype(int))
        c = te.copy(); c["p"] = m.predict_proba(te[feats].to_numpy())[:, 1]; c["blk"] = i
        o1.append(a); o2.append(c); done += 1
    if not o1:
        return None, None, 0, total
    return pd.concat(o1), pd.concat(o2), done, total


def karsilastir(A, T, D, budget_s=BUDGET_S, boot=None):
    """A: tavan_model.build çıktısı (veya aynı sütunlu sentetik). Dönüş: şema sözlüğü (otomatik terfi yok)."""
    t0 = time.time()
    if boot:
        D.BOOT = boot
    O1, O2, done, total = walk_forward_both(A, T, budget_s=budget_s, t0=t0)
    out = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "otomatikTerfi": False, "tohum": SEED, "ozellikler": list(T.FEATS), "agacAyar": HGB, "blokTamam": done, "blokToplam": total}
    if O1 is None or len(O1) != len(O2):
        out.update({"n": 0, "dAuc": None, "p": 1.0, "isaret": False, "karar": "ölçülemedi", "ozet": "Karşılaştırma üretilemedi (veri yetersiz)."})
        return out
    rng = np.random.default_rng(SEED)
    dAuc, dSkill, p, isaret = D.paired(O1, O2, T, rng)
    base = float(O1.y.mean()); bb = float(np.mean((base - O1.y) ** 2))
    skill = lambda O: round(1 - float(np.mean((O.p - O.y) ** 2)) / bb, 4)
    karar = "umut var" if (dAuc >= D.MIN_GAIN and p < 0.05 and isaret) else ("işe yaramaz" if dAuc <= 0.001 or p >= 0.5 else "belirsiz")
    out.update({"n": int(len(O1)), "gunSayisi": int(O1.date.nunique()), "aralik": [str(O1.date.min())[:10], str(O1.date.max())[:10]], "taban": round(base, 4),
                "aucLojistik": round(T.auc(O1.y, O1.p), 4), "aucAgac": round(T.auc(O2.y, O2.p), 4), "dAuc": round(dAuc, 4),
                "brierBecerisiLojistik": skill(O1), "brierBecerisiAgac": skill(O2), "dBrierBecerisi": round(dSkill, 4),
                "p": round(p, 4), "isaret": bool(isaret), "karar": karar, "sureS": round(time.time() - t0, 1)})
    out["ozet"] = (f"Ağaç modeli lojistiğe göre AUC farkı {out['dAuc']:+.4f} (p={out['p']}, iki yarıda " + ("aynı yön" if isaret else "farklı yön") + f"); karar: {karar}. "
                   "Tek tek deney; çoklu test düzeltmesi yok; otomatik terfi yok, önce gölge dönem.")
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    path = HERE / "deney_agac.json"; budget = BUDGET_S
    if "--out" in argv:
        path = Path(argv[argv.index("--out") + 1])
    if "--budget-s" in argv:
        budget = float(argv[argv.index("--budget-s") + 1])
    import tavan_model as T
    import deney_kosucu as D
    data, src = T.load(genis=True)   # üretim tavan modeliyle aynı evren
    if not data:
        print("cache yok: ağaç deneyi atlandı"); return 0
    A = T.build(data)
    out = karsilastir(A, T, D, budget_s=budget); out["kaynak"] = src
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(out["ozet"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
