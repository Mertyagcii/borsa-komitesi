"""Eğitim-canlı özellik denetimi (train/serve skew): canlı puanlamanın kullandığı TradingView alanlarından (data.json) türetilen özellikler,
aynı günün fiyat geçmişinden (cache/ohlcv_wide.pkl) eğitim koduyla (tavan_model.stock_frame / tavan_onset.build) hesaplanan özelliklerle karşılaştırılır.
Fark büyükse canlı olasılıklar eğitimdekinden sistematik farklı çıkar (canlıda aşırı iddia nedenlerinden biri). Ölçü: fark / eğitim standart sapması (birimsiz).
Kapsam:
  * tavan modeli (tavan_model.FEATS): streak/cnt20/cnt60 canlıda tavan_state.json'dan gelir. İki ayrı ölçü:
      - "ozellikler": durum günlükleri tam OHLC'den (tavan_model tanımıyla) yeniden üretilip tavan_daily.features ile puanlanır -> TANIM uyumu (kod farkı);
      - "state": gerçek tavan_state.json ile puanlanır (asof kapanışla aynıysa) -> VERİ uyumu (mtf_log tohumu yalnız kapanışa bakar, yüksek koşulu yok) ve küme kesişimi (kesinlik/duyarlılık).
  * tavan öncesi modeli (tavan_onset.FEATS: ret20, sma20/50, dist20, big10, mkt_* dahil) -> "onset" bloğu.
  * "tanim": ipo (canlıda 85 takvim günü, eğitimde ilk 60 işlem günü) ve ret5 (canlıda TradingView haftalık performans, eğitimde 5 işlem günü) tanım farkı ölçüleri.
    ipo ve ret5 karşılaştırma uyarısından (SKIP) çıkarıldı: bilinen tanım farkıdır, yalnız bu blokta izlenir (tavan ve tavan öncesi karşılaştırmalarında).
Çıktı: ozellik_denetimi.json (veri_polisi.py okur; eski alanlar durum/ayr/ozellikler korunur, yeni alanlar eklidir). Seans içi ya da farklı gün verisinde karşılaştırma yapılmaz
(kapanışla uyuşan hisse < 50 ise 'olculemedi')."""
import json
import math
import pickle
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import tavan_model as T

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
SKIP = {"ipo", "ret5"}                   # karşılaştırma uyarısına GİRMEZ, yalnız "tanim" bloğunda izlenir: ipo (son satırda eğitim ipo'su ≥130 barlı hissede hep 0) ve ret5 (canlı TradingView haftalık performans ≠ eğitimde 5 işlem günü: bilinen tanım farkı, uyarı gürültüsü)
BIAS_TOL, SPREAD_TOL = 0.15, 0.35        # |medyan fark| > 0,15 sd ya da medyan |fark| > 0,35 sd ise uyarı
MIN_ROWS = 50
SPARSE = {"streak", "cnt20", "cnt60"}      # çoğu hissede 0 olan sayımlar: medyan her zaman 0 çıkar, sapmayı göstermez -> farklı çıkan hisse payı da izlenir
SPARSE_TOL = 0.05                          # hisselerin > %5'inde canlı sayım eğitimden farklıysa uyarı


def live_feats(s, days=None, now_ts=None):
    """tavan_daily.features ile AYNI tanım (kopya değil, doğrudan çağrı): tek kaynak."""
    import tavan_daily as D
    return D.features(s, days or [], now_ts if now_ts is not None else time.time())


def recon_days(data, last_date, keep=60):
    """Tam OHLC'den (tavan_model tanımı: getiri >= %9,5 ve kapanış günün zirvesinde) son `keep` işlem gününün tavan listesi; tavan_state.json ile aynı biçim."""
    hit = {}
    for n, df in data.items():
        c, h = df.close.astype(float), df.high.astype(float)
        tav = (c / c.shift() - 1 >= 0.095) & (c >= h * 0.999)
        for d in tav.index[tav.to_numpy()]:
            hit.setdefault(d, []).append(n)
    dates = sorted(d for d in set().union(*[set(df.index) for df in data.values()]) if d <= last_date)[-keep:]
    return [{"d": str(d)[:10], "t": sorted(hit.get(d, []))} for d in dates]


def compare(rows, feats, sd, skip=()):
    """rows: [{özellik: (canlı, eğitim)}]. Dönüş: (madde listesi, uyarı veren özellikler)."""
    items, bad = [], []
    for f in feats:
        if f in skip:
            continue
        d = np.array([(r[f][0] - r[f][1]) / (sd.get(f) or 1) for r in rows if f in r])
        if len(d) < 30:
            continue
        item = {"f": f, "n": int(len(d)), "bias": round(float(np.median(d)), 3), "spread": round(float(np.median(np.abs(d))), 3), "p95": round(float(np.percentile(np.abs(d), 95)), 3)}
        item["farkli"] = round(float(np.mean(np.abs(d) > 1e-9)), 4)      # canlı değeri eğitimden farklı çıkan hisse payı
        item["uyari"] = bool(abs(item["bias"]) > BIAS_TOL or item["spread"] > SPREAD_TOL or (f in SPARSE and item["farkli"] > SPARSE_TOL))
        if item["uyari"]:
            bad.append(f)
        items.append(item)
    return items, bad


