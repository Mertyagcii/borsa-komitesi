"""Gece deney hattı: yeni özellik fikirlerini AYNI ileri doğrulama çerçevesinde, AYNI örnek üzerinde mevcut tavan modeline karşı ölçer.
Her deney deneyler/eNNN_ad.py: ID, HIPOTEZ, ozellik(df) -> yeni sütunlar (yalnız o güne kadarki bilgiyle). Koşucu: eşleştirilmiş AUC farkı, gün-blok bootstrap p, iki yarıda işaret kararlılığı.
Çoklu test: tüm deneyler Benjamini-Hochberg (q=0,10) ile birlikte değerlendirilir; "100 denemeden biri şans eseri tutar" tuzağına karşı. OTOMATİK TERFİ YOK: yalnız öneri listesi üretir; önce gölge dönem, karar kullanıcıda.
Çıktı: deney_defteri.json (her koşunun kaydı), deney_raporu.json (son durum + Türkçe özet)."""
import importlib.util
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
Q, MIN_GAIN, BOOT, BUDGET_S = 0.10, 0.003, 200, 45 * 60


def bh(ps, q=Q):
    """Benjamini-Hochberg: p listesi -> aynı sırada bool (reddedilen = anlamlı)."""
    n = len(ps)
    if not n:
        return []
    o = sorted(range(n), key=lambda i: ps[i]); k = 0
    for r, i in enumerate(o, 1):
        if ps[i] <= q * r / n:
            k = r
    keep = set(o[:k])
    return [i in keep for i in range(n)]


def karar(row, anlamli):
    if row["dAuc"] is None:
        return "ölçülemedi"
    if anlamli and row["dAuc"] >= MIN_GAIN and row["isaret"]:
        return "umut var"
    if row["dAuc"] <= 0.001 or row["p"] >= 0.5:
        return "işe yaramaz"
    return "belirsiz"


