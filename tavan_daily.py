"""Günlük tavan adayları (kapanıştan sonra, günde bir kez; saniyeler): tavan_model.json'daki (haftalık eğitilen, ileri doğrulamalı, kalibre) modelle
"bir sonraki seansta tavan kapatır mı?" olasılığı üretir -> tavan_today.json. Aynı gün tahminleri tavan_live.json'a kaydedilir, ertesi gün gerçekle skorlanır (canlı karne).
Durum: tavan_state.json = son 60 işlem gününün tavan kapatan hisseleri (seri ve son 20/60 gün sayısı buradan). Tohum: mtf_log.json kapanışlarından (getiri >= %9,5).
Yalnız kapanış sonrası veriyle çalışır: data.json kapanışları history.json'ın son kapanışıyla uyuşmuyorsa (seans içi) hiçbir şey yapmaz.
Kullanım: python tavan_daily.py [site_dir]   Eğitim amaçlıdır; tavanda alınamaz, bkz. tavan_model.json bantları."""
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
KEEP = 60
TOP_LIVE = 60
LIMIT = 9.5


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def is_tavan(s):
    c, hi, ch = s.get("close"), s.get("hi"), s.get("change")
    return bool(c and c > 0 and hi and ch is not None and ch >= LIMIT and c >= hi * 0.999)


def seed_state(mtf):
    """mtf_log.json (gün gün tüm skorlu hisselerin kapanışı) -> son 60 günün tavan listesi (getiri >= %9,5)."""
    days, prev, out = (mtf or {}).get("days", []), {}, []
    for d in days:
        cur = {r[0]: r[4] for r in d.get("r", []) if r and len(r) > 4 and r[4]}
        hit = sorted(n for n, c in cur.items() if n in prev and prev[n] > 0 and (c / prev[n] - 1) * 100 >= LIMIT)
        if prev:
            out.append({"d": d["d"], "t": hit})
        prev = cur
    return {"asof": out[-1]["d"] if out else None, "days": out[-KEEP:], "seed": "mtf_log"}


def streak_cnt(days, name):
    """days: [{'d','t':[...]}] artan sıralı (son gün dahil). Dönüş: (seri, son20, son60)."""
    flags = [name in set(x["t"]) for x in days]
    st = 0
    for f in reversed(flags):
        if not f:
            break
        st += 1
    return min(st, 6), sum(flags[-20:]), sum(flags[-60:])


def features(s, days, now_ts):
    c, hi, lo, vol, av30, h52, atr = (s.get(k) for k in ("close", "hi", "lo", "volume", "av30", "h52", "atr"))
    if not (c and c > 0 and hi and lo and vol is not None and av30 and av30 > 0 and h52 and h52 > 0 and atr and atr > 0 and s.get("change") is not None):
        return None
    st, c20, c60 = streak_cnt(days, s["name"])
    fbt = s.get("fbt")
    pw = s.get("pw")
    return {"streak": st, "ret1": max(-11.0, min(11.0, s["change"])), "rvol": math.log1p(max(0.0, min(30.0, vol / av30))), "pos": 0.5 if hi <= lo else max(0.0, min(1.0, (c - lo) / (hi - lo))),
            "dist52": max(-0.9, min(0.0, c / h52 - 1)) * 100, "lprice": -math.log(max(c, 0.5)), "ltl": -math.log(max(c * av30, 1e4)), "cnt20": c20, "cnt60": c60,
            "ret5": max(-50.0, min(80.0, pw if pw is not None else 0.0)), "atrp": math.log(max(atr / c * 100, 0.05)),
            "ipo": 1.0 if fbt and 0 <= (now_ts - fbt) / 86400 <= 85 else 0.0}


def interp(pts, x):
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        if x0 <= x <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def score(stocks, days, model, now_ts):
    M = model["model"]; F, mu, sd, b, iso = M["feats"], M["mu"], M["sd"], M["b"], M["iso"]
    rows = []
    for s in stocks:
        f = features(s, days, now_ts)
        if not f:
            continue
        z = [(f[k] - mu[i]) / (sd[i] or 1) for i, k in enumerate(F)]
        lin = b[0] + sum(bi * zi for bi, zi in zip(b[1:], z))
        praw = 1 / (1 + math.exp(-max(-30, min(30, lin))))
        contrib = sorted(((bi * zi, k) for bi, zi, k in zip(b[1:], z, F)), reverse=True)
        rows.append({"n": s["name"], "d": s.get("description") or "", "px": s["close"], "chg": round(s["change"], 2), "p": round(interp(iso, praw), 4), "praw": round(praw, 4), "streak": f["streak"],
                     "rvol": round(s["volume"] / s["av30"], 2), "tl": round(s["av30"] * s["close"] / 1e6, 1), "ipo": bool(f["ipo"]), "tavan": is_tavan(s),
                     "why": [k for c, k in contrib[:3] if c > 0.05]})
    rows.sort(key=lambda r: (-r["p"], -r["praw"]))   # kalibre değer basamaklı olabilir: eşitlikte ham olasılık sıralar
    return rows


