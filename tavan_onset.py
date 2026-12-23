"""Tavan ÖNCESİ model (günlük eğitim: research.yml her koşuda yeniden eğitir): "son 5 günde tavan kapatmamış hisse, önümüzdeki 3 işlem günü içinde tavan kapatır mı?"
Soru "tavan serisi henüz başlamadı, başlayabilir mi" sorusudur (tavan_model.py ise "tavan olan yarın da olur mu" der). Çıktı: tavan_onset.json (başarım,
kalibrasyon, risk/senaryo bantları, katsayılar, model). Günlük puanlama ve canlı karne: tavan_daily.py (aynı özellik tanımları, features_live).
Özellikler canlıda data.json + history.json + tavan_state.json'dan hesaplanabilenlerle sınırlıdır (aynı tanım iki yerde).
Eğitim amaçlıdır; getiri vaadi değildir: ileri doğrulamada 'ertesi açılıştan al, 3. gün kapanışta sat' ortalaması ≈ 0 çıktı (bkz. tavan_onset.json 'trade')."""
import json
import math
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import tavan_model as T

HERE = T.HERE
OUT = HERE / "tavan_onset.json"
TR = timezone(timedelta(hours=3))
H = 3                       # ufuk (işlem günü)
QUIET = 5                   # "başlamamış": son 5 günde tavan yok
CLIP_Q = 0.005              # özellikler eğitim dağılımının %0,5-%99,5 aralığına kırpılır (canlı puanlama da aynı sınırlarla): doğrusal model aşırı değerlerde olasılığı şişirmesin
MIN_TL = 5e6                # eğitim evreni (geniş önbellek) günlük ort. ≥ 5 mn TL; canlı puanlama da aynı evrenle sınırlı
FEATS = ["atrp", "cnt20", "cnt60", "since", "big10", "ret1", "ret5", "ret20", "dist52", "dist20", "sma20", "sma50", "lprice", "ltl", "rv1", "mkt_tav_l", "mkt_ret"]
LABEL = {"atrp": "oynaklık (ATR%)", "cnt20": "son 20g tavan sayısı", "cnt60": "son 60g tavan sayısı", "since": "son tavandan beri geçen süre", "big10": "son 10g'de %5+ yükseliş günü",
         "ret1": "bugünkü getiri", "ret5": "5g getiri", "ret20": "1 ay getiri", "dist52": "52h zirveye uzaklık", "dist20": "1 ay zirvesine uzaklık", "sma20": "SMA20'ye uzaklık",
         "sma50": "SMA50'ye uzaklık", "lprice": "düşük fiyat", "ltl": "düşük işlem hacmi (TL)", "rv1": "göreli hacim", "mkt_tav_l": "piyasada bugün tavan sayısı", "mkt_ret": "piyasa medyan getirisi"}
BANDS = [(0, 0.03), (0.03, 0.06), (0.06, 0.10), (0.10, 0.15), (0.15, 0.22), (0.22, 0.32), (0.32, 1.01)]
SINCE_CAP = 60


