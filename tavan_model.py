"""Tavan olasılığı modeli (kural tabanlı değil, ŞEFFAF lojistik regresyon; LLM yok). "Yarın tavan kapatır mı?" sorusuna ileri doğrulamalı (walk-forward) olasılık verir.
Tanım: günlük getiri >= %9,5 ve (OHLC varsa) kapanış günün en yükseğine <= %0,1 yakın = tavan. Yalnız kapanışta bilinen bilgiler kullanılır; model her blokta yalnız GEÇMİŞLE eğitilir.
Özellikler (hepsi t gününün kapanışında bilinir): tavan serisi uzunluğu, bugünkü getiri, göreli hacim, kapanışın gün aralığındaki yeri, 52h zirveye uzaklık, fiyat seviyesi, likidite (ort. TL hacim),
son 20/60 günde tavan sayısı ("dikkat/piyango" izi), 5 günlük getiri, oynaklık, yeni halka arz (kısa geçmiş) bayrağı.
Eğitim günlüktür (research.yml her koşuda yeniden eğitir; geniş önbellek yenilenmişse). Çıktı: tavan_model.json (başarım, kalibrasyon, risk bantları, model katsayıları). Günlük puanlama ve canlı karne: tavan_daily.py.
ALINABİLİRLİK: tavan kapanışında hisse alınamaz; ertesi açılışta kilit varsa yine alınamaz. Risk bantları bunu ayrıca ölçer. Eğitim amaçlıdır."""
import json
import math
import pickle
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
CLIP_Q = 0.005               # özellikler eğitim dağılımının %0,5-%99,5 aralığına kırpılır (canlı puanlamada da aynı sınırlar)
MIN_TL = 5e6                 # eğitim evreni (geniş önbellek) günlük ort. ≥ 5 mn TL; canlı puanlama da aynı evrenle sınırlı
OUT = HERE / "tavan_model.json"
TR = timezone(timedelta(hours=3))
FEATS = ["streak", "ret1", "rvol", "pos", "dist52", "lprice", "ltl", "cnt20", "cnt60", "ret5", "atrp", "ipo"]
LABEL = {"streak": "tavan serisi", "ret1": "bugünkü getiri", "rvol": "göreli hacim", "pos": "kapanış günün üstünde", "dist52": "52h zirveye yakınlık", "lprice": "düşük fiyat",
         "ltl": "düşük likidite (küçük hisse)", "cnt20": "son 20 günde tavan sayısı", "cnt60": "son 60 günde tavan sayısı", "ret5": "5 günlük getiri", "atrp": "yüksek oynaklık (ATR)", "ipo": "yeni halka arz"}
BANDS = [(0, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.20), (0.20, 0.40), (0.40, 0.55), (0.55, 0.70), (0.70, 1.01)]   # üst bantlar ince: "%51" ile "%69" aynı banda düşüp aynı aralığı göstermesin


def load(genis=False):
    """genis=True: ÖNCE genişletilmiş evren (cache/ohlcv_genis.pkl, canlı kuralla ~600 hisse; yalnız tavan modeli kullanır: çevrimdışı ileri doğrulamada evren dışı Brier becerisi 0,074 → 0,080).
    Yok/okunamıyorsa eski sıra (ohlcv_wide.pkl, ohlcv.pkl). Diğer modeller (yön, gün içi, tavan öncesi) genis=False ile kalır: onlar için doğrulanmadı."""
    for name in (("ohlcv_genis.pkl",) if genis else ()) + ("ohlcv_wide.pkl", "ohlcv.pkl"):
        p = HERE / "cache" / name
        if p.exists():
            return {k: v.sort_index() for k, v in pickle.loads(p.read_bytes()).items() if not k.startswith("XU")}, name
    return None, None


