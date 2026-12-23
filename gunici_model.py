"""Gün içi eğilim modeli (haftalık eğitim, research.yml): ERTESİ GÜN AÇILIŞTAN KAPANIŞA yükseliş olasılığı (yazı-tura DEĞİL: uçlarda ayrışır).
Emir açılıştan önce verildiğinden hedef UYGULANABİLİR getiridir: ertesi açılıştan alıp aynı gün kapanışta satmak; tavan/taban AÇILIŞLI günler hariç (emir dolmaz).
Neden bu model: feature_screen.py'de gece/gün içi getiri ayrışması, kapanışın aralıktaki konumu (CLV) ve son ayın en uç günleri 1 günlük ufukta hem eğitimde hem hiç görülmemiş
sınamada tutarlı çıktı (t 4-8, mevcut özelliklerden bağımsız). Güç UÇLARDA: en düşük puanlı günlük 5 hissede yükseliş ~%35, temel %43; toplam AUC ~0,53.
Bu bir al-sat stratejisi DEĞİL (maliyet %0,5 ham kazancı aşar); kullanım: GİRİŞ ZAMANLAMASI (alt dilimde açılışta alma) ve kaçınma uyarısı. Eğitim amaçlıdır.
Özellikler yalnızca 4 fiyat serisinden (açılış/yüksek/düşük/kapanış) + hacim ortalaması: canlıda candles.json (130 gün) ve data.json ile AYNI fonksiyonla hesaplanır (price_features)."""
import json
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import tavan_model as T
import yon_model as Y

HERE = T.HERE
OUT = HERE / "gunici_model.json"
TR = timezone(timedelta(hours=3))
MIN_TL = 2e7
MIN_BARS = 70
CLIP_Q = 0.005
VOL = ["upvol21", "vtrend", "amihud"]            # hacim gerektirir (candles.json "v")
PRICE = ["on5", "on21", "id5", "id21", "max5", "max21", "min21", "clv5", "clv21", "gaps21", "squeeze", "ret5", "ret21", "ret63", "atr"]
EXTRA = ["rv", "ltl"]
RAW = PRICE + VOL + EXTRA
FEATS = ["g_" + k for k in RAW] + ["mkt5", "mkt21"]
LABEL = {"on5": "5g gece (açılış boşluğu) toplamı", "on21": "21g gece toplamı", "id5": "5g gün içi toplamı", "id21": "21g gün içi toplamı", "max5": "5g en iyi gün", "max21": "21g en iyi gün (piyango)",
         "min21": "21g en kötü gün", "clv5": "kapanışın aralıktaki konumu (5g)", "clv21": "kapanışın aralıktaki konumu (21g)", "gaps21": "21g'de %2+ boşluk sayısı", "squeeze": "oynaklık sıkışması",
         "upvol21": "yükseliş günlerinin hacim payı (21g)", "vtrend": "hacim eğilimi (5g/63g)", "amihud": "likidite dışı (Amihud)", "ret5": "5g getiri", "ret21": "21g getiri", "ret63": "63g getiri", "atr": "oynaklık (ATR%)", "rv": "göreli hacim", "ltl": "likidite", "mkt5": "piyasa 5g", "mkt21": "piyasa 21g"}


