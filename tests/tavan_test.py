"""tavan_model.py + tavan_daily.py: gelecek sızıntısı, kalibrasyon, durum/seri sayımı, idempotentlik ve canlı karne skorlaması (sentetik). run_tests.py çağırır."""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import tavan_daily as D
import tavan_model as M

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


# --- model: özellikler ve etiket ---
def synth(n=400, seed=1):
    rng = np.random.default_rng(seed)
    r = rng.normal(0, 0.02, n)
    r[[100, 101, 102, 250]] = 0.10          # 100-102: üç günlük tavan serisi, 250: tek tavan
    c = 10 * np.exp(np.cumsum(r))
    h = c * 1.0; l = c * 0.97; o = c * 0.99                      # kapanış = gün zirvesi
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": rng.uniform(1e5, 2e5, n)}, index=idx)


df = synth()
f = M.stock_frame("S", df, pd.Timestamp("2023-12-01"))
chk("tavan serisi doğru sayılır (3 gün)", f.streak.iloc[102] == 3 and f.streak.iloc[103] == 0 and f.streak.iloc[100] == 1)
chk("etiket = ertesi gün tavan (101 için 1, 102 için 0 değil: 103 tavan değil)", f.y.iloc[100] == 1 and f.y.iloc[101] == 1 and f.y.iloc[102] == 0)
df2 = df.copy(); df2.iloc[150:, :4] *= 1.7                      # t=120'den SONRAKİ fiyatları bozmak t=120 özelliklerini değiştirmemeli
f2 = M.stock_frame("S", df2, pd.Timestamp("2023-12-01"))
cols = [c for c in M.FEATS]
chk("özellikler geleceğe bakmaz (t sonrası fiyat değişse de t özelliği aynı)", np.allclose(f[cols].iloc[120].to_numpy(dtype=float), f2[cols].iloc[120].to_numpy(dtype=float), equal_nan=True))
chk("cnt20/cnt60 son tavanları sayar", f.cnt20.iloc[102] == 3 and f.cnt60.iloc[250] >= 1)

# --- lojistik, AUC, izotonik ---
rng = np.random.default_rng(2)
X = rng.normal(size=(6000, 3)); yy = (rng.random(6000) < 1 / (1 + np.exp(-(2 * X[:, 0] - 3)))).astype(float)
b = M.fit_logit(X, yy); p = M.predict(b, X)
chk("lojistik: sinyal özelliği öğrenilir (AUC > 0,8)", M.auc(yy, p) > 0.8 and b[1] > 1.0 and abs(b[2]) < 0.4)
iso = M.pav_calibration(p, yy)
cal = M.apply_iso(iso, np.linspace(0, 1, 200))
chk("izotonik düzeltme artan ve 0-1 aralığında", (np.diff(cal) >= -1e-12).all() and cal.min() >= 0 and cal.max() <= 1)
chk("kalibre olasılık ortalaması gerçek orana yakın", abs(float(M.apply_iso(iso, p).mean()) - float(yy.mean())) < 0.01)
chk("Wilson aralığı p'yi içerir", M.wilson(30, 100)[0] < 0.3 < M.wilson(30, 100)[1])

