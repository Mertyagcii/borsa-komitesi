"""Formasyon / gösterge kütüphanesinin KENDİ verimizde ölçümü (eğitim amaçlı; getiri vaadi değildir).
Her formasyon: kapanışta tespit edilir (ileriye bakma yok; pivotlar 3 çubuk gecikmeyle onaylanır) -> ertesi AÇILIŞTA alınır -> H işlem günü sonra kapanışta satılır.
Ölçü: aynı gün evren ortalamasına göre FAZLA getiri (puan). Yalnız alınabilir evren (ort. işlem >= 20 mn TL), tavan/taban açılışlı girişler hariç.
İstatistik: gün bazlı kümeleme (aynı günün sinyalleri bağımsız değil), örtüşen pencereler için etkin n = gün/H, Benjamini-Hochberg FDR, ilk/ikinci yarı tutarlılığı.
Çıktı: pattern_research.json  (python pattern_research.py)"""
import json
import math
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

import tavan_model as T

HERE = T.HERE
OUT = HERE / "pattern_research.json"
TR = timezone(timedelta(hours=3))
MIN_TL = 2e7
HS = (5, 10)
K = 3  # pivot onay gecikmesi


def wilder(x, n=14):
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def pivots_patterns(o, h, l, c):
    """Pivot tabanlı formasyonlar; döner: dict ad -> bool dizisi."""
    n = len(c)
    names = ["cift_dip", "cift_tepe", "obo", "ters_obo", "yukselen_ucgen", "alcalan_ucgen"]
    out = {k: np.zeros(n, bool) for k in names}
    ph, pl = [], []  # (idx, değer) onaylı
    for t in range(2 * K, n):
        j = t - K
        if h[j] >= h[j - K:t + 1].max():
            ph.append((j, h[j]))
        if l[j] <= l[j - K:t + 1].min():
            pl.append((j, l[j]))
        ph = ph[-6:]; pl = pl[-6:]
        # çift dip: iki dip yakın seviyede, aralarında tepe; kapanış tepeyi yukarı keser (ilk gün)
        if len(pl) >= 2:
            (i1, v1), (i2, v2) = pl[-2], pl[-1]
            if 8 <= i2 - i1 <= 60 and abs(v2 - v1) / v1 < 0.03 and t - i2 <= 30:
                peak = h[i1:i2 + 1].max()
                if c[t] > peak and c[t - 1] <= peak:
                    out["cift_dip"][t] = True
        if len(ph) >= 2:
            (i1, v1), (i2, v2) = ph[-2], ph[-1]
            if 8 <= i2 - i1 <= 60 and abs(v2 - v1) / v1 < 0.03 and t - i2 <= 30:
                trough = l[i1:i2 + 1].min()
                if c[t] < trough and c[t - 1] >= trough:
                    out["cift_tepe"][t] = True
        # omuz-baş-omuz (3 tepe) ve tersi
        if len(ph) >= 3:
            (a, va), (b, vb), (d, vd) = ph[-3], ph[-2], ph[-1]
            if vb > va * 1.03 and vb > vd * 1.03 and abs(va - vd) / vb < 0.06 and d - a <= 90 and t - d <= 20:
                neck = min(l[a:b + 1].min(), l[b:d + 1].min())
                if c[t] < neck and c[t - 1] >= neck:
                    out["obo"][t] = True
        if len(pl) >= 3:
            (a, va), (b, vb), (d, vd) = pl[-3], pl[-2], pl[-1]
            if vb < va * 0.97 and vb < vd * 0.97 and abs(va - vd) / va < 0.06 and d - a <= 90 and t - d <= 20:
                neck = max(h[a:b + 1].max(), h[b:d + 1].max())
                if c[t] > neck and c[t - 1] <= neck:
                    out["ters_obo"][t] = True
        # üçgenler
        if len(ph) >= 3 and len(pl) >= 2:
            hs = [v for _, v in ph[-3:]]
            if max(hs) / min(hs) < 1.015 and pl[-1][1] > pl[-2][1] * 1.01 and ph[-1][0] - ph[-3][0] <= 80 and t - ph[-1][0] <= 20:
                lvl = max(hs)
                if c[t] > lvl and c[t - 1] <= lvl:
                    out["yukselen_ucgen"][t] = True
        if len(pl) >= 3 and len(ph) >= 2:
            ls = [v for _, v in pl[-3:]]
            if max(ls) / min(ls) < 1.015 and ph[-1][1] < ph[-2][1] * 0.99 and pl[-1][0] - pl[-3][0] <= 80 and t - pl[-1][0] <= 20:
                lvl = min(ls)
                if c[t] < lvl and c[t - 1] >= lvl:
                    out["alcalan_ucgen"][t] = True
    return out