def load_experiments():
    out = []
    for p in sorted((HERE / "deneyler").glob("e*.py")):
        try:
            spec = importlib.util.spec_from_file_location(p.stem, p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
            out.append(m)
        except Exception as e:
            print("deney yüklenemedi", p.name, e)
    return out


def paired(O1, O2, T, rng):
    """O1/O2: aynı satırlar, p sütunlu. Dönüş: dAuc, dSkill, p (bootstrap), isaret (iki yarıda aynı yön)."""
    y = O1.y.to_numpy(); p1, p2 = O1.p.to_numpy(), O2.p.to_numpy(); dates = O1.date.to_numpy()
    dAuc = T.auc(y, p2) - T.auc(y, p1)
    b = float(np.mean((y.mean() - y) ** 2))
    dSkill = (np.mean((p1 - y) ** 2) - np.mean((p2 - y) ** 2)) / b
    ud = np.unique(dates); idx = {u: np.where(dates == u)[0] for u in ud}
    diffs = []
    for _ in range(BOOT):
        pick = rng.choice(len(ud), size=len(ud), replace=True)
        ii = np.concatenate([idx[ud[k]] for k in pick])
        a1, a2 = T.auc(y[ii], p1[ii]), T.auc(y[ii], p2[ii])
        if a1 is not None and a2 is not None:
            diffs.append(a2 - a1)
    p = float(np.mean(np.array(diffs) <= 0)) if diffs else 1.0
    half = len(ud) // 2; h1 = np.isin(dates, ud[:half]); h2 = ~h1
    def da(m):
        a1, a2 = T.auc(y[m], p1[m]), T.auc(y[m], p2[m]); return None if a1 is None or a2 is None else a2 - a1
    d1, d2 = da(h1), da(h2)
    return dAuc, dSkill, p, bool(d1 is not None and d2 is not None and d1 > 0 and d2 > 0)


def main():
    import tavan_model as T
    t0 = time.time(); data, src = T.load(genis=True)   # üretim tavan modeliyle aynı evren
    if not data:
        print("cache yok: deney atlandı"); return 0
    A = T.build(data)
    pairs = [(n, df) for n, df in data.items() if len(df) > 130]
    exps = load_experiments()
    gp = HERE / "global_gunluk.json"; G = json.loads(gp.read_text(encoding="utf-8")) if gp.exists() else None
    base = None
    defter = json.loads((HERE / "deney_defteri.json").read_text(encoding="utf-8")) if (HERE / "deney_defteri.json").exists() else {"rows": []}
    today = datetime.now(TR).strftime("%Y-%m-%d"); rng = np.random.default_rng(7); new = []
    for m in exps:
        if time.time() - t0 > BUDGET_S:
            print("süre bütçesi doldu, kalan deneyler yarına"); break
        try:
            ex = pd.concat([(m.ozellik(df, G) if getattr(m, "GEREKLI_VERI", False) else m.ozellik(df)).reindex(df.index) for n, df in pairs]); cols = list(ex.columns)
            B = A.copy()
            for c in cols:
                B[c] = ex[c].to_numpy()
            B = B[B[cols].notna().all(axis=1)]
            O1, O2 = T.walk_forward(B, T.FEATS), T.walk_forward(B, T.FEATS + cols)
            if O1 is None or O2 is None or len(O1) != len(O2):
                raise RuntimeError("walk-forward üretilemedi")
            dAuc, dSkill, p, isaret = paired(O1, O2, T, rng)
            new.append({"d": today, "id": m.ID, "hipotez": m.HIPOTEZ, "feats": cols, "n": int(len(O1)), "aucTaban": round(T.auc(O1.y, O1.p), 4), "dAuc": round(dAuc, 4), "dSkill": round(dSkill, 4), "p": round(p, 4), "isaret": isaret})
            print(m.ID, "dAUC", round(dAuc, 4), "p", round(p, 3), "iki yarı aynı yön" if isaret else "iki yarı farklı")
        except Exception as e:
            print(m.ID, "HATA", e); new.append({"d": today, "id": m.ID, "hipotez": getattr(m, "HIPOTEZ", ""), "dAuc": None, "p": 1.0, "isaret": False, "hata": str(e)[:120]})
    defter["rows"] = [r for r in defter["rows"] if not (r["d"] == today and r["id"] in {x["id"] for x in new})] + new
    defter["rows"] = defter["rows"][-1500:]
    (HERE / "deney_defteri.json").write_text(json.dumps(defter, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    rapor(defter)
    return 0


def rapor(defter, root=HERE):
    last = {}
    for r in defter["rows"]:
        last[r["id"]] = r
    L = list(last.values())
    # Çoklu test ailesi KÜMÜLATİF: defterdeki tüm geçmiş ölçümlerin p değerleri (her id'nin her günkü denemesi) BH ailesine girer; "100 denemeden biri şans eseri tutar" tuzağı zamanla büyür.
    # Ölçülemeyen (hata, p=1) satırlar aileyi şişirmesin diye dışarıda; defterde tek ölçüm varsa davranış eskisiyle aynıdır.
    fam = [r for r in defter["rows"] if r.get("dAuc") is not None]
    sig_of = {id(r): s for r, s in zip(fam, bh([r["p"] for r in fam]))}
    for r in L:
        r["karar"] = karar(r, sig_of.get(id(r), False))
    umut = [r["id"] for r in L if r["karar"] == "umut var"]
    ozet = (f"{len(L)} deney ölçüldü (kümülatif aile: {len(fam)} deneme); {len(umut)} tanesi çoklu test düzeltmesinden sonra umut veriyor" + (": " + ", ".join(umut) + ". Otomatik terfi yok: önce 14 gün gölge kayıt, karar sizde." if umut else ". Şimdilik mevcut modele anlamlı katkı yapan fikir yok (beklenen durum: çoğu fikir işe yaramaz).")) if L else "Henüz deney yok."
    (root / "deney_raporu.json").write_text(json.dumps({"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "q": Q, "minGain": MIN_GAIN, "ozet": ozet, "aileN": len(fam), "deneyler": [{k: r.get(k) for k in ("id", "hipotez", "n", "aucTaban", "dAuc", "dSkill", "p", "isaret", "karar", "d")} for r in L]}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(ozet)


if __name__ == "__main__":
    sys.exit(main())
