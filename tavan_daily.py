"""Günlük tavan adayları (kapanıştan sonra, günde bir kez; saniyeler): tavan_model.json'daki (research.yml'de her koşuda/günlük eğitilen, ileri doğrulamalı, kalibre) modelle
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


CAL_MIN_N = 30      # canlıda çözülmüş en az bu kadar tahmin olmadan düzeltme yok
CAL_PRIOR = 8.0     # "beklenen tavan sayısı" cinsinden önsel ağırlık: az veride faktör 1'e yakın kalır
CAL_RANGE = (0.4, 1.2)
CAL_MIN_DAYS = 3    # en az bu kadar BAĞIMSIZ gün (çözülmüş kayıt günü); tek günlük küme piyasa hareketiyle birlikte oynar
CAL_SHRINK_DAYS = 10.0   # faktör 1'e doğru küçültme: w = min(1, gün / 10); 10 günden azsa düzeltme kısmen uygulanır


def res_days(live):
    """Çözülmüş (sonucu gelmiş, boş olmayan) kayıt günü sayısı: etkin bağımsız örnek, kayıt sayısı değil gün sayısıdır."""
    return sum(1 for e in (live or {}).get("days", []) if e.get("res"))


def shrink_w(nd):
    """Gün sayısına göre küçültme ağırlığı: w = min(1, gün / 10). Az gün -> faktör 1'e yakın (düzeltme kısmen uygulanır)."""
    return min(1.0, nd / CAL_SHRINK_DAYS)


def live_factor(live, hit=lambda t: t[2], min_days=CAL_MIN_DAYS):
    """Canlı kalibrasyon düzeltmesi: gerçekleşen tavan / model beklentisi (çözülmüş canlı kayıtlar). Model olasılığı (pm) bu faktörle çarpılır.
    Öğrenme döngüsü: model sürekli iddialıysa (Ders Defteri'nin bulduğu) gösterilen olasılık otomatik küçülür; veri azken 1'e yakın kalır.
    Etkin örnek GÜN sayısıdır: en az CAL_MIN_DAYS (3) bağımsız gün aranır (min_days daha büyükse o), faktör aralığı CAL_RANGE korunur ve
    gün sayısı 10'dan azsa faktör 1'e doğru küçültülür (w = min(1, gün/10)): f' = 1 + w (f - 1)."""
    n = hits = 0; sp = 0.0
    nd = res_days(live)
    for e in (live or {}).get("days", []):
        for t in e.get("res", []):
            n += 1; hits += hit(t); sp += t[1]
    if n < CAL_MIN_N or nd < max(min_days, CAL_MIN_DAYS):     # tek günlük küme piyasa hareketiyle birlikte oynar: bağımsız gün sayısı da aranır
        return 1.0, n
    f = (hits + CAL_PRIOR) / (sp + CAL_PRIOR)
    f = min(max(f, CAL_RANGE[0]), CAL_RANGE[1])
    return round(1.0 + shrink_w(nd) * (f - 1.0), 3), n
CAL_EDGES = [0.0, 0.05, 0.10, 0.20, 0.40, 1.01]   # olasılık dilimleri (model olasılığı pm)
CAL_BIN_MIN = 15      # dilimde en az bu kadar çözülmüş tahmin yoksa o dilim genel faktöre yaslanır
CAL_BIN_PRIOR = 20.0  # dilim düzeltmesinin genel faktöre çekildiği "sanal gözlem" sayısı (az veride genel faktör geçerli)