def stock_signals(name, df):
    o, h, l, c, v = (df[x].astype(float) for x in ("open", "high", "low", "close", "volume"))
    n = len(df)
    pc = c.shift()
    body = (c - o).abs(); rng = (h - l).replace(0, np.nan)
    up = c > o; dn = c < o
    sma20, sma50, sma200 = (c.rolling(k).mean() for k in (20, 50, 200))
    trend_dn = c < sma20; trend_up = c > sma20
    S = {}
    # --- mum formasyonları ---
    S["doji"] = (body <= 0.1 * rng)
    lw = (np.minimum(o, c) - l); uw = (h - np.maximum(o, c))
    S["cekic"] = (lw >= 2 * body) & (uw <= 0.3 * body.clip(lower=1e-9)) & (body > 0) & trend_dn.shift()
    S["ters_cekic"] = (uw >= 2 * body) & (lw <= 0.3 * body.clip(lower=1e-9)) & (body > 0) & trend_dn.shift()
    S["kayan_yildiz"] = (uw >= 2 * body) & (lw <= 0.3 * body.clip(lower=1e-9)) & (body > 0) & trend_up.shift()
    S["asili_adam"] = (lw >= 2 * body) & (uw <= 0.3 * body.clip(lower=1e-9)) & (body > 0) & trend_up.shift()
    S["yutan_boga"] = up & dn.shift() & (o <= c.shift()) & (c >= o.shift()) & (body > body.shift())
    S["yutan_ayi"] = dn & up.shift() & (o >= c.shift()) & (c <= o.shift()) & (body > body.shift())
    S["harami_boga"] = up & dn.shift() & (o > c.shift()) & (c < o.shift()) & (body < body.shift() * 0.6)
    S["harami_ayi"] = dn & up.shift() & (o < c.shift()) & (c > o.shift()) & (body < body.shift() * 0.6)
    S["sabah_yildizi"] = dn.shift(2) & (body.shift() < body.shift(2) * 0.4) & up & (c > (o.shift(2) + c.shift(2)) / 2) & (body.shift(2) > 0.5 * rng.shift(2))
    S["aksam_yildizi"] = up.shift(2) & (body.shift() < body.shift(2) * 0.4) & dn & (c < (o.shift(2) + c.shift(2)) / 2) & (body.shift(2) > 0.5 * rng.shift(2))
    S["uc_beyaz_asker"] = up & up.shift() & up.shift(2) & (c > c.shift()) & (c.shift() > c.shift(2)) & (o > o.shift()) & (o.shift() > o.shift(2))
    S["uc_kara_karga"] = dn & dn.shift() & dn.shift(2) & (c < c.shift()) & (c.shift() < c.shift(2)) & (o < o.shift()) & (o.shift() < o.shift(2))
    S["delici_cizgi"] = up & dn.shift() & (o < l.shift()) & (c > (o.shift() + c.shift()) / 2) & (c < o.shift())
    S["kara_bulut"] = dn & up.shift() & (o > h.shift()) & (c < (o.shift() + c.shift()) / 2) & (c > o.shift())
    S["marubozu_boga"] = up & (body >= 0.9 * rng) & (c / pc - 1 > 0.02) & (c / pc - 1 < 0.09)
    S["marubozu_ayi"] = dn & (body >= 0.9 * rng) & (c / pc - 1 < -0.02) & (c / pc - 1 > -0.09)
    S["ic_bar"] = (h < h.shift()) & (l > l.shift())
    S["dis_bar_boga"] = (h > h.shift()) & (l < l.shift()) & up
    S["cift_dip_cubuk"] = ((l - l.shift()).abs() / l < 0.003) & dn.shift() & up & trend_dn.shift()
    # --- fiyat / kanal / ortalama ---
    for w in (20, 55):
        S[f"donchian{w}_yukari"] = (c > h.shift().rolling(w).max())
        S[f"donchian{w}_asagi"] = (c < l.shift().rolling(w).min())
    S["zirve52_yeni"] = (c >= h.rolling(250, min_periods=200).max())
    S["dip52_yeni"] = (c <= l.rolling(250, min_periods=200).min())
    S["altin_kesisim"] = (sma50 > sma200) & (sma50.shift() <= sma200.shift())
    S["olum_kesisim"] = (sma50 < sma200) & (sma50.shift() >= sma200.shift())
    S["sma50_yukari_kes"] = (c > sma50) & (c.shift() <= sma50.shift())
    S["sma50_asagi_kes"] = (c < sma50) & (c.shift() >= sma50.shift())
    S["sma200_yukari_kes"] = (c > sma200) & (c.shift() <= sma200.shift())
    S["sma20_sma50_yukari"] = (sma20 > sma50) & (sma20.shift() <= sma50.shift())
    e12, e26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    macd = e12 - e26; sig = macd.ewm(span=9, adjust=False).mean()
    S["macd_yukari"] = (macd > sig) & (macd.shift() <= sig.shift())
    S["macd_asagi"] = (macd < sig) & (macd.shift() >= sig.shift())
    S["macd_sifir_yukari"] = (macd > 0) & (macd.shift() <= 0)
    d = c.diff(); rsi = 100 - 100 / (1 + wilder(d.clip(lower=0)) / wilder((-d.clip(upper=0))).replace(0, np.nan))
    S["rsi_asiri_satim"] = rsi < 30
    S["rsi_asiri_alim"] = rsi > 70
    S["rsi30_yukari_kes"] = (rsi > 30) & (rsi.shift() <= 30)
    S["rsi70_asagi_kes"] = (rsi < 70) & (rsi.shift() >= 70)
    S["rsi_boga_uyumsuzluk"] = (c <= c.rolling(20).min()) & (rsi > rsi.rolling(20).min().shift(5) + 3) & (rsi < 40)
    m20, s20 = c.rolling(20).mean(), c.rolling(20).std()
    bu, bl = m20 + 2 * s20, m20 - 2 * s20
    bw = (bu - bl) / m20
    S["boll_alt_temas"] = c < bl
    S["boll_ust_kirilim"] = (c > bu) & (c.shift() <= bu.shift())
    S["boll_sikisma_yukari"] = (bw.shift() <= bw.rolling(120, min_periods=60).quantile(0.1).shift()) & (c > bu)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    S["nr7_kirilim"] = ((h - l).shift() <= (h - l).rolling(7).min().shift()) & (c > h.shift())
    gap = o / pc - 1
    S["bosluk_yukari_2"] = (gap > 0.02) & (gap < 0.09) & (l > pc)
    S["bosluk_asagi_2"] = (gap < -0.02) & (gap > -0.09) & (h < pc)
    rv = v / v.rolling(30).mean()
    S["hacim3x_yesil"] = (rv >= 3) & up & (c / pc - 1 < 0.09)
    S["hacim3x_kirmizi"] = (rv >= 3) & dn & (c / pc - 1 > -0.09)
    run10 = c.shift(5) / c.shift(15) - 1
    tight = (h.rolling(5).max().shift() / l.rolling(5).min().shift() - 1) < 0.05
    S["bayrak_yukari"] = (run10 > 0.15) & tight & (c > h.shift().rolling(5).max())
    S["ardisik_5_yesil"] = up & up.shift() & up.shift(2) & up.shift(3) & up.shift(4)
    S["ardisik_5_kirmizi"] = dn & dn.shift() & dn.shift(2) & dn.shift(3) & dn.shift(4)
    S["yukari_3gun_dusus_sonrasi"] = up & (c / c.shift(3) - 1 < -0.08).shift()
    S["haftalik_zirve_kirilim"] = (c > h.shift().rolling(5).max()) & (c.shift() < h.shift(2).rolling(5).max())
    # --- pivot tabanlı ---
    pp = pivots_patterns(o.to_numpy(), h.to_numpy(), l.to_numpy(), c.to_numpy())
    for k, arr in pp.items():
        S[k] = pd.Series(arr, index=df.index)
    f = pd.DataFrame({k: v.fillna(False).astype(bool) for k, v in S.items()}, index=df.index)
    for H in HS:
        f[f"fwd{H}"] = (c.shift(-H) / o.shift(-1) - 1) * 100
    nxt = o.shift(-1) / c - 1
    f["lock"] = (nxt >= 0.09) | (nxt <= -0.09) | (c / pc - 1 >= 0.095)
    f["tl"] = c * v.rolling(30).mean()
    f["ok"] = np.arange(n) >= 200
    f["name"] = name
    return f


