"""Beklenti ve risk motoru (haftalık eğitim, research.yml): likit hisseler için 5 işlem günü ufkunda ÜÇ olasılık, ileri doğrulamalı ve kalibre:
  A) piyasayı (aynı gün evren ortalamasını) yenme olasılığı      -> göreli beklenti, AUC ≈ 0,55 (yazı-turadan biraz iyi; "yarın yükselir" iddiası DEĞİL)
  D) 5 işlem günü sonunda %5'ten fazla DÜŞMÜŞ OLMAMA olasılığı    -> yüksek olasılıklı risk ifadesi (kanıtlanan en yüksek eşik, şu an p ≥ 0,80, iddialarında ≈ %82 isabet)
  F) 5 işlem günü sonunda ±%8 bandı İÇİNDE olma olasılığı         -> yüksek olasılıklı aralık ifadesi (p ≥ 0,80 iddialarında ≈ %86 isabet)
Neden böyle: tek hissenin yönü (yükselir/düşer) ileri doğrulamada şans düzeyinde (AUC 0,50); "%80 doğru" ancak yönü değil, KAYIP/ARALIK ifadelerini hedeflediğimizde mümkündür.
Özellikler canlıda data.json alanlarından hesaplanabilenlerle sınırlıdır (yon_daily.py aynı tanım; TradingView ATR/RSI = Wilder RMA, pencereler 21/63/126 gün).
Çıktı: yon_model.json. Eğitim amaçlıdır; getiri vaadi değildir."""
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import tavan_model as T

HERE = T.HERE
OUT = HERE / "yon_model.json"
TR = timezone(timedelta(hours=3))
H = 5
MIN_TL = 2e7                     # günlük ort. işlem ≥ 20 mn TL (alınabilir evren)
RANKED = ["ret1", "ret5", "ret21", "ret63", "ret126", "atr", "dist52", "dist21", "sma20", "sma50", "sma200", "rsi", "rv", "ltl"]
FEATS = ["r_" + k for k in RANKED] + ["mkt5", "mkt21", "mvol", "breadth"]
LABEL = {"r_ret1": "bugünkü getiri (sıra)", "r_ret5": "5g getiri (sıra)", "r_ret21": "1 ay getiri (sıra)", "r_ret63": "3 ay getiri (sıra)", "r_ret126": "6 ay getiri (sıra)", "r_atr": "oynaklık (sıra)",
         "r_dist52": "52h zirveye uzaklık (sıra)", "r_dist21": "1 ay zirvesine uzaklık (sıra)", "r_sma20": "SMA20'ye uzaklık (sıra)", "r_sma50": "SMA50'ye uzaklık (sıra)", "r_sma200": "SMA200'e uzaklık (sıra)",
         "r_rsi": "RSI (sıra)", "r_rv": "göreli hacim (sıra)", "r_ltl": "likidite (sıra)", "mkt5": "piyasa 5g getirisi", "mkt21": "piyasa 1 ay getirisi", "mvol": "piyasa dağılımı (oynaklık)", "breadth": "SMA50 üstü hisse oranı"}
TARGETS = {"A": "piyasayı yenme", "D": "5g'de %5'ten fazla düşmeme", "F": "5g sonunda ±%8 içinde"}
THR = {"A": [0.5, 0.55, 0.6], "D": [0.80, 0.85, 0.90], "F": [0.75, 0.80, 0.85]}