def stock_frame(name, df, start_cut):
    c, o, h, l, v = df.close.astype(float), df.open.astype(float), df.high.astype(float), df.low.astype(float), df.volume.astype(float)
    ret = c / c.shift() - 1
    tav = ((ret >= 0.095) & (c >= h * 0.999)).astype(int)
    arr = tav.to_numpy(); st = np.zeros(len(arr)); run = 0
    for i, a in enumerate(arr):
        run = run + 1 if a else 0
        st[i] = run
    rng = (h - l).replace(0, np.nan)
    f = pd.DataFrame(index=df.index)
    f["streak"] = np.minimum(st, 6)
    f["ret1"] = ret.clip(-0.11, 0.11) * 100
    f["rvol"] = np.log1p((v / v.rolling(30).mean()).clip(0, 30))   # canlıda: hacim / av30 (aynı tanım)
    f["pos"] = ((c - l) / rng).fillna(0.5).clip(0, 1)
    f["dist52"] = (c / h.rolling(250, min_periods=60).max() - 1).clip(-0.9, 0) * 100
    f["lprice"] = -np.log(c.clip(lower=0.5))
    f["ltl"] = -np.log((c * v.rolling(30).mean()).clip(lower=1e4))
    f["cnt20"] = tav.rolling(20).sum()
    f["cnt60"] = tav.rolling(60).sum()
    f["ret5"] = (c / c.shift(5) - 1).clip(-0.5, 0.8) * 100
    pc = c.shift()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    f["atrp"] = np.log((tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / c * 100).clip(lower=0.05))   # Wilder (RMA): canlıda kullanılan TradingView ATR(14) ile aynı tanım
    first = df.index[0]
    f["ipo"] = ((np.arange(len(df)) < 60) & (first > start_cut)).astype(float)   # veri başlangıcından sonra listelenen ve ilk 60 işlem gününde
    f["y"] = tav.shift(-1)
    f["gap"] = o.shift(-1) / c - 1
    f["oc"] = c.shift(-1) / o.shift(-1) - 1
    f["cc"] = c.shift(-1) / c - 1
    f["lock_open"] = ((o.shift(-1) / c - 1 >= 0.095) & (o.shift(-1) >= h.shift(-1) * 0.999)).astype(float)
    f["taban"] = ((c.shift(-1) / c - 1 <= -0.095) & (c.shift(-1) <= l.shift(-1) * 1.001)).astype(float)
    f["name"] = name
    f["close"] = c
    f["ok"] = (np.arange(len(df)) >= 60) & ((c * v.rolling(30).mean()) >= MIN_TL).to_numpy()   # o günkü likidite (yalnız geçmiş): evren bugünün hacmine göre seçildiği için sönmüş dönemler eğitimden çıkar, canlıdaki ≥5 mn TL kuralıyla aynı
    return f


def fit_logit(X, y, l2=1.0, it=25):
    n, d = X.shape
    Xb = np.hstack([np.ones((n, 1)), X])
    b = np.zeros(d + 1)
    reg = np.eye(d + 1) * l2; reg[0, 0] = 0
    for _ in range(it):
        z = np.clip(Xb @ b, -30, 30); p = 1 / (1 + np.exp(-z))
        g = Xb.T @ (p - y) + reg @ b
        W = p * (1 - p) + 1e-9
        Hm = (Xb * W[:, None]).T @ Xb + reg
        step = np.linalg.solve(Hm, g)
        b -= step
        if np.max(np.abs(step)) < 1e-6:
            break
    return b


def predict(b, X):
    z = np.clip(np.hstack([np.ones((len(X), 1)), X]) @ b, -30, 30)
    return 1 / (1 + np.exp(-z))