def tstat(date_means, H):
    x = np.asarray(date_means, float); x = x[~np.isnan(x)]
    if len(x) < 10:
        return 0.0
    neff = max(len(x) / H, 2)
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(neff) + 1e-12))


def bh(pvals, q=0.10):
    m = len(pvals); order = np.argsort(pvals); ok = np.zeros(m, bool); mx = -1
    for rank, i in enumerate(order, 1):
        if pvals[i] <= q * rank / m:
            mx = rank
    for rank, i in enumerate(order, 1):
        if rank <= mx:
            ok[i] = True
    return ok


def normal_p(t):
    return math.erfc(abs(t) / math.sqrt(2))


def run():
    data, src = T.load()
    if not data:
        print("cache yok"); return 1
    frames = [stock_signals(n, d) for n, d in data.items() if len(d) > 320]
    A = pd.concat(frames); A["date"] = A.index
    A = A[A.ok & (A.tl >= MIN_TL) & ~A.lock]
    pats = [c for c in A.columns if c not in ("tl", "ok", "name", "date", "lock") and not c.startswith("fwd")]
    dates = np.sort(A.date.unique()); mid = dates[len(dates) // 2]
    rows = []
    for H in HS:
        col = f"fwd{H}"
        B = A.dropna(subset=[col]).copy()
        B["ex"] = B[col] - B.groupby("date")[col].transform("mean")
        base_mean = float(B.ex.mean())
        for p in pats:
            s = B[B[p]]
            if len(s) < 100:
                continue
            dm = s.groupby("date").ex.mean()
            t = tstat(dm.values, H)
            h1 = s[s.date < mid].ex; h2 = s[s.date >= mid].ex
            rows.append({"p": p, "H": H, "n": int(len(s)), "gun": int(dm.size), "ex": round(float(s.ex.mean()), 3), "abs": round(float(s[col].mean()), 3),
                         "win": round(float((s.ex > 0).mean()) * 100, 1), "t": round(t, 2), "pv": normal_p(t),
                         "ex1": round(float(h1.mean()), 3) if len(h1) > 30 else None, "ex2": round(float(h2.mean()), 3) if len(h2) > 30 else None})
    pv = np.array([r["pv"] for r in rows]); sig = bh(pv, 0.10)
    for r, s_ in zip(rows, sig):
        r["fdr"] = bool(s_)
        same = r["ex1"] is not None and r["ex2"] is not None and (r["ex1"] > 0) == (r["ex2"] > 0) == (r["ex"] > 0)
        r["stab"] = bool(same)
        r["verdict"] = ("KANITLI (FDR+tutarlı)" if r["fdr"] and same else "zayıf iz (FDR geçti, yarılar tutarsız)" if r["fdr"] else "ayırt etmiyor")
        r["pv"] = round(r["pv"], 4)
    rows.sort(key=lambda r: -abs(r["t"]))
    out = {"generated": datetime.now(TR).isoformat(timespec="seconds"), "dataTo": str(pd.Timestamp(dates[-1]).date()), "source": src, "universe": f"ort. işlem >= {MIN_TL/1e6:.0f} mn TL",
           "stocks": len(frames), "days": int(len(dates)), "patterns": len(pats), "tests": len(rows), "rows": rows,
           "note": "Fazla getiri = aynı gün evren ortalamasına göre; giriş ertesi açılış; tavan/taban girişleri hariç. Eğitim amaçlı; getiri vaadi değil."}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{out['tests']} test, {len(pats)} formasyon, {len(frames)} hisse, {out['days']} gün, veri ->{out['dataTo']}")
    print(f"{'formasyon':26} {'H':>3} {'n':>7} {'fazla':>7} {'ham':>7} {'isabet':>6} {'t':>6}  ilk/ikinci yarı  sonuç")
    for r in rows[:40]:
        print(f"{r['p']:26} {r['H']:>3} {r['n']:>7} {r['ex']:>7.2f} {r['abs']:>7.2f} {r['win']:>6.1f} {r['t']:>6.2f}  {r['ex1']}/{r['ex2']}  {r['verdict']}")
    print("KANITLI:", sum(1 for r in rows if r["verdict"].startswith("KANITLI")), "| FDR geçen:", sum(1 for r in rows if r["fdr"]), "| toplam:", len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(run())