def live_curve(live, hit=lambda t: t[2], min_days=CAL_MIN_DAYS):
    """Dilime göre canlı kalibrasyon: tek çarpan yerine model olasılığı -> düzeltilmiş olasılık eğrisi.
    Her dilimin gerçek isabet oranı genel faktöre doğru çekilir (az veride genel faktör), sonra eğri tekdüze yapılır (sıralama bozulmaz).
    Dönüş: (eğri [[x, y], ...] ya da None, dilim özeti listesi). Veri yetersizse (None, [])."""
    fg, n_all = live_factor(live, hit, min_days)
    if n_all < CAL_MIN_N:
        return None, []
    if res_days(live) < max(min_days, CAL_MIN_DAYS):
        return None, []
    rows = [(t[1], hit(t)) for e in (live or {}).get("days", []) for t in e.get("res", [])]
    knots, info = [], []
    for lo, hi in zip(CAL_EDGES[:-1], CAL_EDGES[1:]):
        xs = [(p, h) for p, h in rows if lo <= p < hi]
        nb = len(xs)
        x = sum(p for p, _ in xs) / nb if nb else (lo + min(hi, 1.0)) / 2
        hits = sum(h for _, h in xs)
        if nb < CAL_BIN_MIN:
            y = fg * x; w = 1.0
        else:
            y = (hits + CAL_BIN_PRIOR * fg * x) / (nb + CAL_BIN_PRIOR); w = nb + CAL_BIN_PRIOR
            y = min(max(y, CAL_RANGE[0] * x), CAL_RANGE[1] * x)
            y = x * (1.0 + shrink_w(res_days(live)) * (y / x - 1.0)) if x else y     # az günde dilim düzeltmesi de 1'e doğru küçültülür (w = min(1, gün/10))
        knots.append([x, y, w]); info.append([lo, round(min(hi, 1.0), 2), nb, round(x, 4), round(hits / nb, 4) if nb else None, round(y / x, 3) if x else None])
    blocks = []                                  # ağırlıklı tekdüze (azalmayan) eğri: ihlal eden komşu bloklar havuzlanır
    for x, y, w in knots:
        blocks.append([y, w, [x]])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            b2, b1 = blocks[-1], blocks[-2]
            wt = b1[1] + b2[1]; blocks[-2:] = [[(b1[0] * b1[1] + b2[0] * b2[1]) / wt, wt, b1[2] + b2[2]]]
    curve = [[round(x, 5), round(b[0], 5)] for b in blocks for x in b[2]]
    return curve, info


def apply_cal(pm, cal):
    """cal: genel faktör (sayı) ya da live_curve eğrisi. Eğri dışında uçtaki oranla ölçeklenir; sonuç [0, 1]."""
    if not isinstance(cal, list):
        return pm * cal
    if pm <= cal[0][0]:
        return min(1.0, pm * (cal[0][1] / cal[0][0] if cal[0][0] else 1.0))
    if pm >= cal[-1][0]:
        return min(1.0, pm * (cal[-1][1] / cal[-1][0]))
    for (x0, y0), (x1, y1) in zip(cal[:-1], cal[1:]):
        if x0 <= pm <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (pm - x0) / (x1 - x0)
    return pm * cal[-1][1] / cal[-1][0]


def score(stocks, days, model, now_ts, cal=1.0):
    M = model["model"]; F, mu, sd, b, iso = M["feats"], M["mu"], M["sd"], M["b"], M["iso"]
    rows = []
    lo, hi, min_tl = M.get("lo"), M.get("hi"), M.get("minTl", 0)
    for s in stocks:
        if (s.get("close") or 0) * (s.get("av30") or 0) < min_tl:     # eğitim evreninin (≥ 5 mn TL) dışındaki hisselerde model ekstrapolasyon yapardı
            continue
        f = features(s, days, now_ts)
        if not f:
            continue
        if lo and hi:
            f = {**f, **{k: min(max(f[k], lo[i]), hi[i]) for i, k in enumerate(F)}}    # eğitim aralığına kırp (tavan_model.py CLIP_Q)
        z = [(f[k] - mu[i]) / (sd[i] or 1) for i, k in enumerate(F)]
        lin = b[0] + sum(bi * zi for bi, zi in zip(b[1:], z))
        praw = 1 / (1 + math.exp(-max(-30, min(30, lin))))
        contrib = sorted(((bi * zi, k) for bi, zi, k in zip(b[1:], z, F)), reverse=True)
        rows.append({"n": s["name"], "d": s.get("description") or "", "px": s["close"], "chg": round(s["change"], 2), "p": round(apply_cal(interp(iso, praw), cal), 4), "pm": round(interp(iso, praw), 4), "praw": round(praw, 4), "streak": f["streak"],
                     "rvol": round(s["volume"] / s["av30"], 2), "tl": round(s["av30"] * s["close"] / 1e6, 1), "atr": round(s["atr"] / s["close"] * 100, 1), "ipo": bool(f["ipo"]), "tavan": is_tavan(s),
                     "why": [k for c, k in contrib[:3] if c > 0.05]})
    rows.sort(key=lambda r: (-r["p"], -r["praw"]))   # kalibre değer basamaklı olabilir: eşitlikte ham olasılık sıralar
    return rows