def stock_frame(name, df):
    c, o, h, l, v = (df[x].astype(float) for x in ("close", "open", "high", "low", "volume"))
    ret = c / c.shift() - 1
    tav = ((ret >= 0.095) & (c >= h * 0.999)).astype(int)
    f = pd.DataFrame(index=df.index)
    f["rv1"] = np.log1p((v / v.rolling(30).mean()).clip(0, 30))
    pc = c.shift()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    f["atrp"] = np.log((tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / c * 100).clip(lower=0.05))   # Wilder (RMA): canlıda kullanılan TradingView ATR(14) ile aynı tanım
    f["ret1"] = ret.clip(-0.11, 0.11) * 100
    f["ret5"] = (c / c.shift(5) - 1).clip(-0.5, 0.8) * 100
    f["ret20"] = (c / c.shift(20) - 1).clip(-0.7, 1.5) * 100
    f["dist52"] = (c / h.rolling(250, min_periods=60).max() - 1).clip(-0.9, 0) * 100
    f["dist20"] = (c / h.rolling(20).max() - 1).clip(-0.5, 0) * 100
    f["sma20"] = (c / c.rolling(20).mean() - 1).clip(-0.4, 0.6) * 100
    f["sma50"] = (c / c.rolling(50).mean() - 1).clip(-0.5, 1) * 100
    f["lprice"] = -np.log(c.clip(lower=0.5))
    f["ltl"] = -np.log((c * v.rolling(30).mean()).clip(lower=1e4))
    f["cnt20"] = tav.rolling(20).sum(); f["cnt60"] = tav.rolling(60).sum()
    idx = np.arange(len(df)); last = pd.Series(np.where(tav.to_numpy() == 1, idx, np.nan), index=df.index).ffill()
    f["since"] = np.log1p(np.minimum((pd.Series(idx, index=df.index) - last).fillna(SINCE_CAP), SINCE_CAP))
    f["big10"] = (ret >= 0.05).rolling(10).sum()
    f["quiet"] = (tav.rolling(QUIET).sum() == 0)
    f["tav"] = tav
    ys = pd.concat([tav.shift(-k) for k in range(1, H + 1)], axis=1)
    f["y"] = ys.max(axis=1).where(ys.notna().all(axis=1))
    f["y1"] = tav.shift(-1)
    f["firstday"] = np.where(ys.max(axis=1) > 0, ys.to_numpy().argmax(axis=1) + 1, 0)
    g1 = o.shift(-1) / c - 1
    f["gap1"] = g1
    f["lock1"] = ((g1 >= 0.095) & (o.shift(-1) >= h.shift(-1) * 0.999)).astype(float)
    f["tr3"] = c.shift(-H) / o.shift(-1) - 1              # ertesi açılıştan 3. gün kapanışına
    f["name"] = name; f["ok"] = idx >= 250
    return f


def build(data):
    A = pd.concat([stock_frame(n, d) for n, d in data.items() if len(d) > 300]); A["date"] = A.index
    g = A.groupby("date")
    A["mkt_tav_l"] = np.log1p(g.tav.transform("sum")); A["mkt_ret"] = g.ret1.transform("median")
    return A


def walk_forward(L, feats, block=40, min_train=250, l2=5.0):
    dates = np.array(sorted(L.date.unique())); out = []
    for i in range(min_train, len(dates), block):
        tr = L[L.date < dates[i] - pd.Timedelta(days=6)]        # etiket (3 gün ileri) sızıntısına karşı boşluk
        te = L[(L.date >= dates[i]) & (L.date < (dates[i + block] if i + block < len(dates) else pd.Timestamp("2100-01-01")))]
        if len(tr) < 5000 or tr.y.sum() < 50 or te.empty:
            continue
        lo, hi = tr[feats].quantile(CLIP_Q).to_numpy(), tr[feats].quantile(1 - CLIP_Q).to_numpy()
        Xtr, Xte = np.clip(tr[feats].to_numpy(), lo, hi), np.clip(te[feats].to_numpy(), lo, hi)
        mu, sd = Xtr.mean(axis=0), np.where(Xtr.std(axis=0) == 0, 1, Xtr.std(axis=0))
        b = T.fit_logit((Xtr - mu) / sd, tr.y.to_numpy(), l2=l2)
        te = te.copy(); te["raw"] = T.predict(b, (Xte - mu) / sd); te["blk"] = i; out.append(te)
    return pd.concat(out) if out else None