def auc(y, p):
    y = np.asarray(y); p = np.asarray(p)
    pos = y == 1
    n1, n0 = pos.sum(), (~pos).sum()
    if n1 == 0 or n0 == 0:
        return None
    r = pd.Series(p).rank().to_numpy()
    return float((r[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    ph = k / n
    d = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / d
    h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return [round(max(0, c - h), 4), round(min(1, c + h), 4)]


def cluster_ci(dates, y, boot=500, seed=11, z=1.96, block=1):
    """Gün-kümeli (gün-blok bootstrap) %95 aralık: aynı günün hisseleri ortak piyasa şokuna bağlı olduğundan Wilson'ın bağımsızlık varsayımı aralığı daraltır.
    Günler yeniden örneklenir, oran = toplam başarı / toplam gözlem. 5'ten az gün varsa Wilson'a düşer.
    block > 1: ÇOK GÜNLÜK ufuk (örn. 5g getiri etiketi; ardışık günlerin pencereleri örtüşür): ardışık `block` günlük (kayan) bloklar yeniden örneklenir; gün sayısı 3·block'tan azsa tek günlük yönteme düşer.
    block = 1 davranışı değişmez (aynı tohum, aynı sonuç)."""
    y = np.asarray(y, dtype=float); n = len(y)
    if n == 0:
        return [None, None]
    _, inv = np.unique(np.asarray(dates), return_inverse=True)
    nd = inv.max() + 1
    if nd < 5:
        return wilson(int(y.sum()), n)
    k = np.bincount(inv, weights=y, minlength=nd); c = np.bincount(inv, minlength=nd).astype(float)
    rng = np.random.default_rng(seed)
    if block > 1 and nd >= 3 * block:
        nb = -(-nd // block)
        st = rng.integers(0, nd - block + 1, size=(boot, nb))
        idx = (st[:, :, None] + np.arange(block)[None, None, :]).reshape(boot, -1)[:, :nd]
        r = k[idx].sum(axis=1) / c[idx].sum(axis=1)
        return [round(float(np.percentile(r, 2.5)), 4), round(float(np.percentile(r, 97.5)), 4)]
    idx = rng.integers(0, nd, size=(boot, nd))
    r = k[idx].sum(axis=1) / c[idx].sum(axis=1)
    return [round(float(np.percentile(r, 2.5)), 4), round(float(np.percentile(r, 97.5)), 4)]


def day_auc(dates, y, p):
    """Gün-içi AUC: her günde hisseler arası sıralama AUC'si (yalnız iki sınıfı da içeren günler), günlerin ortalaması. Piyasa geneli zamanlamayı (günler arası) dışarıda bırakır.
    Dönüş: (ortalama AUC | None, kullanılan gün sayısı)."""
    df = pd.DataFrame({"d": np.asarray(dates), "y": np.asarray(y), "p": np.asarray(p)})
    vals = []
    for _, g in df.groupby("d"):
        a = auc(g.y, g.p) if g.y.nunique() == 2 else None
        if a is not None:
            vals.append(a)
    return (round(float(np.mean(vals)), 4) if vals else None), len(vals)


def nested_cal(O, ycol, gap_days=9, min_n=5000, min_pos=50):
    """İç içe (dürüst) kalibrasyon: her blokta izotonik düzeltme YALNIZ önceki bloklardan (etiket ufku kadar takvim günü boşlukla) öğrenilir; 'p' sütunu eklenir.
    Dönüş: (iç içe değerlendirilen O, True) | (O, False; 'p' eklenmez). O: 'raw' ve 'blk' sütunları şart."""
    nest = []
    for blk in sorted(O.blk.unique()):
        cur = O[O.blk == blk].copy()
        prev = O[(O.blk < blk) & (O.date < cur.date.min() - pd.Timedelta(days=gap_days))]
        if len(prev) < min_n or prev[ycol].sum() < min_pos:
            continue
        cur["p"] = apply_iso(pav_calibration(prev.raw.to_numpy(), prev[ycol].to_numpy()), cur.raw.to_numpy()); nest.append(cur)
    return (pd.concat(nest), True) if nest else (O, False)


def nested_p2(O, ycol="y", min_n=5000, min_pos=50):
    """İç içe kalibrasyon (ana p) + GÖLGE p2 (tavan durumuna göre ayrı eşleme): her blokta iki düzeltme de YALNIZ önceki bloklardan öğrenilir. O: 'raw','blk','streak',ycol şart.
    Dönüş: p ve p2 sütunlu birleşik DataFrame; yetersizse None."""
    nest = []
    for blk in sorted(O.blk.unique()):
        prev, cur = O[O.blk < blk], O[O.blk == blk].copy()
        if len(prev) < min_n or prev[ycol].sum() < min_pos:
            continue
        cur["p"] = apply_iso(pav_calibration(prev.raw.to_numpy(), prev[ycol].to_numpy()), cur.raw.to_numpy())
        it, idg = split_iso(prev, ycol)
        cur["p2"] = apply_split(it, idg, cur.raw.to_numpy(), cur.streak.to_numpy() > 0)
        nest.append(cur)
    return pd.concat(nest) if nest else None


def build(data):
    start_cut = min(df.index[0] for df in data.values()) + pd.Timedelta(days=10)
    frames = [stock_frame(n, df, start_cut) for n, df in data.items() if len(df) > 130]
    A = pd.concat(frames)
    A["date"] = A.index
    return A


def walk_forward(A, feats, block=40, min_train=250):
    """Genişleyen pencere: her blokta yalnız önceki günlerle eğit, sonraki 40 işlem gününü tahmin et."""
    L = A[A.ok & A[feats].notna().all(axis=1) & A.y.notna()].copy()
    dates = np.array(sorted(L.date.unique()))
    oos = []
    for i in range(min_train, len(dates), block):
        tr = L[L.date < dates[i]]
        te = L[(L.date >= dates[i]) & (L.date < (dates[i + block] if i + block < len(dates) else pd.Timestamp("2100-01-01")))]
        if len(tr) < 5000 or tr.y.sum() < 50 or te.empty:
            continue
        lo, hi = tr[feats].quantile(CLIP_Q).to_numpy(), tr[feats].quantile(1 - CLIP_Q).to_numpy()   # eğitim aralığına kırp: canlıda aşırı oynak/illikit hisselerde doğrusal ekstrapolasyon olasılığı şişirmesin
        Xtr, Xte = np.clip(tr[feats].to_numpy(), lo, hi), np.clip(te[feats].to_numpy(), lo, hi)
        mu, sd = Xtr.mean(axis=0), np.where(Xtr.std(axis=0) == 0, 1, Xtr.std(axis=0))
        b = fit_logit((Xtr - mu) / sd, tr.y.to_numpy())
        te = te.copy(); te["p"] = predict(b, (Xte - mu) / sd); te["blk"] = i
        oos.append(te)
    return pd.concat(oos) if oos else None


def metrics(O):
    base = float(O.y.mean())
    return {"n": int(len(O)), "base": round(base, 4), "auc": round(auc(O.y, O.p), 4), "brier": round(float(np.mean((O.p - O.y) ** 2)), 5), "brierBase": round(float(np.mean((base - O.y) ** 2)), 5)}


def pav_calibration(p, y, nbins=60):
    """Eşit sayılı kutulara bölüp tek yönlü (artan) izotonik düzeltme (PAV). Üst %3 daha ince kutulara bölünür (yüksek olasılıklar az sayıda ve ayrım orada önemli).
    Dönüş: [[ortalama p, kalibre p], ...] (artan)."""
    o = np.argsort(p)
    ps, ys = np.asarray(p)[o], np.asarray(y)[o]
    q = np.concatenate([np.linspace(0, 0.97, nbins + 1), np.linspace(0.97, 1.0, 31)[1:]])
    edges = np.unique((q * len(ps)).astype(int))
    xs, vs, ws = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        if b > a:
            xs.append(float(ps[a:b].mean())); vs.append(float(ys[a:b].mean())); ws.append(b - a)
    blocks = [[v, w, [x]] for x, v, w in zip(xs, vs, ws)]
    i = 0
    while i < len(blocks) - 1:
        if blocks[i][0] > blocks[i + 1][0] + 1e-12:
            v = (blocks[i][0] * blocks[i][1] + blocks[i + 1][0] * blocks[i + 1][1]) / (blocks[i][1] + blocks[i + 1][1])
            blocks[i] = [v, blocks[i][1] + blocks[i + 1][1], blocks[i][2] + blocks[i + 1][2]]
            del blocks[i + 1]
            i = max(0, i - 1)
        else:
            i += 1
    pts = []
    for v, w, xl in blocks:
        pts.append([round(float(np.mean(xl)), 5), round(float(v), 5)])
    return pts


def apply_iso(pts, p):
    xs = np.array([a for a, _ in pts]); vs = np.array([b for _, b in pts])
    return np.interp(p, xs, vs)


SPLIT_MIN_N, SPLIT_MIN_POS = 3000, 40     # durum grubunda (tavan kapatmış / kapatmamış) ayrı eşleme için en az örnek ve olay; yoksa genel eşleme kullanılır


def split_iso(prev, ycol="y", flag="streak"):
    """GÖLGE p2: bugün tavan kapatmış (streak > 0) ve kapatmamış hisseler için AYRI izotonik eşleme (ham olasılık -> kalibre). Dönüş: (isoTavan, isoDegil).
    Bir grup yeterince büyük değilse o grup için genel (birleşik) eşleme kullanılır."""
    glob = pav_calibration(prev.raw.to_numpy(), prev[ycol].to_numpy())
    res = []
    for m in (prev[flag] > 0, prev[flag] <= 0):
        s = prev[m]
        res.append(pav_calibration(s.raw.to_numpy(), s[ycol].to_numpy()) if len(s) >= SPLIT_MIN_N and s[ycol].sum() >= SPLIT_MIN_POS else glob)
    return res[0], res[1]


def apply_split(iso_t, iso_d, raw, tavan_now):
    """raw: ham olasılıklar; tavan_now: bool dizisi (bugün tavan kapatmış mı). Durum grubuna göre ilgili eşlemeyi uygular."""
    raw = np.asarray(raw, dtype=float)
    return np.where(np.asarray(tavan_now, dtype=bool), apply_iso(iso_t, raw), apply_iso(iso_d, raw))


def main(argv=None):
    data, src = load(genis=True)
    if not data:
        print("cache yok: tavan modeli atlandı (mevcut model korunur)")
        return 0
    A = build(data)
    O = walk_forward(A, FEATS)
    if O is None or len(O) < 2000:
        print("yetersiz veri")
        return 0
    m = metrics(O)
    m["brierSkill"] = round(1 - m["brier"] / m["brierBase"], 4)
    O_s = walk_forward(A, ["streak"])
    O_s2 = walk_forward(A, ["streak", "ret1", "pos"])
    simple = {"streakOnly": round(auc(O_s.y, O_s.p), 4), "streak_ret_pos": round(auc(O_s2.y, O_s2.p), 4)}
    # Kalibrasyon: ham olasılık yüksek bantlarda fazla iddialı çıkıyor (örn. ham %59 → gerçek %46): örneklem dışı tahminlerden izotonik düzeltme öğrenilir ve GÖSTERİLEN olasılık düzeltilmiştir.
    # ABLASYON (model davranışı değişmez, yalnız ölçüm): gün-içi AUC (aynı gün hisseler arası sıralama) ve yalnız [atrp, ltl] taban modeli. Tam modelin değeri taban kadar ise ek özellikler katkı sağlamıyordur.
    O_b = walk_forward(A, ["atrp", "ltl"])
    ablasyon = {"aucTam": m["auc"], "aucTabanAtrpLtl": round(auc(O_b.y, O_b.p), 4) if O_b is not None else None}
    ablasyon["aucGunici"], ablasyon["guniciGun"] = day_auc(O.date, O.y, O.p)
    if O_b is not None:
        ablasyon["aucGuniciTaban"], _ = day_auc(O_b.date, O_b.y, O_b.p)
        ablasyon["dAucTamMinusTaban"] = round(ablasyon["aucTam"] - ablasyon["aucTabanAtrpLtl"], 4)
    iso = pav_calibration(O.p.to_numpy(), O.y.to_numpy())      # yayındaki model: tüm örneklem dışı tahminlerden öğrenilir
    O = O.copy(); O["raw"] = O.p
    iso_t, iso_d = split_iso(O)         # GÖLGE p2: tüm örneklem dışı tahminlerden, tavan durumuna göre ayrı eşleme (canlıda tavan_daily.py p2 üretir; gösterilen p DEĞİŞMEZ)
    # DÜRÜST ÖLÇÜM (iç içe kalibrasyon): rapor edilen kalibre olasılık, düzeltmeyi YALNIZ önceki bloklardan öğrenir; böylece bantlar kendi üzerinde ayarlanıp "mükemmel" görünmez.
    N2 = nested_p2(O)
    nest = [N2] if N2 is not None else []
    if nest:
        O = N2; m["calNested"] = True; m["nNested"] = int(len(O)); m["aucRawNested"] = round(auc(O.y, O.raw), 4); m["brierRawNested"] = round(float(np.mean((O.raw - O.y) ** 2)), 5); m["brierBase"] = round(float(np.mean((O.y.mean() - O.y) ** 2)), 5)
    else:
        O["p"] = apply_iso(iso, O.raw.to_numpy()); m["calNested"] = False
    m["brierCal"] = round(float(np.mean((O.p - O.y) ** 2)), 5)
    m["brierSkillCal"] = round(1 - m["brierCal"] / m["brierBase"], 4)
    bands2 = []
    if "p2" in O:      # GÖLGE p2 ölçümü (iç içe; bilgi): durum-ayrı kalibrasyon Brier becerisini artırıyor mu? Gösterilen p ve kapı kararları bunu KULLANMAZ.
        m["brierCal2"] = round(float(np.mean((O.p2 - O.y) ** 2)), 5); m["brierSkillCal2"] = round(1 - m["brierCal2"] / m["brierBase"], 4); m["dBrierSkill2"] = round(m["brierSkillCal2"] - m["brierSkillCal"], 4)
        for lo, hi in BANDS:
            s = O[(O.p2 >= lo) & (O.p2 < hi)]
            if len(s) >= 20:
                bands2.append({"lo": lo, "hi": min(hi, 1.0), "n": int(len(s)), "pred": round(float(s.p2.mean()), 4), "real": round(float(s.y.mean()), 4), "ci": cluster_ci(s.date, s.y), "days": int(s.date.nunique())})
    bands = []
    for lo, hi in BANDS:
        s = O[(O.p >= lo) & (O.p < hi)]
        if len(s) < 20:
            continue
        k = int(s.y.sum())
        nz = s[s.y == 0]
        bands.append({"lo": lo, "hi": min(hi, 1.0), "n": int(len(s)), "pred": round(float(s.p.mean()), 4), "real": round(k / len(s), 4), "ci": cluster_ci(s.date, s.y), "ciWilson": wilson(k, len(s)), "days": int(s.date.nunique()),
                      "lock": round(float(s.lock_open.mean()), 4), "gap": round(float(s.gap.mean() * 100), 2), "oc": round(float(s.oc.mean() * 100), 2),
                      "cc": round(float(s.cc.mean() * 100), 2), "taban": round(float(s.taban.mean()), 4), "cc_miss": round(float(nz.cc.mean() * 100), 2) if len(nz) else None})
    top = O.nlargest(max(50, len(O) // 100), "p")
    topx = {"n": int(len(top)), "hit": round(float(top.y.mean()), 4), "lift": round(float(top.y.mean() / m["base"]), 2)}
    # nihai model (tüm etiketli veri)
    L = A[A.ok & A[FEATS].notna().all(axis=1) & A.y.notna()]
    clo, chi = L[FEATS].quantile(CLIP_Q).to_numpy(), L[FEATS].quantile(1 - CLIP_Q).to_numpy()
    XL = np.clip(L[FEATS].to_numpy(), clo, chi)
    mu, sd = XL.mean(axis=0), np.where(XL.std(axis=0) == 0, 1, XL.std(axis=0))
    b = fit_logit((XL - mu) / sd, L.y.to_numpy())
    coef = sorted([{"f": f, "label": LABEL[f], "beta": round(float(b[i + 1]), 3)} for i, f in enumerate(FEATS)], key=lambda x: -abs(x["beta"]))
    # zaman içi kararlılık: yıl bazında AUC
    O["yr"] = O.date.astype(str).str[:4]
    byyr = {y: round(auc(g.y, g.raw), 3) for y, g in O.groupby("yr") if g.y.sum() >= 30}
    rep = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "dataTo": str(A.date.max())[:10], "source": src, "stocks": int(A.name.nunique()), "days": int(A.date.nunique()),
           "events": int(A.y.sum()), "baseRate": round(float(L.y.mean()), 4), "wf": m, "simple": simple, "ablasyon": ablasyon, "top1pct": topx, "bands": bands, "coef": coef, "labels": LABEL, "aucByYear": byyr,
           "model": {"feats": FEATS, "mu": [round(float(x), 6) for x in mu], "sd": [round(float(x), 6) for x in sd], "b": [round(float(x), 6) for x in b], "iso": iso, "lo": [round(float(x), 6) for x in clo], "hi": [round(float(x), 6) for x in chi], "minTl": MIN_TL, "isoTavan": iso_t, "isoDegil": iso_d},
           "bands2": bands2, "evren": sorted(L.name.unique().tolist()),    # evren: eğitimde (ok & etiketli) kullanılan hisseler; tavan_daily canlı satırlara dışındakiler için 'dis' bayrağı koyar
           "note": "Olasılıklar ileri doğrulamalı (her blokta yalnız geçmişle eğitilen) lojistik modelden gelir ve örneklem dışı sonuçlara göre kalibre edilir; tavan = günlük getiri >= %9,5 ve kapanış günün zirvesinde. Alınabilirlik: tavan kapanışında hisse alınamaz; ertesi açılışta kilit varsa yine alınamaz. Eğitim amaçlıdır."}
    OUT.write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("dataTo", "stocks", "days", "events", "baseRate", "wf", "simple", "top1pct", "aucByYear")}, ensure_ascii=False))
    for bnd in bands:
        print(bnd)
    print([(c["label"], c["beta"]) for c in coef])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