ONSET_QUIET = 5
ONSET_H = 3
ONSET_TOP = 100


def onset_features(s, days, hist_stock, mkt_tav, mkt_ret, sc):
    """tavan_onset.py ile AYNI tanımlar (canlıda data.json/history.json/tavan_state.json'dan). None = eksik veri."""
    c, hi, lo, vol, av30, h52, atr = (s.get(k) for k in ("close", "hi", "lo", "volume", "av30", "h52", "atr"))
    h1m, s20, s50 = s.get("h1m"), s.get("sma20"), s.get("sma50")
    if not (c and c > 0 and vol is not None and av30 and av30 > 0 and h52 and h52 > 0 and atr and atr > 0 and s.get("change") is not None and h1m and h1m > 0 and s20 and s20 > 0 and s50 and s50 > 0):
        return None
    flags = [s["name"] in set(x["t"]) for x in days]
    last = next((i for i, f in enumerate(reversed(flags)) if f), None)        # 0 = bugün tavan
    since = min(sc, (last if last is not None else sc))
    cl = (hist_stock or {}).get("closes") or []
    big10 = sum(1 for a, b in zip(cl[-11:-1], cl[-10:]) if a and b / a - 1 >= 0.05) if len(cl) >= 11 else 0
    p1m = s.get("p1m")
    return {"quiet": not any(flags[-ONSET_QUIET:]), "atrp": math.log(max(atr / c * 100, 0.05)), "cnt20": sum(flags[-20:]), "cnt60": sum(flags[-60:]), "since": math.log1p(since), "big10": big10,
            "ret1": max(-11.0, min(11.0, s["change"])), "ret5": max(-50.0, min(80.0, s.get("pw") if s.get("pw") is not None else 0.0)), "ret20": max(-70.0, min(150.0, p1m if p1m is not None else 0.0)),
            "dist52": max(-0.9, min(0.0, c / h52 - 1)) * 100, "dist20": max(-0.5, min(0.0, c / h1m - 1)) * 100, "sma20": max(-0.4, min(0.6, c / s20 - 1)) * 100, "sma50": max(-0.5, min(1.0, c / s50 - 1)) * 100,
            "lprice": -math.log(max(c, 0.5)), "ltl": -math.log(max(c * av30, 1e4)), "rv1": math.log1p(max(0.0, min(30.0, vol / av30))), "mkt_tav_l": math.log1p(mkt_tav), "mkt_ret": mkt_ret}