def state_overlap(state_days, rec_days, names):
    """tavan_state.json günlükleri ile OHLC'den üretilenin kesişimi (yalnız önbellekteki hisseler, ortak tarihler)."""
    rec = {x["d"]: set(x["t"]) for x in rec_days}
    tp = fp = fn = nd = 0
    for x in state_days or []:
        if x["d"] not in rec:
            continue
        nd += 1
        a, b = set(x["t"]) & names, rec[x["d"]]
        tp += len(a & b); fp += len(a - b); fn += len(b - a)
    return {"gun": nd, "tp": tp, "fp": fp, "fn": fn, "kesinlik": round(tp / (tp + fp), 4) if tp + fp else None, "duyarlilik": round(tp / (tp + fn), 4) if tp + fn else None}


def ipo_tanim(stocks, data, start_cut, last_date, now_ts):
    """ipo tanım farkı: canlı = ilk bar <= 85 takvim günü önce; eğitim = veri başlangıcından sonra listelenen ve ilk 60 işlem günü."""
    both = live_only = train_only = n_live = n_train = n = 0
    for nme, s in stocks.items():
        df = data.get(nme)
        if df is None or len(df) < 2 or not s.get("fbt"):
            continue
        lv = 1.0 if 0 <= (now_ts - s["fbt"]) / 86400 <= 85 else 0.0
        tv = float(T.stock_frame(nme, df, start_cut)["ipo"].iloc[-1])
        n += 1; n_live += int(lv); n_train += int(tv)
        both += int(lv and tv); live_only += int(lv and not tv); train_only += int(tv and not lv)
    alldates = sorted(set().union(*[set(df.index) for df in data.values()]))
    ref = pd.Timestamp(datetime.fromtimestamp(now_ts, TR).date())
    win = [d for d in alldates if ref - pd.Timedelta(days=85) <= d <= last_date]
    return {"n": n, "canli1": n_live, "egitim1": n_train, "ikisi": both, "yalnizCanli": live_only, "yalnizEgitim": train_only,
            "pencere85TakvimGunuIslemGunu": len(win), "egitimPenceresiIslemGunu": 60,
            "not": "canlıda 85 takvim günü, eğitimde 60 işlem günü; işlem günü karşılığı yukarıda (tatiller nedeniyle 60'tan küçük olabilir). yalnızCanli/yalnızEgitim > 0 ise bayrak iki yerde farklı."}


def ret5_tanim(rows):
    v = [r["ret5"] for r in rows if "ret5" in r]
    if len(v) < 30:
        return None
    a = np.array(v, dtype=float)
    d = np.abs(a[:, 0] - a[:, 1])
    cc = float(np.corrcoef(a[:, 0], a[:, 1])[0, 1]) if a[:, 0].std() > 0 and a[:, 1].std() > 0 else None
    return {"n": int(len(a)), "korelasyon": None if cc is None else round(cc, 3), "medFarkPuan": round(float(np.median(d)), 2), "p95FarkPuan": round(float(np.percentile(d, 95)), 2),
            "not": "canlı: TradingView Perf.W (haftalık performans), eğitim: 5 işlem günü getirisi; takvim haftası ile 5 işlem günü farklıdır (hafta içi günlerde aralık değişir)."}