def price_features(df):
    """df: open/high/low/close sütunlu (tarih sıralı). Hepsi t günü ve öncesiyle hesaplanır (ileriye bakma yok). Döner: PRICE sütunlu DataFrame (df ile aynı indeks)."""
    o, h, l, c = (df[x].astype(float) for x in ("open", "high", "low", "close"))
    pc = c.shift(); ret = c / pc - 1
    f = pd.DataFrame(index=df.index)
    on = np.log(o / pc); idr = np.log(c / o)
    f["on5"] = on.rolling(5).sum(); f["on21"] = on.rolling(21).sum()
    f["id5"] = idr.rolling(5).sum(); f["id21"] = idr.rolling(21).sum()
    f["max5"] = ret.rolling(5).max(); f["max21"] = ret.rolling(21).max(); f["min21"] = ret.rolling(21).min()
    clv = (2 * c - h - l) / (h - l).replace(0, np.nan)
    f["clv5"] = clv.rolling(5).mean(); f["clv21"] = clv.rolling(21).mean()
    f["gaps21"] = ((o / pc - 1).abs() > 0.02).astype(float).rolling(21).sum()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    f["squeeze"] = tr.rolling(5).mean() / tr.rolling(21).mean()
    for k, n in (("ret5", 5), ("ret21", 21), ("ret63", 63)):
        f[k] = (c / c.shift(n) - 1) * 100
    f["atr"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / c * 100
    return f


def vol_features(df):
    """df: open/high/low/close/volume. Hacim tabanlı özellikler (t günü ve öncesi). Eğitim ve canlı AYNI fonksiyonu kullanır."""
    c, v = df.close.astype(float), df.volume.astype(float)
    pc = c.shift(); ret = c / pc - 1
    f = pd.DataFrame(index=df.index)
    f["upvol21"] = (v * (c > pc).astype(float)).rolling(21).sum() / v.rolling(21).sum()
    f["vtrend"] = v.rolling(5).mean() / v.rolling(63).mean()
    f["amihud"] = np.log((ret.abs() / (c * v).replace(0, np.nan)).rolling(21).mean().clip(lower=1e-14))
    return f


def frame(name, df):
    c, o, v = df.close.astype(float), df.open.astype(float), df.volume.astype(float)
    f = pd.concat([price_features(df), vol_features(df)], axis=1)
    f["rv"] = v / v.rolling(30).mean()
    f["ltl"] = np.log((c * v.rolling(30).mean()).clip(lower=1e4))
    nxt = o.shift(-1) / c - 1
    f["f1"] = ((c.shift(-1) / o.shift(-1) - 1) * 100).where(nxt.abs() < 0.09)      # ertesi açılıştan kapanışa; tavan/taban açılışı hariç
    f["tl"] = np.exp(f.ltl); f["ok"] = np.arange(len(df)) >= MIN_BARS; f["name"] = name
    return f


def build(data):
    A = pd.concat([frame(n, d) for n, d in data.items() if len(d) > 320]); A["date"] = A.index
    A = A[A.ok & (A.tl >= MIN_TL)].copy()
    g = A.groupby("date")
    for k in RAW:
        A["g_" + k] = g[k].rank(pct=True)
    A["mkt5"] = g.ret5.transform("mean"); A["mkt21"] = g.ret21.transform("mean")
    A["yU"] = (A.f1 > 0).astype(float)
    return A


def r4(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 4)


def main(argv=None):
    data, src = T.load()
    if not data:
        print("cache yok: gün içi modeli atlandı (mevcut model korunur)"); return 0
    A = build(data)
    L = A[A[FEATS + ["f1"]].notna().all(axis=1)].copy()
    if len(L) < 40000:
        print("yetersiz veri"); return 0
    W = Y.walk_forward(L, "yU", FEATS)
    if W is None or len(W) < 20000:
        print("yetersiz walk-forward"); return 0
    iso = T.pav_calibration(W.raw.to_numpy(), W.yU.to_numpy())      # yayındaki model: tüm örneklem dışı tahminlerden öğrenilir
    base_all = float(W.yU.mean()); brier_raw = float(np.mean((W.raw - W.yU) ** 2)); brier_base_all = float(np.mean((base_all - W.yU) ** 2)); auc_raw = r4(T.auc(W.yU, W.raw))
    # DÜRÜST ÖLÇÜM: iç içe kalibrasyon (izotonik düzeltme yalnız önceki bloklardan öğrenilir); bantlar/Brier bu tahminlerle raporlanır.
    N, nested = T.nested_cal(W, "yU", gap_days=3)
    if nested:
        W = N
    else:
        W["p"] = T.apply_iso(iso, W.raw.to_numpy())
    base = float(W.yU.mean())
    X = L[FEATS]; lo = X.quantile(CLIP_Q).to_numpy(); hi = X.quantile(1 - CLIP_Q).to_numpy()
    Xc = X.clip(lo, hi, axis=1); mu, sd = Xc.mean().to_numpy(), Xc.std().replace(0, 1).to_numpy()
    b = T.fit_logit((Xc.to_numpy() - mu) / sd, L.yU.to_numpy(), l2=50.0)
    W["q"] = pd.qcut(W.p.rank(method="first"), 10, labels=False)
    deciles = [{"q": int(q), "n": int(len(g)), "up": r4(g.yU.mean()), "avg": r4(g.f1.mean())} for q, g in W.groupby("q")]
    med = W.date.median()
    halves = {nm: [{"q": int(q), "up": r4(g.yU.mean())} for q, g in B.groupby("q")] for nm, B in (("first", W[W.date <= med]), ("second", W[W.date > med]))}
    bot = W.sort_values("p").groupby("date").head(5); top = W.sort_values("p", ascending=False).groupby("date").head(5)
    st = lambda d: {"n": int(len(d)), "up": r4(d.yU.mean()), "avg": r4(d.f1.mean()), "ci": T.cluster_ci(d.date, d.yU), "ciWilson": T.wilson(int(d.yU.sum()), len(d))}
    claims = []
    for side, thr in (("low", 0.36), ("low", 0.40), ("high", 0.52), ("high", 0.55)):
        s = W[W.p <= thr] if side == "low" else W[W.p >= thr]
        if len(s) >= 100:
            claims.append({"side": side, "thr": thr, "n": int(len(s)), "days": int(s.date.nunique()), "pred": r4(s.p.mean()), **{k: v for k, v in st(s).items() if k != "n"}})
    b_cal = float(np.mean((W.p - W.yU) ** 2)); b_base = float(np.mean((base - W.yU) ** 2))
    rep = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "dataTo": str(A.date.max())[:10], "source": src, "stocks": int(A.name.nunique()), "days": int(A.date.nunique()), "rows": int(len(L)),
           "minTl": MIN_TL, "minBars": MIN_BARS, "feats": FEATS, "raw": RAW, "price": PRICE, "labels": LABEL, "mu": [round(float(x), 6) for x in mu], "sd": [round(float(x), 6) for x in sd],
           "b": [round(float(x), 6) for x in b], "iso": iso, "lo": [round(float(x), 6) for x in lo], "hi": [round(float(x), 6) for x in hi],
           "wf": {"auc": auc_raw, "base": r4(base), "brier": r4(b_cal), "brierBase": r4(b_base), "from": str(W.date.min())[:10], "n": int(len(W)),
                  "brierSkill": r4(1 - brier_raw / brier_base_all), "brierCal": r4(b_cal), "brierSkillCal": r4(1 - b_cal / b_base), "calNested": bool(nested), "nNested": int(len(W)),
                  "brierRawNested": r4(float(np.mean((W.raw - W.yU) ** 2)))},
           "deciles": deciles, "halves": halves, "bottom5": st(bot), "top5": st(top), "claims": claims,
           "note": "Hedef: ertesi AÇILIŞTAN KAPANIŞA yükseliş (tavan/taban açılışı hariç). Temel oran ~%43 (açılış kapanıştan ortalamada pahalı). İleri doğrulamalı lojistik + izotonik kalibrasyon. Güç uçlarda; al-sat stratejisi değil (maliyet %0,5), giriş zamanlaması/kaçınma. Eğitim amaçlı."}
    OUT.write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("dataTo", "stocks", "days", "rows", "wf", "bottom5", "top5", "claims")}, ensure_ascii=False))
    print("deciles", [(d["q"], d["up"]) for d in deciles])
    return 0


if __name__ == "__main__":
    sys.exit(main())