# --- gün-kümeli aralık, gün-içi AUC, iç içe kalibrasyon (yön/gün içi/tavan modelleri ortak yardımcıları) ---
rng = np.random.default_rng(4)
nd, per = 60, 50
dts = np.repeat(pd.bdate_range("2025-01-01", periods=nd).to_numpy(), per)
shock = np.repeat(rng.normal(0, 0.12, nd), per)                                          # günün ortak şoku: aynı gün satırları bağımsız değil
yb = (rng.random(nd * per) < np.clip(0.5 + shock, 0.02, 0.98)).astype(float)
ciw, cic = M.wilson(int(yb.sum()), len(yb)), M.cluster_ci(dts, yb)
chk("gün-kümeli aralık ortak günlük şokta Wilson'dan GENİŞ (bağımsızlık varsayımı aralığı daraltır)", (cic[1] - cic[0]) > 1.5 * (ciw[1] - ciw[0]) and cic[0] <= yb.mean() <= cic[1])
chk("gün-kümeli aralık deterministik (sabit tohum)", M.cluster_ci(dts, yb) == cic)
chk("gün sayısı < 5 ise Wilson'a düşer", M.cluster_ci(dts[:100], yb[:100]) == M.wilson(int(yb[:100].sum()), 100))
# gün-içi AUC: skor yalnız günler arası seviyeyi taşıyorsa (aynı gün tüm hisselere aynı skor) 0,5; gün içi sıralamayı taşıyorsa > 0,9
yi = (rng.random(nd * per) < 0.3).astype(float)
a_const, n_const = M.day_auc(dts, yi, shock)
a_rank, n_rank = M.day_auc(dts, yi, yi + rng.normal(0, 0.1, len(yi)))
chk("gün-içi AUC: yalnız günler arası sinyal 0,5 verir (günler arası zamanlama sayılmaz)", a_const is not None and abs(a_const - 0.5) < 1e-9 and n_const > 50)
chk("gün-içi AUC: gün içi sıralama sinyali yüksek AUC verir", a_rank > 0.95)
chk("gün-içi AUC: iki sınıfı da içermeyen gün atlanır; hiç gün yoksa None", M.day_auc(dts[:50], np.zeros(50), np.arange(50)) == (None, 0))
# iç içe kalibrasyon: düzeltme yalnız önceki bloklardan öğrenilir; ilk blok(lar) düşer; sızıntı boşluğu uygulanır
nb = 8; bl = np.repeat(np.arange(nb), 1000); dd = pd.Timestamp("2025-01-01") + pd.to_timedelta(bl * 40 + np.tile(np.arange(1000) // 25, nb), unit="D")
rawp = np.tile(np.linspace(0.05, 0.95, 1000), nb); yv = (rng.random(len(rawp)) < rawp * 0.5).astype(float)       # ham olasılık 2 kat fazla iddialı
O = pd.DataFrame({"raw": rawp, "yU": yv, "blk": bl, "date": dd})
N, nested = M.nested_cal(O, "yU", gap_days=9, min_n=2000, min_pos=50)
chk("iç içe kalibrasyon: ilk bloklar düşer, p eklenir", nested and "p" in N and N.blk.min() >= 2 and N.blk.max() == nb - 1)
chk("iç içe kalibrasyon: aşırı iddialı ham olasılık ortalamada düzelir (|p−y| ham'dan küçük)", abs(N.p.mean() - N.yU.mean()) < abs(N.raw.mean() - N.yU.mean()) / 3)
N0, nested0 = M.nested_cal(O.iloc[:1500], "yU", gap_days=9, min_n=2000, min_pos=50)
chk("iç içe kalibrasyon: yetersiz önceki veri varsa False döner ve 'p' eklenmez", (not nested0) and "p" not in N0)

# --- günlük: durum, seri, puanlama, idempotentlik, canlı karne ---
chk("streak_cnt: dünkü ve bugünkü tavan seri 2", D.streak_cnt([{"d": "a", "t": []}, {"d": "b", "t": ["X"]}, {"d": "c", "t": ["X"]}], "X") == (2, 2, 2))
chk("streak_cnt: arada kesinti seriyi sıfırlar", D.streak_cnt([{"d": "a", "t": ["X"]}, {"d": "b", "t": []}], "X") == (0, 1, 1))
mtf = {"days": [{"d": "2026-01-01", "r": [["A", 0, 0, 0, 10.0], ["B", 0, 0, 0, 10.0]]}, {"d": "2026-01-02", "r": [["A", 0, 0, 0, 11.0], ["B", 0, 0, 0, 10.2]]}]}
sd = D.seed_state(mtf)
chk("tohum: getiri >= %9,5 olan tavan sayılır", sd["days"] == [{"d": "2026-01-02", "t": ["A"]}] and sd["asof"] == "2026-01-02")
chk("is_tavan: günün zirvesinde kapanış şart", D.is_tavan({"close": 11, "hi": 11, "change": 10}) and not D.is_tavan({"close": 10.5, "hi": 11, "change": 10}) and not D.is_tavan({"close": 10.2, "hi": 10.2, "change": 5}))

MODEL = {"dataTo": "x", "model": {"feats": M.FEATS, "mu": [0.0] * len(M.FEATS), "sd": [1.0] * len(M.FEATS), "b": [-3.0, 0.8] + [0.0] * (len(M.FEATS) - 1), "iso": [[0.0, 0.0], [1.0, 1.0]]}}


def stock(n, close, chg, hi=None, vol=1e6, av30=1e6):
    return {"name": n, "description": n, "close": close, "change": chg, "hi": hi or close, "lo": close * 0.95, "volume": vol, "av30": av30, "h52": close * 1.2, "atr": close * 0.04, "pw": 1.0, "fbt": None}


with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    def write(day, prices, chgs):
        stocks = [stock(n, prices[n], chgs[n]) for n in prices]
        for s in stocks:
            if chgs[s["name"]] >= 9.5:
                s["hi"] = s["close"]
        (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
        hs = {n: {"closes": [prices[n]] * 5, "last": day} for n in prices}
        (site / "history.json").write_text(json.dumps({"index": {"last": day, "closes": [1, 2]}, "stocks": hs}), encoding="utf-8")
    names = {f"S{i}": 10.0 + i for i in range(20)}
    (root / "tavan_model.json").write_text(json.dumps(MODEL), encoding="utf-8")
    (root / "mtf_log.json").write_text(json.dumps({"days": []}), encoding="utf-8")
    write("2026-03-02", names, {n: (10.0 if n == "S3" else 0.5) for n in names})
    D.run(str(site), root=root)
    t1 = json.loads((root / "tavan_today.json").read_text(encoding="utf-8"))
    chk("ilk gün: aday listesi ve tavan kapatan tespit edilir", t1["asof"] == "2026-03-02" and t1["n"] == 20 and [x["n"] for x in t1["tavanToday"]] == ["S3"])
    chk("seri 1 olan hisse en üstte (model: seri katsayısı pozitif)", t1["rows"][0]["n"] == "S3" and t1["rows"][0]["streak"] == 1)
    mt = (root / "tavan_today.json").stat().st_mtime_ns
    D.run(str(site), root=root)
    chk("aynı gün ikinci çalışma idempotent (dosya değişmez)", (root / "tavan_today.json").stat().st_mtime_ns == mt)
    st = json.loads((root / "tavan_state.json").read_text(encoding="utf-8"))
    chk("durum: bir gün eklendi", len(st["days"]) == 1 and st["days"][0]["t"] == ["S3"])
    # ertesi gün: S3 tavan, S4 tavan değil; dünkü tahminler skorlanır
    names2 = {n: v for n, v in names.items()}
    write("2026-03-03", names2, {n: (10.0 if n == "S3" else 0.5) for n in names})
    D.run(str(site), root=root)
    lv = json.loads((root / "tavan_live.json").read_text(encoding="utf-8")); lv0 = lv
    d0 = lv["days"][0]
    res = {r[0]: r[2] for r in d0["res"]}
    chk("neden analizi için özellikli kayıt: sonraki-gün kaydı [ad,p,seri,ATR%,işlem,fiyat] + bağlam; sonuç [ad,p,tavan,getiri,seri,ATR,işlem]", len(lv0["days"][0]["p"][0]) == 6 and "ctx" in lv0["days"][0] and len(lv0["days"][0]["res"][0]) == 7 and lv0["days"][0]["res"][0][3] is not None and "mt" in lv0["days"][0]["ctx2"])
    chk("canlı karne: dünkü tahmin bugünkü gerçekle skorlandı (S3 tavan=1, diğerleri 0)", d0["next"] == "2026-03-03" and res["S3"] == 1 and res["S4"] == 0 and len(lv["days"]) == 2)
    t2 = json.loads((root / "tavan_today.json").read_text(encoding="utf-8"))
    chk("ikinci gün seri 2 ve dünkü olasılık raporlanır", t2["rows"][0]["n"] == "S3" and t2["rows"][0]["streak"] == 2 and t2["tavanToday"][0]["pPrev"] is not None)
    # seans içi: fiyatlar history ile uyuşmuyor -> atlanır
    live_prices = {n: v * 1.05 for n, v in names.items()}
    (site / "data.json").write_text(json.dumps({"stocks": [stock(n, live_prices[n], 5.0) for n in names]}), encoding="utf-8")
    t_before = (root / "tavan_today.json").read_text(encoding="utf-8")
    D.run(str(site), root=root)
    chk("seans içi veri (history ile uyuşmaz) hiçbir şeyi değiştirmez", (root / "tavan_today.json").read_text(encoding="utf-8") == t_before)

# --- tavan ÖNCESİ (tavan_onset.py + tavan_daily onset_*): eğitim/canlı özellik eşdeğerliği, sızıntı, çözümleme, idempotentlik ---
import tavan_onset as O

dfo = synth(n=420, seed=5)
dfo["volume"] = np.random.default_rng(6).uniform(1e5, 5e5, len(dfo))
dfo.loc[dfo.index[330], "volume"] = 2e6
fo = O.stock_frame("S", dfo)
chk("onset: etiket = sonraki 3 günde tavan (99: 1. gün, 97: 3. gün, 96: yok)", fo.y.iloc[99] == 1 and fo.y.iloc[96] == 0 and fo.firstday.iloc[99] == 1 and fo.firstday.iloc[97] == 3)
chk("onset: quiet = son 5 günde tavan yok", bool(fo.quiet.iloc[99]) and not bool(fo.quiet.iloc[103]) and bool(fo.quiet.iloc[108]))
dfo2 = dfo.copy(); dfo2.iloc[300:, :4] *= 1.9
fo2 = O.stock_frame("S", dfo2)
chk("onset: özellikler geleceğe bakmaz", np.allclose(fo[O.FEATS[:-2]].iloc[280].to_numpy(dtype=float), fo2[O.FEATS[:-2]].iloc[280].to_numpy(dtype=float), equal_nan=True))
# canlı özellik = eğitim özelliği (aynı tanım iki yerde): t=380 günü için data.json/history/state alanlarını df'ten türet
t = 380
c, h, l, v = (dfo[x].astype(float) for x in ("close", "high", "low", "volume"))
pc_ = c.shift(); tr_ = pd.concat([h - l, (h - pc_).abs(), (l - pc_).abs()], axis=1).max(axis=1)
tavflag = ((c / c.shift() - 1 >= 0.095) & (c >= h * 0.999)).astype(int).to_numpy()
live_s = {"name": "S", "close": c.iloc[t], "hi": h.iloc[t], "lo": l.iloc[t], "volume": v.iloc[t], "av30": v.iloc[t - 29:t + 1].mean(), "h52": h.iloc[t - 249:t + 1].max(), "atr": tr_.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().iloc[t],
          "change": (c.iloc[t] / c.iloc[t - 1] - 1) * 100, "pw": (c.iloc[t] / c.iloc[t - 5] - 1) * 100, "p1m": (c.iloc[t] / c.iloc[t - 20] - 1) * 100, "h1m": h.iloc[t - 19:t + 1].max(),
          "sma20": c.iloc[t - 19:t + 1].mean(), "sma50": c.iloc[t - 49:t + 1].mean()}
days_o = [{"d": str(i), "t": ["S"] if tavflag[i] else []} for i in range(t - 59, t + 1)]
lf = D.onset_features(live_s, days_o, {"closes": c.iloc[t - 10:t + 1].tolist()}, 0, 0.0, 60)
tf = fo.iloc[t]
bad = [k for k in O.FEATS if k not in ("mkt_tav_l", "mkt_ret") and abs(lf[k] - float(tf[k])) > 1e-6 * max(1, abs(float(tf[k])))]
chk("onset: canlı özellikler eğitim özellikleriyle birebir (" + ",".join(bad) + ")", not bad)
# çözümleme
live_o = {"days": [{"d": "d0", "p": [["A", 0.3, 10.0], ["B", 0.2, 20.0], ["C", 0.1, 5.0]]}]}
sdays = [{"d": "d0", "t": []}, {"d": "d1", "t": []}, {"d": "d2", "t": ["B"]}]
D.onset_resolve(live_o, sdays, [{"name": "A", "close": 11.0}])
chk("onset: 3 gün dolmadan sonuçlanmaz", "res" not in live_o["days"][0])
sdays.append({"d": "d3", "t": ["A", "B"]})
D.onset_resolve(live_o, sdays, [{"name": "A", "close": 11.0}, {"name": "B", "close": 24.0}])
r_o = {r[0]: (r[2], r[3]) for r in live_o["days"][0]["res"]}
chk("onset: ilk tavan günü ve 3g getiri (A: 3. gün tavan +10%, B: 2. gün tavan +20%, C: yok, kapanış verisi yok)", r_o["A"] == (3, 10.0) and r_o["B"] == (2, 20.0) and r_o["C"][0] == 0 and r_o["C"][1] is None)
# günlük akış: onset modeli sonradan gelirse aynı gün yalnız onset çalışır; sonra idempotent
ONS = {"dataTo": "x", "model": {"feats": O.FEATS, "mu": [0.0] * len(O.FEATS), "sd": [1.0] * len(O.FEATS), "b": [-3.0, 0.5] + [0.0] * (len(O.FEATS) - 1), "iso": [[0.0, 0.0], [1.0, 1.0]], "sinceCap": 60}}
with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    names = {f"S{i}": 10.0 + i for i in range(12)}
    def write2(day, chg_by):
        stocks = []
        for n, px in names.items():
            s = stock(n, px, chg_by.get(n, 0.5)); s.update({"h1m": px * 1.1, "sma20": px * 0.98, "sma50": px * 0.95, "p1m": 3.0})
            if chg_by.get(n, 0.5) >= 9.5: s["hi"] = px
            stocks.append(s)
        (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
        (site / "history.json").write_text(json.dumps({"index": {"last": day, "closes": [1, 2]}, "stocks": {n: {"closes": [p] * 15, "last": day} for n, p in names.items()}}), encoding="utf-8")
    (root / "tavan_model.json").write_text(json.dumps(MODEL), encoding="utf-8"); (root / "mtf_log.json").write_text(json.dumps({"days": []}), encoding="utf-8")
    write2("2026-04-01", {"S3": 10.0})
    D.run(str(site), root=root)
    chk("onset modeli yokken onset dosyası üretilmez", not (root / "tavan_onset_today.json").exists())
    (root / "tavan_onset.json").write_text(json.dumps(ONS), encoding="utf-8")
    D.run(str(site), root=root)                               # aynı gün: ana bölüm yapılmış, onset eklenir
    o1 = json.loads((root / "tavan_onset_today.json").read_text(encoding="utf-8"))
    chk("onset: sıra alanı 1..n ve ham olasılıkla azalan", [r["rk"] for r in o1["rows"]] == list(range(1, o1["n"] + 1)) and all(a["praw"] >= b["praw"] - 1e-9 for a, b in zip(o1["rows"], o1["rows"][1:])))
    chk("onset: tavan olan hisse evrende yok (son 5 günde tavan), diğerleri puanlanır", o1["asof"] == "2026-04-01" and o1["n"] == 11 and all(r["n"] != "S3" for r in o1["rows"]))
    chk("onset: ana tavan dosyası aynı gün çalışmada bozulmadı", json.loads((root / "tavan_today.json").read_text(encoding="utf-8"))["tavanToday"][0]["n"] == "S3")
    mt = (root / "tavan_onset_today.json").stat().st_mtime_ns
    D.run(str(site), root=root)
    chk("onset: ikinci çalışma idempotent", (root / "tavan_onset_today.json").stat().st_mtime_ns == mt)
    ol = json.loads((root / "tavan_onset_live.json").read_text(encoding="utf-8"))
    chk("onset: canlı kayıt bir gün", len(ol["days"]) == 1 and len(ol["days"][0]["p"]) == 11)
    chk("onset: canlı kayıtta gösterilen p de (pc) yazılır", set(ol["days"][0]["pc"]) == {x[0] for x in ol["days"][0]["p"]})
    # olay dosyası satırlara işlenir
    (root / "tavan_olay_today.json").write_text(json.dumps({"asof": "2026-04-02", "covered": 150, "ev": {"S5": [{"id": "bedelsiz", "dir": 1, "kap": True, "t": "x"}]}}), encoding="utf-8")
    write2("2026-04-02", {"S3": 10.0})
    D.run(str(site), root=root)
    o2 = json.loads((root / "tavan_onset_today.json").read_text(encoding="utf-8"))
    chk("onset: KAP olayı satıra işlenir (S5 bedelsiz)", next(r for r in o2["rows"] if r["n"] == "S5").get("ev") == ["bedelsiz"])

# --- aşırı değer ekstrapolasyonu: eğitim aralığına kırpma ve eğitim evreni (≥ minTl) sınırı (canlıda olasılıkları şişiren hata: ATR %43 / 2 mn TL hisseler) ---
LO = [-9.0] * len(O.FEATS); HI = [9.0] * len(O.FEATS)
fi = {k: i for i, k in enumerate(O.FEATS)}; LO[fi["atrp"]] = 0.5; HI[fi["atrp"]] = 2.4         # log ATR% 2,4 ≈ %11 (eğitim p99,5)
ONSC = {"dataTo": "x", "model": {"feats": O.FEATS, "mu": [0.0] * len(O.FEATS), "sd": [1.0] * len(O.FEATS), "b": [-3.0, 1.0] + [0.0] * (len(O.FEATS) - 1), "iso": [[0.0, 0.0], [1.0, 1.0]], "sinceCap": 60, "lo": LO, "hi": HI, "minTl": 5e6}}
def cs(name, close, atr, av30):
    s = stock(name, close, 0.5, vol=av30, av30=av30); s.update({"atr": atr, "h1m": close * 1.1, "sma20": close * 0.98, "sma50": close * 0.95, "p1m": 3.0}); return s
stk = [cs("NORM", 20.0, 20.0 * 0.04, 1e6), cs("ASIRI", 20.0, 20.0 * 0.45, 1e6), cs("ILLIKIT", 20.0, 20.0 * 0.05, 1e5)]
hist_ = {"stocks": {}}
rows_c = {r["n"]: r for r in D.onset_score(stk, [{"d": "d", "t": []}] * 10, hist_, ONSC, 0)}
rows_nc = {r["n"]: r for r in D.onset_score(stk, [{"d": "d", "t": []}] * 10, hist_, {**ONSC, "model": {k: v for k, v in ONSC["model"].items() if k not in ("lo", "hi", "minTl")}}, 0)}
chk("kırpma: ATR %45'lik hissenin olasılığı eğitim aralığı sınırındakiyle aynı (şişmez)", abs(rows_c["ASIRI"]["praw"] - 1 / (1 + np.exp(3.0 - 1.0 * 2.4))) < 1e-3 and rows_nc["ASIRI"]["praw"] > rows_c["ASIRI"]["praw"] + 0.05)
chk("evren sınırı: ortalama işlem < 5 mn TL olan hisse puanlanmaz (eğitim evreni dışı)", "ILLIKIT" not in rows_c and "ILLIKIT" in rows_nc and "NORM" in rows_c)

# --- depodaki gerçek model dosyası (varsa) şema ve makullük ---
op = ROOT / "tavan_onset.json"
if op.exists():
    mo = json.loads(op.read_text(encoding="utf-8"))
    chk("gerçek onset modeli: şema tutarlı", len(mo["model"]["b"]) == len(mo["model"]["feats"]) + 1 and mo["model"]["feats"] == O.FEATS and len(mo["model"]["iso"]) >= 10)
    chk("gerçek onset modeli: örneklem dışı AUC > 0,65 ve tabandan iyi Brier", mo["wf"]["auc"] > 0.65 and mo["wf"].get("brierSkillCal", mo["wf"]["brierSkill"]) > 0)
    chk("gerçek onset modeli: bantlarda kalibrasyon makul (n>=1000 bantlarda fark < 6 puan; küçük bantlar gürültüdür)", all(abs(b["pred"] - b["real"]) < 0.06 for b in mo["bands"] if b["n"] >= 1000))
mp = ROOT / "tavan_model.json"
if mp.exists():
    m = json.loads(mp.read_text(encoding="utf-8"))
    chk("gerçek model: şema (feats/mu/sd/b/iso) tutarlı", len(m["model"]["b"]) == len(m["model"]["feats"]) + 1 and len(m["model"]["mu"]) == len(m["model"]["feats"]) and len(m["model"]["iso"]) >= 10)
    chk("gerçek model: örneklem dışı AUC > 0,7 ve tabandan iyi Brier", m["wf"]["auc"] > 0.7 and m["wf"]["brierSkillCal"] > 0)
    chk("gerçek model: bantlarda kalibrasyon makul (tahmin-gerçek farkı < 8 puan)", all(abs(b["pred"] - b["real"]) < 0.08 for b in m["bands"]))

# --- canlı kalibrasyon düzeltmesi (öğrenme döngüsü) ---
few = {"days": [{"res": [["A", 0.3, 0]] * 10}]}
chk("canlı düzeltme: <30 çözülmüş kayıtta faktör 1 (veri azken dokunma)", D.live_factor(few)[0] == 1.0)
over = {"days": [{"res": [["A", 0.4, 0]] * 9 + [["B", 0.4, 1]]} for _ in range(10)]}       # 10 gün; toplam beklenen 40, gerçek 10 -> iddialı model (kayıt biçimi: [ad, p, tavan])
chk("canlı düzeltme: sürekli iddialı model küçültülür (faktör < 1, alt sınır 0,4)", 0.4 <= D.live_factor(over)[0] < 0.6)
under = {"days": [{"res": [["A", 0.1, 1]] * 6 + [["B", 0.1, 0]] * 4} for _ in range(10)]}      # 10 gün; beklenen 10, gerçek 60 -> çekingen
chk("canlı düzeltme: üst sınır 1,2 (aşırı büyütme yok)", D.live_factor(under)[0] == 1.2)
oh = lambda t: 1 if t[2] > 0 else 0                                             # tavan öncesi: res = [ad, p, ilk tavan günü (0=yok)]
one_day = {"days": [{"res": [["A", 0.3, 0]] * 90 + [["B", 0.3, 2]] * 10}]}      # tek günlük küme: beklenen 30, gerçek 10
chk("canlı düzeltme (tavan öncesi): tek gün yetmez, faktör 1 (piyasa hareketine aşırı uyum yok)", D.live_factor(one_day, oh)[0] == 1.0)
three = {"days": [{"res": [["A", 0.3, 0]] * 30 + [["B", 0.3, 2]] * 3} for _ in range(3)]}
ten = {"days": three["days"] * 4}                                               # 12 bağımsız gün: tam ağırlık
chk("canlı düzeltme (tavan öncesi): 12 bağımsız gün sonra küçültülür", D.live_factor(ten, oh)[0] < 0.6)
f3, f12 = D.live_factor(three, oh)[0], D.live_factor(ten, oh)[0]
chk("canlı düzeltme: az günde faktör 1'e doğru küçülür (w = gün/10): 3 gün -> 1 + 0,3 (f - 1)", abs(f3 - (1 + 0.3 * ((9 + 8) / (29.7 + 8) - 1))) < 0.002 and f12 < f3 < 1.0)
chk("canlı düzeltme (tavan): tek ya da iki gün yetmez (en az 3 gün), faktör 1", D.live_factor({"days": over["days"][:1]})[0] == 1.0 and D.live_factor({"days": over["days"][:2]})[0] == 1.0)
chk("canlı düzeltme (tavan): 3 günde faktör 1 ile tam düzeltme arasında; aralık [0,4-1,2] korunur", 0.4 < D.live_factor({"days": over["days"][:3]})[0] < 1.0 and all(0.4 <= D.live_factor(x)[0] <= 1.2 for x in (over, under)))

# --- dilime göre canlı kalibrasyon eğrisi ---
chk("dilimli düzeltme: <30 kayıtta eğri yok (veri azken dokunma)", D.live_curve(few)[0] is None)
mix = {"days": [{"res": [["A", 0.15, 0]] * 19 + [["A", 0.15, 1]] + [["B", 0.55, 1]] * 6 + [["B", 0.55, 0]] * 4} for _ in range(10)]}
cv, cb = D.live_curve(mix)
chk("dilimli düzeltme: eğri üretilir", cv is not None and len(cv) >= 2)
chk("dilimli düzeltme: eğri tekdüze (sıralama bozulmaz)", all(b[1] >= a[1] - 1e-9 for a, b in zip(cv, cv[1:])) and all(D.apply_cal(a / 100, cv) <= D.apply_cal((a + 1) / 100, cv) + 1e-9 for a in range(1, 98)))
chk("dilimli düzeltme: aşırı iddialı düşük dilim güçlü küçülür, isabetli yüksek dilim az küçülür", D.apply_cal(0.15, cv) / 0.15 < 0.5 and D.apply_cal(0.55, cv) / 0.55 > 0.85)
chk("dilimli düzeltme: tek çarpandan farklı (dilim bilgisi kullanılıyor)", abs(D.apply_cal(0.15, cv) - 0.15 * D.live_factor(mix)[0]) > 0.02)
chk("dilimli düzeltme: sayı verilince eski davranış (p x faktör)", abs(D.apply_cal(0.3, 0.5) - 0.15) < 1e-12)
chk("dilimli düzeltme: sonuç [0, 1] aralığında", all(0 <= D.apply_cal(x / 100, cv) <= 1 for x in range(0, 101)))
under2 = {"days": [{"res": [["A", 0.15, 1]] * 12 + [["A", 0.15, 0]] * 8} for _ in range(10)]}
cu, _ = D.live_curve(under2)
chk("dilimli düzeltme: çekingen dilim en fazla %20 büyür (üst sınır)", D.apply_cal(0.15, cu) <= 0.15 * 1.2 + 1e-9)
three2 = {"days": [{"res": [["A", 0.3, 0]] * 30 + [["B", 0.3, 2]] * 3} for _ in range(3)]}
mix2 = {"days": mix["days"][:2]}
chk("dilimli düzeltme: 3 günden azsa eğri yok; 10 günden azsa eğri 1'e doğru küçültülür", D.live_curve(mix2)[0] is None and (lambda c3, c10: D.apply_cal(0.15, c3) / 0.15 > D.apply_cal(0.15, c10) / 0.15)(D.live_curve({"days": mix["days"][:3]})[0], cv))
chk("dilimli düzeltme (tavan öncesi): tek gün yetmez, eğri yok", D.live_curve(one_day, oh)[0] is None and D.live_curve(three2, oh)[0] is not None)

# --- tek küçültme: dilim düzeltmesi genel faktörün KÜÇÜLTÜLMEMİŞ halini önsel alır, küçültme (w = gün/10) bir kez uygulanır ---
sh = {"days": [{"res": [["A", 0.15, 0]] * 5 + [["B", 0.55, 1]] * 12 + [["B", 0.55, 0]] * 13} for _ in range(3)]}      # 3 gün (w = 0,3); 0,10-0,20 diliminde 15 kayıt (alt sınır), hiç isabet yok
fg_raw, _ = D.raw_factor(sh)
y_raw = (0 + D.CAL_BIN_PRIOR * fg_raw * 0.15) / (15 + D.CAL_BIN_PRIOR)
exp1 = 0.15 * (1 + 0.3 * (y_raw / 0.15 - 1))
cv1, _ = D.live_curve(sh)
fg_shr = D.live_factor(sh)[0]
y_old = (D.CAL_BIN_PRIOR * fg_shr * 0.15) / (15 + D.CAL_BIN_PRIOR); exp_old = 0.15 * (1 + 0.3 * (y_old / 0.15 - 1))
chk("tek küçültme: dilim düzeltmesi = x (1 + w (y_ham/x - 1)); eski çift küçültmeden farklı", abs(D.apply_cal(0.15, cv1) - exp1) < 2e-4 and abs(exp1 - exp_old) > 1e-3)
chk("raw_factor: veri yetersizse None, yeterliyse küçültülmemiş faktör", D.raw_factor(few)[0] is None and D.raw_factor(over)[0] is not None and abs(D.raw_factor(over)[0] - D.live_factor(over)[0]) < 1e-3)

# --- cnt60 açığı: durum 60 günden kısaysa önbellekten (eğitim tavan tanımı) geriye dönük tamamlanır ---
import pickle
idx_w = pd.bdate_range("2026-01-05", periods=100)
def wide_df(jumps):
    c = np.full(100, 10.0)
    for i in jumps:
        c[i:] = c[i:] * 1.10                      # i. gün %10 yükseliş; high = close -> tavan
    return pd.DataFrame({"open": c, "high": c, "low": c * 0.99, "close": c, "volume": 1e6}, index=idx_w)
wide = {"S1": wide_df([45]), "S2": wide_df([20, 58]), "S3": wide_df([55, 70]), "XU100": wide_df([50])}
cur_days = [{"d": str(idx_w[i])[:10], "t": ["S3"] if i == 70 else []} for i in range(60, 100)]       # mevcut durum: son 40 gün (kasıtlı olarak S3'ün 70'teki tavanı içerir)
with tempfile.TemporaryDirectory() as td:
    root = Path(td); (root / "cache").mkdir()
    st_a = {"asof": cur_days[-1]["d"], "days": [dict(x) for x in cur_days]}
    chk("durum tamamlama: önbellek yoksa sessizce atlanır (durum değişmez)", D.fill_state(st_a, root) == 0 and st_a["days"] == cur_days)
    (root / "cache" / "ohlcv_wide.pkl").write_bytes(pickle.dumps(wide))
    n_add = D.fill_state(st_a, root)
    got = {x["d"]: x["t"] for x in st_a["days"]}
    chk("durum tamamlama: 40 → 60 gün, yalnız eksik (önceki) günler eklenir", n_add == 20 and len(st_a["days"]) == 60 and st_a["days"][-40:] == cur_days and st_a["days"][0]["d"] == str(idx_w[40])[:10])
    chk("durum tamamlama: eğitimle aynı tanım (S1 45, S2 58, S3 55 tavan; 20 pencere dışı; XU endeksi yok sayılır)", got[str(idx_w[45])[:10]] == ["S1"] and got[str(idx_w[58])[:10]] == ["S2"] and got[str(idx_w[55])[:10]] == ["S3"] and sum(len(x["t"]) for x in st_a["days"][:20]) == 3)
    chk("durum tamamlama: cnt60 artık tam pencereyi sayar (S3: 55 ve 70 -> 2)", D.streak_cnt(st_a["days"], "S3")[2] == 2 and D.streak_cnt(cur_days, "S3")[2] == 1)
    chk("durum tamamlama: 60 güne ulaşmışsa tekrar dokunmaz", D.fill_state(st_a, root) == 0)
    st_b = {"asof": cur_days[-1]["d"], "days": [dict(x) for x in cur_days]}
    short = {k: v.iloc[:30] for k, v in wide.items()}
    (root / "cache" / "ohlcv_wide.pkl").write_bytes(pickle.dumps(short))
    chk("durum tamamlama: önbellek durumun ilk gününü kapsamıyorsa atlanır (arada boşluk bırakılmaz)", D.fill_state(st_b, root) == 0 and st_b["days"] == cur_days)
    # yükleme önceliği: genişletilmiş evren yalnız genis=True ile ve varsa; yoksa/başka çağıranlar için eski sıra
    old_here = M.HERE
    try:
        M.HERE = root
        (root / "cache" / "ohlcv_wide.pkl").write_bytes(pickle.dumps({"A": wide["S1"], "B": wide["S2"]}))
        d0, s0 = M.load(genis=True)
        (root / "cache" / "ohlcv_genis.pkl").write_bytes(pickle.dumps({"A": wide["S1"], "B": wide["S2"], "C": wide["S3"]}))
        d1, s1 = M.load(genis=True); d2, s2 = M.load()
    finally:
        M.HERE = old_here
    chk("tavan_model.load: genişletilmiş evren yoksa eski önbelleğe düşer", s0 == "ohlcv_wide.pkl" and set(d0) == {"A", "B"})
    chk("tavan_model.load: genis=True ve ohlcv_genis.pkl varsa onu okur; varsayılan çağrı (yön/gün içi/tavan öncesi) etkilenmez", s1 == "ohlcv_genis.pkl" and set(d1) == {"A", "B", "C"} and s2 == "ohlcv_wide.pkl" and set(d2) == {"A", "B"})
    (root / "cache" / "ohlcv_genis.pkl").unlink()
    # onarım: iç boşluk (eksik gün) + hatalı tohum günü + önbellekte olmayan hissenin kaydı + önbellek sonrası canlı gün
    (root / "cache" / "ohlcv_wide.pkl").write_bytes(pickle.dumps({k: v.iloc[:90] for k, v in wide.items()}))
    full60 = [{"d": str(idx_w[i])[:10], "t": []} for i in range(30, 90)]
    full60 = [x for x in full60 if x["d"] != str(idx_w[55])[:10]]                       # iç boşluk: 55. gün durumda yok (S3'ün tavanı kaçmış)
    full60[full60.index(next(x for x in full60 if x["d"] == str(idx_w[45])[:10]))]["t"] = ["S1", "YOK1"]   # S1 doğru; YOK1 önbellekte olmayan hisse: korunmalı
    full60[full60.index(next(x for x in full60 if x["d"] == str(idx_w[50])[:10]))]["t"] = ["S2"]            # hatalı tohum: S2 50'de tavan yapmadı
    live_after = [{"d": str(idx_w[95])[:10], "t": ["CANLI"]}]
    st_r = {"asof": live_after[0]["d"], "days": full60 + live_after}
    n_fix = D.repair_state(st_r, root)
    gr = {x["d"]: x["t"] for x in st_r["days"]}
    chk("durum onarımı: iç boşluk dolar (S3 55), hatalı tohum silinir (S2 50), önbellekte olmayan hisse korunur (YOK1)", n_fix >= 2 and gr[str(idx_w[55])[:10]] == ["S3"] and gr[str(idx_w[50])[:10]] == [] and gr[str(idx_w[45])[:10]] == ["S1", "YOK1"])
    chk("durum onarımı: önbellek sonrası canlı gün aynen kalır, pencere ≤ 60 gün ve artan sıralı", gr[str(idx_w[95])[:10]] == ["CANLI"] and len(st_r["days"]) <= 60 and [x["d"] for x in st_r["days"]] == sorted(x["d"] for x in st_r["days"]))
    chk("durum onarımı: idempotent (ikinci çağrı değişiklik yapmaz)", D.repair_state(st_r, root) == 0)
    chk("durum onarımı: önbellek yoksa atlanır", D.repair_state({"days": [{"d": "2026-01-05", "t": []}]}, root / "yok") == 0)
    # run(): önbellekten tamamlanan durum günlüğü yazılır, cnt60 hesaba girer
    (root / "cache" / "ohlcv_wide.pkl").write_bytes(pickle.dumps(wide))
    site2 = root / "site"; site2.mkdir()
    (root / "tavan_model.json").write_text(json.dumps(MODEL), encoding="utf-8"); (root / "mtf_log.json").write_text(json.dumps({"days": []}), encoding="utf-8")
    (root / "tavan_state.json").write_text(json.dumps({"asof": cur_days[-1]["d"], "days": cur_days, "seed": "x"}), encoding="utf-8")
    nm = {f"S{i}": 10.0 + i for i in range(12)}
    (site2 / "data.json").write_text(json.dumps({"stocks": [stock(n, p_, 0.5) for n, p_ in nm.items()]}), encoding="utf-8")
    last_d = str(idx_w[-1] + pd.Timedelta(days=3))[:10]
    (site2 / "history.json").write_text(json.dumps({"index": {"last": last_d, "closes": [1, 2]}, "stocks": {n: {"closes": [p_] * 5, "last": last_d} for n, p_ in nm.items()}}), encoding="utf-8")
    D.run(str(site2), root=root)
    st_r = json.loads((root / "tavan_state.json").read_text(encoding="utf-8"))
    chk("run: tavan_state.json 60 güne tamamlandı ve yeni gün eklendi, tamamlama/onarım işareti var", len(st_r["days"]) == 60 and st_r["days"][-1]["d"] == last_d and (st_r.get("backfill", {}).get("n") == 19 or st_r.get("repair", {}).get("changed") == 19))
    lv_r = json.loads((root / "tavan_live.json").read_text(encoding="utf-8"))
    chk("canlı kayıt: gösterilen (düzeltilmiş) p gün başına 'pc' olarak da yazılır (model_kapisi kalibre oran)", set(lv_r["days"][-1]["pc"]) == {x[0] for x in lv_r["days"][-1]["p"]} and all(0 <= v <= 1 for v in lv_r["days"][-1]["pc"].values()))
# --- çok günlük ufuk için kayan blok bootstrap (yön modeli, H=5) ---
rng = np.random.default_rng(21)
nd5, per5 = 120, 30
d5 = np.repeat(pd.bdate_range("2025-01-01", periods=nd5).to_numpy(), per5)
ar = np.zeros(nd5)
for i in range(1, nd5):
    ar[i] = 0.9 * ar[i - 1] + rng.normal(0, 0.03)                                          # günlük oran serisel bağımlı (örtüşen 5g pencerelerin doğası)
y5 = (rng.random(nd5 * per5) < np.clip(0.5 + np.repeat(ar, per5), 0.02, 0.98)).astype(float)
c1, c5 = M.cluster_ci(d5, y5), M.cluster_ci(d5, y5, block=5)
chk("blok bootstrap: serisel bağımlı günlerde 5 günlük blok aralığı gün-bloğundan GENİŞ", (c5[1] - c5[0]) > 1.2 * (c1[1] - c1[0]) and c5[0] <= y5.mean() <= c5[1])
chk("blok bootstrap: deterministik; block=1 eski davranışla aynı; gün < 3·blok ise tek günlük yönteme düşer", M.cluster_ci(d5, y5, block=5) == c5 and M.cluster_ci(d5, y5, block=1) == c1 and M.cluster_ci(d5[:10 * per5], y5[:10 * per5], block=5) == M.cluster_ci(d5[:10 * per5], y5[:10 * per5]))

# --- GÖLGE p2: tavan durumuna göre ayrı izotonik kalibrasyon (iç içe, sızıntısız) ---
rng = np.random.default_rng(31)
nb, per = 6, 4000
blk = np.repeat(np.arange(nb), per)
dts = pd.Timestamp("2024-01-01") + pd.to_timedelta(blk * 40 + np.tile(np.arange(per) // 100, nb), unit="D")
streak = (rng.random(nb * per) < 0.15).astype(int)
rawp = np.clip(rng.beta(2, 8, nb * per) + 0.15 * streak, 0.01, 0.95)
yv = (rng.random(nb * per) < np.where(streak > 0, rawp, rawp * 0.4)).astype(float)       # tavan kapatmışlarda ham p doğru, kapatmamışlarda 2,5 kat şişik
OS = pd.DataFrame({"raw": rawp, "y": yv, "blk": blk, "date": dts, "streak": streak})
N2 = M.nested_p2(OS, "y", min_n=3000, min_pos=30)
chk("p2: iç içe üretilir, ilk blok düşer, p ve p2 [0,1]", N2 is not None and {"p", "p2"} <= set(N2.columns) and N2.blk.min() == 1 and N2.p2.between(0, 1).all())
b1, b2 = float(np.mean((N2.p - N2.y) ** 2)), float(np.mean((N2.p2 - N2.y) ** 2))
chk("p2: durum-ayrı kalibrasyon Brier'i düşürür (karışık tek eşleme < ayrı eşleme)", b2 < b1)
ng = N2[N2.streak == 0]
chk("p2: tavan kapatmamışlarda (şişik grup) tek eşlemeden küçük ve gerçeğe yakın", abs(ng.p2.mean() - ng.y.mean()) < abs(ng.p.mean() - ng.y.mean()))
mid = 3; cur = OS[OS.blk == mid]; prev = OS[OS.blk < mid]; it, idg = M.split_iso(prev, "y")
chk("p2: blok için eşleme YALNIZ önceki bloklardan (gelecek bloklar kullanılmaz)", np.allclose(N2[N2.blk == mid].p2.to_numpy(), M.apply_split(it, idg, cur.raw.to_numpy(), cur.streak.to_numpy() > 0)))
tiny = OS[(OS.blk < 2) & ((OS.streak == 0) | (np.arange(len(OS)) % 400 == 0))]
it2, idg2 = M.split_iso(tiny.assign(streak=np.where(tiny.streak > 0, 1, 0)), "y")
glob2 = M.pav_calibration(tiny.raw.to_numpy(), tiny.y.to_numpy())
chk("p2: grup çok küçükse (tavan grubu) genel eşlemeye düşer", it2 == glob2 and idg2 != glob2)
chk("p2: apply_split durum grubuna göre doğru eşlemeyi seçer", np.allclose(M.apply_split([[0, 0.2], [1, 0.2]], [[0, 0.7], [1, 0.7]], [0.3, 0.3], [True, False]), [0.2, 0.7]))

# --- tavan_daily: p2 (gölge) ve evren dışı bayrağı; gösterilen p DEĞİŞMEZ ---
MODEL2 = {**MODEL, "evren": [f"S{i}" for i in range(10)], "model": {**MODEL["model"], "isoTavan": [[0.0, 0.0], [1.0, 0.5]], "isoDegil": [[0.0, 0.0], [1.0, 0.1]]}}
stk2 = [stock(f"S{i}", 10.0 + i, 10.0 if i == 3 else 0.5) for i in range(20)]
for s_ in stk2:
    if s_["change"] >= 9.5: s_["hi"] = s_["close"]
days2 = [{"d": "2026-03-02", "t": ["S3"]}]
r_a, r_b = D.score(stk2, days2, MODEL, 1e9, 1.0), D.score(stk2, days2, MODEL2, 1e9, 1.0)
ra, rb = {r["n"]: r for r in r_a}, {r["n"]: r for r in r_b}
chk("gölge: gösterilen p ve sıralama p2/evren alanlarından etkilenmez", all(ra[n]["p"] == rb[n]["p"] for n in ra) and [r["n"] for r in r_a] == [r["n"] for r in r_b])
chk("gölge: eski model dosyasında p2 ve dis yok (şema bozulmaz)", all("p2" not in r and "dis" not in r for r in r_a))
praw3 = rb["S3"]["praw"]
chk("gölge: p2 durum grubuna göre (tavan kapatmış S3 → isoTavan; diğeri isoDegil)", abs(rb["S3"]["p2"] - round(praw3 * 0.5, 4)) < 1e-4 and abs(rb["S4"]["p2"] - round(rb["S4"]["praw"] * 0.1, 4)) < 1e-4)
chk("evren: eğitim listesinde olmayan hisseler 'dis': 1, içindekilere alan konmaz", all(rb[f"S{i}"].get("dis") == 1 for i in range(10, 20)) and all("dis" not in rb[f"S{i}"] for i in range(10)))
rs_a = [r["n"] for r in D.score(stk2, days2, MODEL, 1e9, 1.0)]
chk("sıralama deterministik: eşit p/praw'da ada göre", rs_a == sorted(rs_a, key=lambda n: (-ra[n]["p"], -ra[n]["praw"], n)))
with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    (root / "tavan_model.json").write_text(json.dumps(MODEL2), encoding="utf-8"); (root / "mtf_log.json").write_text(json.dumps({"days": []}), encoding="utf-8")
    (site / "data.json").write_text(json.dumps({"stocks": stk2}), encoding="utf-8")
    (site / "history.json").write_text(json.dumps({"index": {"last": "2026-03-02", "closes": [1, 2]}, "stocks": {s_["name"]: {"closes": [s_["close"]] * 5, "last": "2026-03-02"} for s_ in stk2}}), encoding="utf-8")
    D.run(str(site), root=root)
    rec = json.loads((root / "tavan_live.json").read_text(encoding="utf-8"))["days"][-1]
    chk("canlı kayıt: gün başına p2 (gölge) ve dis (evren dışı adaylar) yazılır; pc/p alanları korunur", set(rec["p2"]) == {x[0] for x in rec["p"]} and set(rec["dis"]) == {f"S{i}" for i in range(10, 20)} and set(rec["pc"]) == set(rec["p2"]) and len(rec["p"][0]) == 6)
    td_ = json.loads((root / "tavan_today.json").read_text(encoding="utf-8"))
    chk("tavan_today satırlarında p2 ve dis var", all("p2" in r for r in td_["rows"]) and sum(1 for r in td_["rows"] if r.get("dis")) == 10)

sys.exit(0 if ok else 1)