def audit(stocks, data, model, omodel=None, hist=None, state=None, now_ts=None):
    """Saf hesap (dosya okumaz): stocks {ad: data.json kaydı}, data {ad: OHLCV DataFrame}, model tavan_model.json, omodel tavan_onset.json, hist history.json, state tavan_state.json."""
    import tavan_daily as D
    import tavan_onset as O
    now_ts = time.time() if now_ts is None else now_ts
    out = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "durum": "olculemedi", "ayr": "", "ozellikler": []}
    start_cut = min(df.index[0] for df in data.values()) + pd.Timedelta(days=10)
    last_date = max(df.index[-1] for df in data.values())
    sd = dict(zip(model["model"]["feats"], model["model"]["sd"]))
    matched = {}
    for n, df in data.items():
        s = stocks.get(n)
        if s and s.get("close") and len(df) >= 130 and abs(float(df.close.iloc[-1]) / float(s["close"]) - 1) <= 0.01:     # aynı gün değil / seans içi -> dışarıda
            matched[n] = s
    days = recon_days({n: data[n] for n in data}, last_date)
    sdays = (state or {}).get("days") if (state or {}).get("asof") == days[-1]["d"] else None
    mt = sum(1 for s in stocks.values() if D.is_tavan(s))
    chg = sorted(s["change"] for s in stocks.values() if s.get("change") is not None)
    mret = max(-11.0, min(11.0, chg[len(chg) // 2])) if chg else 0.0
    A = O.build({n: df for n, df in data.items()}) if omodel and omodel.get("model") else None
    Alast = A[A.date == last_date].set_index("name") if A is not None else None
    rows, srows, orows = [], [], []
    hs = (hist or {}).get("stocks", {})
    for n, s in matched.items():
        tf = T.stock_frame(n, data[n], start_cut).iloc[-1]
        lf = live_feats(s, days, now_ts)
        if lf:
            rows.append({f: (lf[f], float(tf[f])) for f in T.FEATS if f in lf and not (isinstance(tf[f], float) and math.isnan(tf[f]))})
            if sdays:
                lf2 = live_feats(s, sdays, now_ts)
                if lf2:
                    srows.append({f: (lf2[f], float(tf[f])) for f in ("streak", "cnt20", "cnt60") if not math.isnan(float(tf[f]))})
        if Alast is not None and n in Alast.index and data[n].index[-1] == last_date and n in hs:
            of = D.onset_features(s, days, hs.get(n), mt, mret, omodel["model"].get("sinceCap", 60))
            if of:
                orow = Alast.loc[n]
                orows.append({f: (of[f], float(orow[f])) for f in O.FEATS if f in of and not math.isnan(float(orow[f]))})
    if len(rows) < MIN_ROWS:
        out["ayr"] = f"yalnız {len(rows)} hisse kapanışla uyuştu (en az {MIN_ROWS}): seans içi ya da farklı gün"
        return out
    items, bad = compare(rows, T.FEATS, sd, SKIP)
    out["ozellikler"] = items
    out["tanim"] = {"ipo": ipo_tanim(stocks, data, start_cut, last_date, now_ts), "ret5": ret5_tanim(rows)}
    msgs = [f"{len(rows)} hissede canlı ve eğitim özellikleri karşılaştırıldı; " + ("FARKLI: " + ", ".join(bad) if bad else "tüm özellikler uyumlu (|medyan fark| ≤ 0,15 sd)")]
    allbad = list(bad)
    if len(srows) >= MIN_ROWS:
        sitems, sbad = compare(srows, ("streak", "cnt20", "cnt60"), sd)
        out["state"] = {"asof": state.get("asof"), "n": len(srows), "ozellikler": sitems, "kume": state_overlap(sdays, days, set(data)), "uyari": sbad}
        if sbad:
            allbad += ["state:" + f for f in sbad]; msgs.append("tavan_state canlı değerleri FARKLI: " + ", ".join(sbad))
    else:
        out["state"] = {"asof": (state or {}).get("asof"), "n": len(srows), "ozellikler": [], "ayr": "tavan_state.json bugünün kapanışına ait değil ya da hisse yetersiz: ölçülmedi"}
    if len(orows) >= 30:       # history.json yalnız bir hisse alt kümesini kapsar (big10 için); compare() de en az 30 ister
        oitems, obad = compare(orows, O.FEATS, dict(zip(omodel["model"]["feats"], omodel["model"]["sd"])), SKIP)
        out["onset"] = {"n": len(orows), "ozellikler": oitems, "uyari": obad}
        if obad:
            allbad += ["onset:" + f for f in obad]; msgs.append("tavan öncesi modelde FARKLI: " + ", ".join(obad))
    else:
        out["onset"] = {"n": len(orows), "ozellikler": [], "ayr": "tavan öncesi modeli ya da history.json yok / hisse yetersiz: ölçülmedi"}
    out["durum"] = "uyari" if allbad else "tamam"
    out["ayr"] = "; ".join(msgs)
    return out


def main():
    dp = HERE / "data.json" if (HERE / "data.json").exists() else HERE / "site" / "data.json"
    pk = HERE / "cache" / "ohlcv_wide.pkl"
    out = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "durum": "olculemedi", "ayr": "", "ozellikler": []}
    mp = HERE / "tavan_model.json"
    if not (dp.exists() and pk.exists() and mp.exists()):
        out["ayr"] = "veri, önbellek ya da model yok"; return finish(out)

    def jl(p):
        try:
            return json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception:
            return None
    stocks = {s["name"]: s for s in json.loads(dp.read_text(encoding="utf-8")).get("stocks", [])}
    data = {k: v.sort_index() for k, v in pickle.loads(pk.read_bytes()).items() if not k.startswith("XU")}
    hp = HERE / "history.json" if (HERE / "history.json").exists() else HERE / "site" / "history.json"
    out = audit(stocks, data, jl(mp), jl(HERE / "tavan_onset.json"), jl(hp), jl(HERE / "tavan_state.json"))
    return finish(out)


def finish(out):
    (HERE / "ozellik_denetimi.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(out["durum"], out["ayr"])
    for x in out["ozellikler"]:
        print(" ", x)
    for k in ("state", "onset", "tanim"):
        if k in out:
            print(k, json.dumps(out[k], ensure_ascii=False)[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