def liquid_match(stocks, hist):
    """Kapanış sonrası mı? Likit hisselerin data.json fiyatı history.json'ın son kapanışıyla (%0,3 içinde) uyuşmalı; seans içinde uyuşmaz."""
    hs = (hist or {}).get("stocks", {})
    top = sorted((s for s in stocks if s.get("close") and s.get("av30") and s["name"] in hs and hs[s["name"]].get("closes")), key=lambda s: -s["close"] * s["av30"])[:30]
    if len(top) < 10:
        return False
    ok = sum(1 for s in top if abs(hs[s["name"]]["closes"][-1] / s["close"] - 1) <= 0.003)
    return ok / len(top) >= 0.8


def run(site, root=HERE, now=None, force=False):
    data, hist, model = jload(Path(site) / "data.json"), jload(Path(site) / "history.json"), jload(root / "tavan_model.json")
    if not data or not model or not hist or not hist.get("index"):
        print("tavan_daily: veri/model yok, atlandı"); return 0
    stocks = data.get("stocks", [])
    trade_date = hist["index"].get("last")
    if not force and not liquid_match(stocks, hist):
        print("tavan_daily: seans içi veri (kapanışla uyuşmuyor), atlandı"); return 0
    state = jload(root / "tavan_state.json")
    if not state:
        state = seed_state(jload(root / "mtf_log.json"))
    if state.get("scored") == trade_date:
        print("tavan_daily: bugün zaten işlendi (" + trade_date + ")"); return 0
    hit = sorted(s["name"] for s in stocks if is_tavan(s))
    if state.get("asof") != trade_date:   # tohum (mtf_log) bugünü zaten içerebilir: ikinci kez eklenmez
        state["days"] = (state.get("days", []) + [{"d": trade_date, "t": hit}])[-KEEP:]; state["asof"] = trade_date
    else:
        hit = sorted(set(hit) | set(state["days"][-1]["t"])) if state["days"] and state["days"][-1]["d"] == trade_date else hit
    state["scored"] = trade_date
    now_ts = (now or datetime.now(TR)).timestamp()
    rows = score(stocks, state["days"], model, now_ts)
    # canlı karne: önceki kaydın sonucu = bugün tavan kapattı mı?
    live = jload(root / "tavan_live.json") or {"days": []}
    hitset, present = set(hit), {s["name"] for s in stocks}
    for e in live["days"]:
        if "res" not in e and e["d"] < trade_date:
            e["res"] = [[n, p, 1 if n in hitset else 0] for n, p in e["p"] if n in present]; e["next"] = trade_date
    if not any(e["d"] == trade_date for e in live["days"]):
        live["days"].append({"d": trade_date, "p": [[r["n"], r["p"]] for r in rows[:TOP_LIVE]]})
    live["days"] = live["days"][-120:]
    prev = {n: p for e in live["days"][-2:-1] for n, p in e["p"]}
    out = {"asof": trade_date, "generated": (now or datetime.now(TR)).strftime("%Y-%m-%d %H:%M"), "n": len(rows), "tavanToday": [{"n": n, "pPrev": prev.get(n)} for n in hit],
           "rows": rows[:100], "stateDays": len(state["days"]), "seed": state.get("seed"), "modelDataTo": model.get("dataTo")}
    (root / "tavan_today.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "tavan_state.json").write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "tavan_live.json").write_text(json.dumps(live, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sd = Path(site)
    if sd.resolve() != root.resolve():
        for f in ("tavan_today.json", "tavan_live.json", "tavan_model.json"):
            if (root / f).exists():
                (sd / f).write_text((root / f).read_text(encoding="utf-8"), encoding="utf-8")
    print("tavan_daily:", trade_date, "| bugün tavan", len(hit), "| aday", len(rows), "| ilk 5:", [(r["n"], r["p"]) for r in rows[:5]])
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    # deneme kipi: --force --root KLASOR (kapanış kontrolü atlanır, çıktılar KLASÖRE yazılır; depo dosyaları değişmez; model ve mtf_log KLASÖRDE olmalıdır)
    root = Path(a[a.index("--root") + 1]) if "--root" in a else HERE
    sys.exit(run(a[0] if a and not a[0].startswith("--") else "site", root=root, force="--force" in a))