def wilder(x, n=14):
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def stock_frame(name, df):
    c, h, l, v, o = (df[x].astype(float) for x in ("close", "high", "low", "volume", "open"))
    pc = c.shift()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    d = c.diff()
    f = pd.DataFrame(index=df.index)
    f["ret1"] = (c / pc - 1).clip(-0.11, 0.11) * 100
    for k, n in (("ret5", 5), ("ret21", 21), ("ret63", 63), ("ret126", 126)):
        f[k] = (c / c.shift(n) - 1) * 100
    f["atr"] = wilder(tr) / c * 100
    f["dist52"] = (c / h.rolling(250, min_periods=120).max() - 1) * 100
    f["dist21"] = (c / h.rolling(21).max() - 1) * 100
    for k, n in (("sma20", 20), ("sma50", 50), ("sma200", 200)):
        f[k] = (c / c.rolling(n).mean() - 1) * 100
    f["rsi"] = 100 - 100 / (1 + wilder(d.clip(lower=0)) / wilder((-d.clip(upper=0))).replace(0, np.nan))
    f["rv"] = v / v.rolling(30).mean()
    f["ltl"] = np.log((c * v.rolling(30).mean()).clip(lower=1e4))
    f["fwd"] = (c.shift(-H) / c - 1) * 100
    f["fwd_o"] = (c.shift(-H) / o.shift(-1) - 1) * 100          # ertesi açılıştan al, 5 işlem günü sonra kapanışta sat
    f["name"] = name
    f["tl"] = np.exp(f.ltl)
    f["ok"] = np.arange(len(df)) >= 200
    return f


def build(data):
    A = pd.concat([stock_frame(n, d) for n, d in data.items() if len(d) > 320]); A["date"] = A.index
    A = A[A.ok & (A.tl >= MIN_TL)]
    g = A.groupby("date")
    A["mkt5"] = g.ret5.transform("mean"); A["mkt21"] = g.ret21.transform("mean"); A["mvol"] = g.ret1.transform("std"); A["breadth"] = g.sma50.transform(lambda s: (s > 0).mean())
    for k in RANKED:
        A["r_" + k] = g[k].rank(pct=True)
    A["ex"] = A.fwd - g.fwd.transform("mean")
    A["yA"] = (A.ex > 0).astype(float); A["yD"] = (A.fwd > -5).astype(float); A["yF"] = (A.fwd.abs() <= 8).astype(float)
    return A


def walk_forward(L, target, feats, block=40, min_train=250, l2=50.0, min_rows=20000):
    dates = np.array(sorted(L.date.unique())); out = []
    for i in range(min_train, len(dates), block):
        tr = L[L.date < dates[i] - pd.Timedelta(days=9)]               # 5 günlük etiket sızıntısına karşı boşluk
        te = L[(L.date >= dates[i]) & (L.date < (dates[i + block] if i + block < len(dates) else pd.Timestamp("2100-01-01")))]
        if len(tr) < min_rows or te.empty:
            continue
        mu, sd = tr[feats].mean().to_numpy(), tr[feats].std().replace(0, 1).to_numpy()
        b = T.fit_logit((tr[feats].to_numpy() - mu) / sd, tr[target].to_numpy(), l2=l2)
        te = te.copy(); te["raw"] = T.predict(b, (te[feats].to_numpy() - mu) / sd); te["blk"] = i; out.append(te)
    return pd.concat(out) if out else None


def r4(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 4)


ATR_TAVAN = 6                    # D/F iddiaları ATR% > 6 hisselerde fazla iddialı (D: gerçek %68 vs iddia %83; F %54): ATR≤6 koşullu bantlar ayrıca yazılır (ham 'claims' korunur)


def claim_rows(W, yc, thrs, atr_max=None):
    """İddia bantları: p >= eşik olan örneklem dışı (iç içe kalibre) tahminlerde gerçek isabet. atr_max verilirse yalnız ATR% <= atr_max hisseler.
    Güven aralığı: H günlük ufuk için kayan blok bootstrap (bitişik pencereler örtüşür; gün blokları değil H günlük bloklar)."""
    S = W if atr_max is None else W[W.atr <= atr_max]
    rows = []
    for thr in thrs:
        s = S[S.p >= thr]
        if len(s) >= 100:
            k = int(s[yc].sum())
            row = {"thr": thr, "n": int(len(s)), "days": int(s.date.nunique()), "pred": r4(s.p.mean()), "real": r4(k / len(s)), "ci": T.cluster_ci(s.date, s[yc], block=H), "ciWilson": T.wilson(k, len(s))}
            if atr_max is not None:
                row["atrMax"] = atr_max
            rows.append(row)
    return rows