def nested_calibration(O, min_n=5000, min_pos=50):
    """DÜRÜST ÖLÇÜM (tavan_model.py ile aynı yaklaşım): kalibre olasılık, izotonik düzeltmeyi YALNIZ önceki bloklardan öğrenir (blk sütunu); böylece bantlar kendi üzerinde
    ayarlanıp 'mükemmel' görünmez. Etiket 3 gün ileriye baktığı için önceki blokların son günleri (mevcut bloktan <6 takvim günü önce) düzeltmeye alınmaz.
    Dönüş: (O iç içe tahminli 'p' sütunuyla; ilk bloklar önceki veri yetersizse düşer, False ise O değişmeden ve 'p' YOK)."""
    nest = []
    for blk in sorted(O.blk.unique()):
        cur = O[O.blk == blk].copy()
        prev = O[(O.blk < blk) & (O.date < cur.date.min() - pd.Timedelta(days=6))]
        if len(prev) < min_n or prev.y.sum() < min_pos:
            continue
        cur["p"] = T.apply_iso(T.pav_calibration(prev.raw.to_numpy(), prev.y.to_numpy()), cur.raw.to_numpy()); nest.append(cur)
    if not nest:
        return O, False
    return pd.concat(nest), True


def r2(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 4)


def main(argv=None):
    data, src = T.load()
    if not data:
        print("cache yok: tavan öncesi modeli atlandı (mevcut model korunur)"); return 0
    A = build(data)
    L = A[A.ok & A.quiet & A.y.notna() & A[FEATS].notna().all(axis=1)].copy()
    O = walk_forward(L, FEATS)
    if O is None or len(O) < 5000:
        print("yetersiz veri"); return 0
    base = float(O.y.mean())
    iso = T.pav_calibration(O.raw.to_numpy(), O.y.to_numpy())      # yayındaki model: tüm örneklem dışı tahminlerden öğrenilir
    m = {"n": int(len(O)), "base": round(base, 4), "auc": r2(T.auc(O.y, O.raw))}
    # Brier alanları tavan_model.py ile AYNI ayrım: brier/brierSkill = HAM olasılık (tüm örneklem dışı örnek); brierCal/brierSkillCal = iç içe kalibre olasılık (kullanıcıya gösterilen); brierRawNested = ham, iç içe örnekte.
    m["brier"] = round(float(np.mean((O.raw - O.y) ** 2)), 5); m["brierBase"] = round(float(np.mean((base - O.y) ** 2)), 5)
    m["brierSkill"] = round(1 - m["brier"] / m["brierBase"], 4)
    O, nested = nested_calibration(O)
    if nested:
        m.update({"calNested": True, "nNested": int(len(O)), "aucRawNested": r2(T.auc(O.y, O.raw)), "brierRawNested": round(float(np.mean((O.raw - O.y) ** 2)), 5)})
    else:
        O["p"] = T.apply_iso(iso, O.raw.to_numpy()); m["calNested"] = False
    base = float(O.y.mean())           # taban oranı iç içe değerlendirilen örnek üzerinden (Brier tabanı aynı örnekte)
    m["base"] = round(base, 4)
    m["brierBase"] = round(float(np.mean((base - O.y) ** 2)), 5)
    m["brierCal"] = round(float(np.mean((O.p - O.y) ** 2)), 5)
    m["brierSkillCal"] = round(1 - m["brierCal"] / m["brierBase"], 4)
    bands = []
    for lo, hi in BANDS:
        s = O[(O.p >= lo) & (O.p < hi)]
        if len(s) < 30:
            continue
        k = int(s.y.sum()); hit = s[s.y == 1]; miss = s[s.y == 0]; ok = s[s.lock1 == 0]
        fd = [int((hit.firstday == d).sum()) for d in (1, 2, 3)]
        bands.append({"lo": lo, "hi": min(hi, 1.0), "n": int(len(s)), "pred": r2(s.p.mean()), "real": r2(k / len(s)), "ci": T.wilson(k, len(s)),
                      "d1": r2(fd[0] / max(k, 1)), "d2": r2(fd[1] / max(k, 1)), "d3": r2(fd[2] / max(k, 1)),       # tavan gelirse hangi gün (pay)
                      "lock": r2(s.lock1.mean()), "gap": r2(s.gap1.mean() * 100),
                      "tr": r2(ok.tr3.mean() * 100), "trMed": r2(ok.tr3.median() * 100), "win": r2((ok.tr3 > 0).mean()),
                      "trHit": r2(ok[ok.y == 1].tr3.mean() * 100) if (ok.y == 1).any() else None, "trMiss": r2(ok[ok.y == 0].tr3.mean() * 100) if (ok.y == 0).any() else None,
                      "p10": r2(ok.tr3.quantile(0.10) * 100)})
    top = O.nlargest(max(50, len(O) // 100), "p")
    d5 = O.sort_values("p", ascending=False).groupby("date").head(5); d5k = d5[d5.lock1 == 0]
    trade = {"all": r2(O[O.lock1 == 0].tr3.mean() * 100), "top1pct": r2(top[top.lock1 == 0].tr3.mean() * 100), "daily5": r2(d5k.tr3.mean() * 100), "daily5win": r2((d5k.tr3 > 0).mean()),
             "daily5hit": r2(d5.y.mean()), "n5": int(len(d5))}
    O["yr"] = O.date.astype(str).str[:4]
    byyr = {y: r2(T.auc(g.y, g.raw)) for y, g in O.groupby("yr") if g.y.sum() >= 30}
    clo, chi = L[FEATS].quantile(CLIP_Q).to_numpy(), L[FEATS].quantile(1 - CLIP_Q).to_numpy()
    XL = np.clip(L[FEATS].to_numpy(), clo, chi)
    mu, sd = XL.mean(axis=0), np.where(XL.std(axis=0) == 0, 1, XL.std(axis=0))
    b = T.fit_logit((XL - mu) / sd, L.y.to_numpy(), l2=5.0)
    coef = sorted([{"f": f, "label": LABEL[f], "beta": round(float(b[i + 1]), 3)} for i, f in enumerate(FEATS)], key=lambda x: -abs(x["beta"]))
    rep = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "dataTo": str(A.date.max())[:10], "source": src, "stocks": int(A.name.nunique()), "days": int(A.date.nunique()),
           "horizon": H, "quiet": QUIET, "universe": int(len(L)), "events": int(L.y.sum()), "baseRate": round(float(L.y.mean()), 4), "wf": m,
           "top1pct": {"n": int(len(top)), "hit": r2(top.y.mean()), "lift": r2(top.y.mean() / base)}, "trade": trade, "bands": bands, "coef": coef, "labels": LABEL, "aucByYear": byyr,
           "model": {"feats": FEATS, "mu": [round(float(x), 6) for x in mu], "sd": [round(float(x), 6) for x in sd], "b": [round(float(x), 6) for x in b], "iso": iso, "sinceCap": SINCE_CAP, "lo": [round(float(x), 6) for x in clo], "hi": [round(float(x), 6) for x in chi], "minTl": MIN_TL},
           "evren": sorted(L.name.unique().tolist()),     # eğitimde kullanılan hisseler; tavan_daily canlı satırlara dışındakiler için 'dis' bayrağı koyar
           "note": f"Evren: son {QUIET} işlem gününde tavan kapatmamış hisseler. Olasılık = önümüzdeki {H} işlem gününde en az bir tavan (günlük getiri >= %9,5 ve kapanış günün zirvesinde). İleri doğrulamalı lojistik model + izotonik kalibrasyon. 'tr' = ertesi açılıştan {H}. gün kapanışına ortalama getiri (açılışta tavan kilitli olanlar hariç, maliyet hariç). Eğitim amaçlıdır; getiri vaadi değildir."}
    OUT.write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("dataTo", "stocks", "days", "universe", "events", "baseRate", "wf", "top1pct", "trade", "aucByYear")}, ensure_ascii=False))
    for bd in bands:
        print(bd)
    print([(c["label"], c["beta"]) for c in coef])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
