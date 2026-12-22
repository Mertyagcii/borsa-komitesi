"""Eğitim-canlı özellik denetimi (train/serve skew): canlı puanlamanın kullandığı TradingView alanlarından (data.json) türetilen özellikler,
aynı günün fiyat geçmişinden (cache/ohlcv_wide.pkl) eğitim koduyla (tavan_model.stock_frame) hesaplanan özelliklerle karşılaştırılır.
Fark büyükse canlı olasılıklar eğitimdekinden sistematik farklı çıkar (canlıda aşırı iddia nedenlerinden biri). Ölçü: fark / eğitim standart sapması (birimsiz).
Çıktı: ozellik_denetimi.json (veri_polisi.py okur). Seans içi ya da farklı gün verisinde karşılaştırma yapılmaz (kapanışla uyuşan hisse < 50 ise 'olculemedi')."""
import json
import math
import pickle
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import tavan_model as T

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
SKIP = {"streak", "cnt20", "cnt60", "ipo"}   # geçmiş gün kaydı gerektirenler (canlıda tavan günlüğünden gelir): bu denetimde karşılaştırılmaz
BIAS_TOL, SPREAD_TOL = 0.15, 0.35        # |medyan fark| > 0,15 sd ya da medyan |fark| > 0,35 sd ise uyarı


def live_feats(s):
    """tavan_daily.features ile AYNI tanım (kopya değil, doğrudan çağrı): tek kaynak."""
    import tavan_daily as D
    import time
    return D.features(s, [], time.time())


def main():
    dp = HERE / "data.json" if (HERE / "data.json").exists() else HERE / "site" / "data.json"
    pk = HERE / "cache" / "ohlcv_wide.pkl"
    model = json.loads((HERE / "tavan_model.json").read_text(encoding="utf-8")) if (HERE / "tavan_model.json").exists() else None
    out = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "durum": "olculemedi", "ayr": "", "ozellikler": []}
    if not (dp.exists() and pk.exists() and model):
        out["ayr"] = "veri, önbellek ya da model yok"; return finish(out)
    stocks = {s["name"]: s for s in json.loads(dp.read_text(encoding="utf-8")).get("stocks", [])}
    data = {k: v.sort_index() for k, v in pickle.loads(pk.read_bytes()).items() if not k.startswith("XU")}
    start_cut = min(df.index[0] for df in data.values()) + pd.Timedelta(days=10)
    sd = dict(zip(model["model"]["feats"], model["model"]["sd"]))
    rows = []
    for n, df in data.items():
        s = stocks.get(n)
        if not s or len(df) < 130 or not s.get("close"):
            continue
        if abs(float(df.close.iloc[-1]) / float(s["close"]) - 1) > 0.01:      # aynı gün değil / seans içi
            continue
        lf = live_feats(s)
        if not lf:
            continue
        tf = T.stock_frame(n, df, start_cut).iloc[-1]
        rows.append({f: (lf[f], float(tf[f])) for f in T.FEATS if f in lf and f not in SKIP and not (isinstance(tf[f], float) and math.isnan(tf[f]))})
    if len(rows) < 50:
        out["ayr"] = f"yalnız {len(rows)} hisse kapanışla uyuştu (en az 50): seans içi ya da farklı gün"; return finish(out)
    bad = []
    for f in [x for x in T.FEATS if x not in SKIP]:
        d = np.array([(r[f][0] - r[f][1]) / (sd.get(f) or 1) for r in rows if f in r])
        if len(d) < 30:
            continue
        item = {"f": f, "n": int(len(d)), "bias": round(float(np.median(d)), 3), "spread": round(float(np.median(np.abs(d))), 3), "p95": round(float(np.percentile(np.abs(d), 95)), 3)}
        item["uyari"] = abs(item["bias"]) > BIAS_TOL or item["spread"] > SPREAD_TOL
        if item["uyari"]:
            bad.append(f)
        out["ozellikler"].append(item)
    out["durum"] = "uyari" if bad else "tamam"
    out["ayr"] = (f"{len(rows)} hissede canlı ve eğitim özellikleri karşılaştırıldı; " + ("FARKLI: " + ", ".join(bad) if bad else "tüm özellikler uyumlu (|medyan fark| ≤ 0,15 sd)"))
    return finish(out)


def finish(out):
    (HERE / "ozellik_denetimi.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(out["durum"], out["ayr"])
    for x in out["ozellikler"]:
        print(" ", x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
