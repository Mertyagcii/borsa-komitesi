"""Günlük beklenti/risk puanlaması (kapanıştan sonra, günde bir kez): yon_model.json'daki (haftalık eğitilen, ileri doğrulamalı, kalibre) modelle likit hisseler için 5 işlem günü ufkunda
  pA = piyasayı yenme, pD = %5'ten fazla düşmeme, pF = ±%8 içinde olma  olasılıklarını üretir -> yon_today.json.
Aynı gün tahminleri yon_live.json'a kaydedilir; 5 işlem günü sonra gerçekle skorlanır (canlı karne: yüksek olasılıklı iddialar tuttu mu, piyasayı yenme olasılığı yüksekler gerçekten yendi mi).
Özellik tanımları yon_model.py ile aynıdır. Yalnız kapanış sonrası veriyle çalışır (tavan_daily.liquid_match). Kullanım: python yon_daily.py [site_dir] [--force --root KLASÖR]. Eğitim amaçlıdır."""
import bisect
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import tavan_daily as D

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
H = 5
KEEP = 120
RANKED = ["ret1", "ret5", "ret21", "ret63", "ret126", "atr", "dist52", "dist21", "sma20", "sma50", "sma200", "rsi", "rv", "ltl"]


def raw_features(s):
    c, av30, vol, atr, h52, h1m, s20, s50, s200, rsi = (s.get(k) for k in ("close", "av30", "volume", "atr", "h52", "h1m", "sma20", "sma50", "sma200", "rsi"))
    ch, pw, p1m, p3m, p6m = (s.get(k) for k in ("change", "pw", "p1m", "p3m", "p6m"))
    if None in (c, av30, vol, atr, h52, h1m, s20, s50, s200, rsi, ch, pw, p1m, p3m, p6m) or min(c, av30, atr, h52, h1m, s20, s50, s200) <= 0:
        return None
    return {"ret1": max(-11.0, min(11.0, ch)), "ret5": pw, "ret21": p1m, "ret63": p3m, "ret126": p6m, "atr": atr / c * 100, "dist52": (c / h52 - 1) * 100, "dist21": (c / h1m - 1) * 100,
            "sma20": (c / s20 - 1) * 100, "sma50": (c / s50 - 1) * 100, "sma200": (c / s200 - 1) * 100, "rsi": rsi, "rv": vol / av30, "ltl": math.log(max(c * av30, 1e4))}


def pct_rank(sorted_vals, x):
    n = len(sorted_vals)
    return ((bisect.bisect_left(sorted_vals, x) + 1) + bisect.bisect_right(sorted_vals, x)) / 2 / n     # pandas rank(pct=True, average)


def score(stocks, model):
    min_tl = model.get("minTl", 2e7)
    U = [(s, raw_features(s)) for s in stocks if s.get("close") and s.get("av30") and s["close"] * s["av30"] >= min_tl]
    U = [(s, f) for s, f in U if f]
    if len(U) < 30:
        return []
    cols = {k: sorted(f[k] for _, f in U) for k in RANKED}
    ret1 = sorted(f["ret1"] for _, f in U)
    mkt = {"mkt5": sum(f["ret5"] for _, f in U) / len(U), "mkt21": sum(f["ret21"] for _, f in U) / len(U), "breadth": sum(1 for _, f in U if f["sma50"] > 0) / len(U)}
    m1 = sum(f["ret1"] for _, f in U) / len(U)
    mkt["mvol"] = math.sqrt(sum((f["ret1"] - m1) ** 2 for _, f in U) / (len(U) - 1))            # pandas std (ddof=1)
    rows = []
    for s, f in U:
        x = {("r_" + k): pct_rank(cols[k], f[k]) for k in RANKED}
        x.update(mkt)
        row = {"n": s["name"], "d": s.get("description") or "", "px": s["close"], "chg": round(s["change"], 2), "atr": round(f["atr"], 1), "tl": round(s["av30"] * s["close"] / 1e6, 1)}
        for t in "ADF":
            M = model["models"][t]; F = model["feats"]
            z = sum(b * ((x[k] - mu) / (sd or 1)) for b, k, mu, sd in zip(M["b"][1:], F, M["mu"], M["sd"])) + M["b"][0]
            praw = 1 / (1 + math.exp(-max(-30, min(30, z))))
            row["p" + t] = round(D.interp(M["iso"], praw), 4)
        rows.append(row)
    return rows


