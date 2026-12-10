"""Gün içi eğilim puanlaması (kapanıştan sonra, günde bir kez): gunici_model.json ile likit hisseler için ERTESİ GÜN AÇILIŞTAN KAPANIŞA yükseliş olasılığı -> gunici_today.json.
Özellikler candles.json'daki 130 günlük açılış/yüksek/düşük/kapanıştan gunici_model.price_features ile (eğitimle AYNI fonksiyon) + data.json'dan göreli hacim/likidite.
Aynı gün tahminleri gunici_live.json'a [ad, p, fiyat] kaydedilir; ertesi işlem günü gerçek açılış->kapanış getirisiyle skorlanır (tavan/taban açılışı hariç). Kullanım: python gunici_daily.py [site] [--force --root K]."""
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import gunici_model as G
import tavan_daily as D

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
KEEP = 120


def live_frame(c):
    return pd.DataFrame({"open": c["o"], "high": c["h"], "low": c["l"], "close": c["c"], "volume": c.get("v") or [None] * len(c["c"])}, dtype=float)


def raw_row(c, s):
    """Tek hisse için RAW özellik sözlüğü (son çubuk) ya da None."""
    if len(c.get("c", [])) < G.MIN_BARS or any(x is None for x in (c["o"][-1], c["c"][-1])):
        return None
    lf = live_frame(c)
    f = pd.concat([G.price_features(lf), G.vol_features(lf)], axis=1).iloc[-1]
    if f.isna().any():
        return None
    av30 = s.get("av30") or 0; vol = s.get("volume")
    if not av30 or not s.get("close") or vol is None:
        return None
    r = {k: float(f[k]) for k in G.PRICE + G.VOL}
    r["rv"] = vol / av30; r["ltl"] = math.log(max(s["close"] * av30, 1e4))
    return r


def score(stocks, candles, model):
    """Döner: satır listesi (p = ertesi gün açılış->kapanış yükseliş olasılığı)."""
    by = {s["name"]: s for s in stocks}
    raw = {}
    for n, c in candles["stocks"].items():
        s = by.get(n)
        if not s or (s.get("close") or 0) * (s.get("av30") or 0) < model.get("minTl", 0):
            continue
        r = raw_row(c, s)
        if r:
            raw[n] = r
    if len(raw) < 30:
        return []
    df = pd.DataFrame.from_dict(raw, orient="index")
    X = pd.DataFrame(index=df.index)
    for k in G.RAW:
        X["g_" + k] = df[k].rank(pct=True)
    X["mkt5"] = df.ret5.mean(); X["mkt21"] = df.ret21.mean()
    F, mu, sd, b, iso, lo, hi = model["feats"], np.array(model["mu"]), np.array(model["sd"]), np.array(model["b"]), model["iso"], np.array(model["lo"]), np.array(model["hi"])
    Z = (X[F].clip(lo, hi, axis=1).to_numpy() - mu) / sd
    lin = b[0] + Z @ b[1:]
    praw = 1 / (1 + np.exp(-np.clip(lin, -30, 30)))
    p = np.interp(praw, [a for a, _ in iso], [v for _, v in iso])
    rows = []
    for i, n in enumerate(df.index):
        contrib = sorted(((b[j + 1] * Z[i, j], F[j]) for j in range(len(F))), key=lambda t: t[0])
        s = by[n]
        rows.append({"n": n, "d": s.get("description") or "", "px": s["close"], "p": round(float(p[i]), 4), "praw": round(float(praw[i]), 4), "chg": round(s.get("change") or 0, 2),
                     "up": [model["labels"].get(k[2:] if k.startswith("g_") else k, k) for c, k in contrib[::-1][:2] if c > 0.02], "dn": [model["labels"].get(k[2:] if k.startswith("g_") else k, k) for c, k in contrib[:2] if c < -0.02]})
    rows.sort(key=lambda r: r["p"])
    for i, r in enumerate(rows):
        r["rk"] = i + 1               # 1 = en düşük yükseliş olasılığı (gün içi en zayıf görünüm)
    return rows


def resolve(live, candles):
    """Kayıtlı günden sonraki işlem günü varsa açılış->kapanış getirisiyle skorla. Tavan/taban açılışlı (|boşluk| >= %9) satırlar None kalır."""
    dates = candles["dates"]
    for e in live["days"]:
        if "res" in e or e["d"] not in dates:
            continue
        i = dates.index(e["d"]) + 1
        if i >= len(dates):
            continue
        res = []
        for t in e["p"]:
            c = candles["stocks"].get(t[0])
            if not c or i >= len(c["c"]) or not c["o"][i] or not c["c"][i - 1]:
                continue
            gap = c["o"][i] / c["c"][i - 1] - 1
            res.append([t[0], t[1], None if abs(gap) >= 0.09 else round((c["c"][i] / c["o"][i] - 1) * 100, 3)])
        e["res"] = res; e["to"] = dates[i]


def run(site, root=HERE, now=None, force=False):
    data, hist, model, candles = D.jload(Path(site) / "data.json"), D.jload(Path(site) / "history.json"), D.jload(root / "gunici_model.json"), D.jload(Path(site) / "candles.json")
    if not data or not model or not hist or not hist.get("index") or not candles or not candles.get("dates"):
        print("gunici_daily: veri/model yok, atlandı"); return 0
    stocks = data.get("stocks", []); day = hist["index"].get("last")
    if not force and not D.liquid_match(stocks, hist):
        print("gunici_daily: seans içi veri (kapanışla uyuşmuyor), atlandı"); return 0
    if candles["dates"][-1] != day:
        print(f"gunici_daily: mum verisi güncel değil ({candles['dates'][-1]} ≠ {day}), atlandı"); return 0
    if any(("g_" + x) in model.get("feats", []) for x in G.VOL) and not any(c.get("v") for c in candles["stocks"].values()):
        print("gunici_daily: mum verisinde hacim (v) yok; history.py yenilenince gelir, atlandı"); return 0
    live = D.jload(root / "gunici_live.json") or {"days": []}
    resolve(live, candles)
    if live["days"] and live["days"][-1]["d"] == day:
        (root / "gunici_live.json").write_text(json.dumps(live, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("gunici_daily: bugün zaten işlendi (" + day + ")"); return 0
    rows = score(stocks, candles, model)
    if not rows:
        print("gunici_daily: yeterli likit hisse yok, atlandı"); return 0
    live["days"].append({"d": day, "p": [[r["n"], r["p"], r["px"]] for r in rows]})
    live["days"] = live["days"][-KEEP:]
    out = {"asof": day, "generated": (now or datetime.now(TR)).strftime("%Y-%m-%d %H:%M"), "n": len(rows), "rows": rows, "modelDataTo": model.get("dataTo")}
    (root / "gunici_today.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "gunici_live.json").write_text(json.dumps(live, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sd = Path(site)
    if sd.resolve() != root.resolve():
        for f in ("gunici_model.json", "gunici_today.json", "gunici_live.json"):
            if (root / f).exists():
                (sd / f).write_text((root / f).read_text(encoding="utf-8"), encoding="utf-8")
    print("gunici_daily:", day, "| evren", len(rows), "| en zayıf 5:", [(r["n"], r["p"]) for r in rows[:5]], "| en güçlü 5:", [(r["n"], r["p"]) for r in rows[-5:]])
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    root = Path(a[a.index("--root") + 1]) if "--root" in a else HERE
    sys.exit(run(a[0] if a and not a[0].startswith("--") else "site", root=root, force="--force" in a))