def atr_deney(L, out, nested_min_n=5000, nested_min_pos=50, **wf):
    """ÖLÇÜM (üretime ALINMAZ): mutlak ATR özellikleri (log ATR, log ATR²) D/F modellerine eklenirse ileri doğrulamada fark eder mi? Yalnız ham+iç içe kalibre AUC/Brier becerisi ve ATR≤6 iddia bandı;
    yon_model.json / önbellek yazılmaz, sonuç `out` dosyasına gider. wf: walk_forward parametreleri (testte küçük örnek için)."""
    L = L.copy(); L["lAtr"] = np.log(L.atr.clip(lower=0.05)); L["lAtr2"] = L.lAtr ** 2
    res = {"atrTavan": ATR_TAVAN, "n": int(len(L)), "hedefler": {}}
    for t in "DF":
        yc = "y" + t; r = {}
        for ad, feats in (("taban", FEATS), ("atrli", FEATS + ["lAtr", "lAtr2"])):
            W = walk_forward(L, yc, feats, **wf)
            if W is None:
                continue
            N, nested = T.nested_cal(W, yc, gap_days=9, min_n=nested_min_n, min_pos=nested_min_pos)
            base = float(N[yc].mean()) if nested else float(W[yc].mean())
            X = N if nested else W.assign(p=W.raw)
            r[ad] = {"n": int(len(X)), "auc": r4(T.auc(X[yc], X.raw)), "brierSkillCal": r4(1 - float(np.mean((X.p - X[yc]) ** 2)) / float(np.mean((base - X[yc]) ** 2))),
                     "claimsAtr6": claim_rows(X, yc, THR[t], ATR_TAVAN)}
        if "taban" in r and "atrli" in r:
            r["dAuc"] = r4(r["atrli"]["auc"] - r["taban"]["auc"]); r["dBrierSkillCal"] = r4(r["atrli"]["brierSkillCal"] - r["taban"]["brierSkillCal"])
        res["hedefler"][t] = r
    Path(out).write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return res