def resolve(live, stocks):
    """Kayıttan sonra en az H işlem günü (kayıt günleri) geçtiyse sonucu yaz: [ad, pA, pD, pF, 5g getiri %] ve evren ortalaması."""
    cur = {s["name"]: s["close"] for s in stocks if s.get("close")}
    ds = [e["d"] for e in live["days"]]
    for e in live["days"]:
        if "res" in e:
            continue
        after = sum(1 for d in ds if d > e["d"])
        if after < H:
            continue
        exact = after == H
        res = [[t[0], t[1], t[2], t[3], round((cur[t[0]] / t[4] - 1) * 100, 2) if exact and t[0] in cur and t[4] else None] + list(t[5:]) for t in e["p"]]   # eski: [ad,pA,pD,pF,px]; yeni: + [ATR%, işlem mn TL, sıra pA] (neden analizi için)
        rs = [r[4] for r in res if r[4] is not None]
        e["res"] = res; e["mk"] = round(sum(rs) / len(rs), 3) if rs else None; e["to"] = ds[ds.index(e["d"]) + H]


def run(site, root=HERE, now=None, force=False):
    data, hist, model = D.jload(Path(site) / "data.json"), D.jload(Path(site) / "history.json"), D.jload(root / "yon_model.json")
    if not data or not model or not hist or not hist.get("index") or not model.get("models"):
        print("yon_daily: veri/model yok, atlandı"); return 0
    stocks = data.get("stocks", []); day = hist["index"].get("last")
    if not force and not D.liquid_match(stocks, hist):
        print("yon_daily: seans içi veri (kapanışla uyuşmuyor), atlandı"); return 0
    live = D.jload(root / "yon_live.json") or {"days": []}
    if live["days"] and live["days"][-1]["d"] == day:
        print("yon_daily: bugün zaten işlendi (" + day + ")"); return 0
    rows = score(stocks, model)
    if not rows:
        print("yon_daily: yeterli likit hisse yok, atlandı"); return 0
    resolve(live, stocks)
    rows.sort(key=lambda r: (-r["pA"], -r["pD"], r["n"]))      # kalibre pA basamaklı: eşitlikte pD, sonra ad (deterministik; karne top-5 aynı kuralı kullanır)
    live["days"].append({"d": day, "p": [[r["n"], r["pA"], r["pD"], r["pF"], r["px"], r["atr"], r["tl"]] for r in rows]})
    live["days"] = live["days"][-KEEP:]
    out = {"asof": day, "generated": (now or datetime.now(TR)).strftime("%Y-%m-%d %H:%M"), "n": len(rows), "rows": rows, "modelDataTo": model.get("dataTo")}
    (root / "yon_today.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "yon_live.json").write_text(json.dumps(live, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sd = Path(site)
    if sd.resolve() != root.resolve():
        for f in ("yon_model.json", "yon_today.json", "yon_live.json"):
            if (root / f).exists():
                (sd / f).write_text((root / f).read_text(encoding="utf-8"), encoding="utf-8")
    print("yon_daily:", day, "| evren", len(rows), "| ilk 5 (pA):", [(r["n"], r["pA"]) for r in rows[:5]], "| en güvenli (pD):", [(r["n"], r["pD"]) for r in sorted(rows, key=lambda r: -r["pD"])[:3]])
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    root = Path(a[a.index("--root") + 1]) if "--root" in a else HERE
    sys.exit(run(a[0] if a and not a[0].startswith("--") else "site", root=root, force="--force" in a))