def onset_score(stocks, days, hist, model, mkt_tav, cal=1.0):
    M = model["model"]; F, mu, sd, b, iso = M["feats"], M["mu"], M["sd"], M["b"], M["iso"]
    chg = sorted(s["change"] for s in stocks if s.get("change") is not None)
    mret = max(-11.0, min(11.0, chg[len(chg) // 2])) if chg else 0.0
    hs = (hist or {}).get("stocks", {})
    rows = []
    lo, hi, min_tl = M.get("lo"), M.get("hi"), M.get("minTl", 0)
    for s in stocks:
        if (s.get("close") or 0) * (s.get("av30") or 0) < min_tl:     # eğitim evreninin (≥ 5 mn TL) dışında model ekstrapolasyon yapardı (canlıda en şişirilmiş olasılıklar buradan geliyordu)
            continue
        f = onset_features(s, days, hs.get(s["name"]), mkt_tav, mret, M.get("sinceCap", 60))
        if not f or not f["quiet"]:
            continue
        if lo and hi:
            f = {**f, **{k: min(max(f[k], lo[i]), hi[i]) for i, k in enumerate(F)}}    # eğitim aralığına kırp (tavan_onset.py CLIP_Q)
        z = [(f[k] - mu[i]) / (sd[i] or 1) for i, k in enumerate(F)]
        lin = b[0] + sum(bi * zi for bi, zi in zip(b[1:], z))
        praw = 1 / (1 + math.exp(-max(-30, min(30, lin))))
        contrib = sorted(((bi * zi, k) for bi, zi, k in zip(b[1:], z, F)), reverse=True)
        rows.append({"n": s["name"], "d": s.get("description") or "", "px": s["close"], "chg": round(s["change"], 2), "p": round(apply_cal(interp(iso, praw), cal), 4), "pm": round(interp(iso, praw), 4), "praw": round(praw, 4),
                     "cnt60": f["cnt60"], "since": int(round(math.expm1(f["since"]))), "rvol": round(s["volume"] / s["av30"], 2), "tl": round(s["av30"] * s["close"] / 1e6, 1),
                     "atr": round(s["atr"] / s["close"] * 100, 1), "d52": round(f["dist52"], 1), "why": [k for c, k in contrib[:3] if c > 0.05]})
    rows.sort(key=lambda r: (-r["p"], -r["praw"]))
    for i, r in enumerate(rows):   # kalibre olasılık üst basamakta düzleşir (aynı %37): sıra, ham olasılıkla ayrım verir
        r["rk"] = i + 1
    return rows


def onset_resolve(live, days, stocks):
    """Kayıtlı bir günün ardından en az 3 işlem günü geçtiyse sonucu yaz: ilk tavan günü (0 = yok) ve 3. gün kapanış getirisi."""
    cur = {s["name"]: s["close"] for s in stocks if s.get("close")}
    for e in live["days"]:
        if "res" in e:
            continue
        after = [x for x in days if x["d"] > e["d"]]
        if len(after) < ONSET_H:
            continue
        w = after[:ONSET_H]
        res = []
        for t in e["p"]:                       # [ad, p, px] (eski) ya da [ad, p, px, atr, tl, cnt60, since] (neden analizi için özellikli)
            n, p, px = t[0], t[1], t[2]
            fd = next((i + 1 for i, x in enumerate(w) if n in set(x["t"])), 0)
            r3 = round((cur[n] / px - 1) * 100, 2) if len(after) == ONSET_H and n in cur and px else None
            res.append([n, p, fd, r3] + list(t[3:]))
        e["res"] = res; e["to"] = w[-1]["d"]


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
    omodel = jload(root / "tavan_onset.json")
    do_onset = bool(omodel and omodel.get("model"))
    main_done = state.get("scored") == trade_date
    if main_done and (not do_onset or state.get("onset") == trade_date):
        print("tavan_daily: bugün zaten işlendi (" + trade_date + ")"); return 0
    hit = sorted(s["name"] for s in stocks if is_tavan(s))
    if state.get("asof") != trade_date:   # tohum (mtf_log) bugünü zaten içerebilir: ikinci kez eklenmez
        state["days"] = (state.get("days", []) + [{"d": trade_date, "t": hit}])[-KEEP:]; state["asof"] = trade_date
    else:
        hit = sorted(set(hit) | set(state["days"][-1]["t"])) if state["days"] and state["days"][-1]["d"] == trade_date else hit
    state["scored"] = trade_date
    if do_onset:
        state["onset"] = trade_date
    now_ts = (now or datetime.now(TR)).timestamp()
    # canlı karne: önceki kaydın sonucu = bugün tavan kapattı mı?
    live = jload(root / "tavan_live.json") or {"days": []}
    hitset, present = set(hit), {s["name"] for s in stocks}
    for e in live["days"]:
        if "res" not in e and e["d"] < trade_date:
            cur_px = {s["name"]: s["close"] for s in stocks if s.get("close")}
            e["res"] = [[t[0], t[1], 1 if t[0] in hitset else 0] + ([round((cur_px[t[0]] / t[5] - 1) * 100, 2) if t[0] in cur_px and t[5] else None] + list(t[2:5]) if len(t) >= 6 else []) for t in e["p"] if t[0] in present]; e["next"] = trade_date; e["ctx2"] = {"mt": len(hitset)}   # [ad, p, tavan, ertesi gün getirisi %, seri, ATR%, işlem mn TL]
    cal, cal_n = live_factor(live)
    curve, cal_bins = live_curve(live)
    rows = score(stocks, state["days"], model, now_ts, curve or cal)
    if not any(e["d"] == trade_date for e in live["days"]):
        live["days"].append({"d": trade_date, "p": [[r["n"], r["pm"], r["streak"], r["atr"], r["tl"], r["px"]] for r in rows[:TOP_LIVE]], "ctx": {"mt": len(hit)}})
    live["days"] = live["days"][-120:]
    prev = {t[0]: t[1] for e in live["days"][-2:-1] for t in e["p"]}
    out = {"asof": trade_date, "generated": (now or datetime.now(TR)).strftime("%Y-%m-%d %H:%M"), "n": len(rows), "tavanToday": [{"n": n, "pPrev": prev.get(n)} for n in hit],
           "rows": rows[:100], "stateDays": len(state["days"]), "seed": state.get("seed"), "modelDataTo": model.get("dataTo"), "cal": cal, "calN": cal_n, "calCurve": curve, "calBins": cal_bins}
    (root / "tavan_today.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "tavan_state.json").write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (root / "tavan_live.json").write_text(json.dumps(live, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # tavan ÖNCESİ (henüz seri başlamamış): puanla, canlı karneyi güncelle
    extra = ["tavan_onset.json"]
    if do_onset:
        olive = jload(root / "tavan_onset_live.json") or {"days": []}
        onset_resolve(olive, state["days"], stocks)
        ocal, ocal_n = live_factor(olive, hit=lambda t: 1 if t[2] > 0 else 0, min_days=CAL_MIN_DAYS)    # res = [ad, p, ilk tavan günü (0=yok), ...]
        ocurve, ocal_bins = live_curve(olive, hit=lambda t: 1 if t[2] > 0 else 0, min_days=3)
        orows = onset_score(stocks, state["days"], hist, omodel, len(hit), ocurve or ocal)
        evt = jload(root / "tavan_olay_today.json") or {}
        evs = evt.get("ev", {}) if evt.get("asof") == trade_date else {}
        for r in orows:
            if r["n"] in evs:
                r["ev"] = sorted({e["id"] for e in evs[r["n"]]})
        if not any(e["d"] == trade_date for e in olive["days"]):
            olive["days"].append({"d": trade_date, "ctx": {"mt": len(hit)}, "p": [[r["n"], r["pm"], r["px"], r["atr"], r["tl"], r["cnt60"], r["since"]] for r in orows[:ONSET_TOP]], "ev": {r["n"]: r["ev"] for r in orows[:ONSET_TOP] if r.get("ev")}, "cov": evt.get("covered", 0) if evs or evt.get("asof") == trade_date else 0})
        olive["days"] = olive["days"][-120:]
        oout = {"asof": trade_date, "generated": (now or datetime.now(TR)).strftime("%Y-%m-%d %H:%M"), "n": len(orows), "rows": orows[:60], "stateDays": len(state["days"]), "modelDataTo": omodel.get("dataTo"), "cal": ocal, "calN": ocal_n, "calCurve": ocurve, "calBins": ocal_bins}
        (root / "tavan_onset_today.json").write_text(json.dumps(oout, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        (root / "tavan_onset_live.json").write_text(json.dumps(olive, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        extra += ["tavan_onset_today.json", "tavan_onset_live.json"]
        print("tavan_onset:", trade_date, "| evren", len(orows), "| ilk 5:", [(r["n"], r["p"]) for r in orows[:5]])
    sd = Path(site)
    if sd.resolve() != root.resolve():
        for f in ["tavan_today.json", "tavan_live.json", "tavan_model.json"] + extra:
            if (root / f).exists():
                (sd / f).write_text((root / f).read_text(encoding="utf-8"), encoding="utf-8")
    print("tavan_daily:", trade_date, "| bugün tavan", len(hit), "| aday", len(rows), "| ilk 5:", [(r["n"], r["p"]) for r in rows[:5]])
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    # deneme kipi: --force --root KLASOR (kapanış kontrolü atlanır, çıktılar KLASÖRE yazılır; depo dosyaları değişmez; model ve mtf_log KLASÖRDE olmalıdır)
    root = Path(a[a.index("--root") + 1]) if "--root" in a else HERE
    sys.exit(run(a[0] if a and not a[0].startswith("--") else "site", root=root, force="--force" in a))