def main(argv=None):
    argv = list(argv or [])
    data, src = T.load()
    if not data:
        print("cache yok: yön modeli atlandı (mevcut model korunur)"); return 0
    A = build(data)
    L = A[A[FEATS + ["fwd", "ex"]].notna().all(axis=1)].copy()
    if len(L) < 40000:
        print("yetersiz veri"); return 0
    if "--atr-deney" in argv:        # yalnız ölçüm: model/JSON yazılmaz (bkz. atr_deney); sonuç --out DOSYA (varsayılan: geçici klasör)
        out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else Path(tempfile.gettempdir()) / "yon_atr_deney.json"
        r = atr_deney(L, out)
        print("atr-deney ->", out, {t: (x.get("dAuc"), x.get("dBrierSkillCal")) for t, x in r["hedefler"].items()})
        return 0
    models, claims, claims_atr, extra = {}, {}, {}, {}
    for t in "ADF":
        yc = "y" + t
        W = walk_forward(L, yc, FEATS)
        if W is None or len(W) < 20000:
            print("yetersiz:", t); return 0
        iso = T.pav_calibration(W.raw.to_numpy(), W[yc].to_numpy())      # yayındaki model: tüm örneklem dışı tahminlerden öğrenilir
        base_all = float(W[yc].mean()); brier_raw = float(np.mean((W.raw - W[yc]) ** 2)); brier_base_all = float(np.mean((base_all - W[yc]) ** 2))
        auc_raw = r4(T.auc(W[yc], W.raw)); yrs = {y: r4(T.auc(g[yc], g.raw)) for y, g in W.assign(y=W.date.astype(str).str[:4]).groupby("y") if len(g) > 2000}
        # DÜRÜST ÖLÇÜM (iç içe kalibrasyon, tavan_model.py ile aynı): rapor edilen p, izotonik düzeltmeyi YALNIZ önceki bloklardan (5g etiket boşluğuyla) öğrenir.
        N, nested = T.nested_cal(W, yc, gap_days=9)
        if nested:
            W = N
        else:
            W["p"] = T.apply_iso(iso, W.raw.to_numpy())
        base = float(W[yc].mean())
        mu, sd = L[FEATS].mean().to_numpy(), L[FEATS].std().replace(0, 1).to_numpy()
        b = T.fit_logit((L[FEATS].to_numpy() - mu) / sd, L[yc].to_numpy(), l2=50.0)
        claims[t] = claim_rows(W, yc, THR[t])
        if t in "DF":
            claims_atr[t] = claim_rows(W, yc, THR[t], ATR_TAVAN)
        b_cal = float(np.mean((W.p - W[yc]) ** 2)); b_base = float(np.mean((base - W[yc]) ** 2))
        # Alan adları tavan_model/tavan_onset ile aynı: brierSkill = HAM (tüm ör. dışı örnek), brierSkillCal = iç içe kalibre, brierRawNested = ham, iç içe örnekte. brier/brierBase = gösterilen (kalibre) p.
        models[t] = {"label": TARGETS[t], "base": r4(base), "auc": auc_raw, "brier": r4(b_cal), "brierBase": r4(b_base), "aucByYear": yrs,
                     "brierSkill": r4(1 - brier_raw / brier_base_all), "brierCal": r4(b_cal), "brierSkillCal": r4(1 - b_cal / b_base), "calNested": bool(nested), "nNested": int(len(W)),
                     "brierRawNested": r4(float(np.mean((W.raw - W[yc]) ** 2))),
                     "mu": [round(float(x), 6) for x in mu], "sd": [round(float(x), 6) for x in sd], "b": [round(float(x), 6) for x in b], "iso": iso}
        if t == "A":
            W["q"] = pd.qcut(W.p.rank(method="first"), 10, labels=False)
            extra["deciles"] = [{"q": int(q), "n": int(len(g)), "real": r4(g.yA.mean()), "ex": r4(g.ex.mean()), "abs": r4((g.fwd_o - 0.5).mean())} for q, g in W.groupby("q")]
            d5 = W.sort_values("p", ascending=False).groupby("date").head(5)
            ex5 = d5.ex
            extra["top5"] = {"n": int(len(d5)), "abs": r4((d5.fwd_o - 0.5).mean()), "mkt": r4(W.fwd.mean()), "ex": r4(ex5.mean()), "beat": r4((ex5 > 0).mean()), "up": r4(((d5.fwd_o - 0.5) > 0).mean()),
                             "worst5abs": r4((W.sort_values("p").groupby("date").head(5).fwd_o - 0.5).mean())}
            h = W.date.median(); extra["top5half"] = [{"abs": r4((x.fwd_o - 0.5).mean()), "ex": r4(x.ex.mean())} for x in (d5[d5.date <= h], d5[d5.date > h])]
    rep = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "dataTo": str(A.date.max())[:10], "source": src, "stocks": int(A.name.nunique()), "days": int(A.date.nunique()), "rows": int(len(L)),
           "horizon": H, "minTl": MIN_TL, "feats": FEATS, "labels": LABEL, "models": models, "claims": claims, "atrTavan": ATR_TAVAN, "claimsAtr": claims_atr, **extra,
           "note": "Ufuk: 5 işlem günü (kapanıştan kapanışa). A = aynı gün likit evren ortalamasını yenme; D = %5'ten fazla düşmeme; F = ±%8 içinde. İleri doğrulamalı lojistik + izotonik kalibrasyon. Tek hissenin yönü şans düzeyindedir (AUC 0,50); yüksek olasılıklı ifadeler yön değil kayıp/aralık ifadeleridir. 'top5' = ertesi açılıştan al, 5 işlem günü sonra kapanışta sat, maliyet %0,5 düşülmüş. Eğitim amaçlıdır."}
    OUT.write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("dataTo", "stocks", "days", "rows", "claims", "top5", "top5half")}, ensure_ascii=False))
    print({t: (m["auc"], m["base"], m["aucByYear"]) for t, m in models.items()})
    print(extra["deciles"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
