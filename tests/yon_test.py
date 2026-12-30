"""yon_model.py + yon_daily.py: gelecek sızıntısı, eğitim/canlı özellik eşdeğerliği, sıra (rank) eşdeğerliği, çözümleme, idempotentlik, seans içi kapı (sentetik). run_tests.py çağırır."""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import tavan_model as T
import yon_daily as D
import yon_model as M

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


def synth(n=420, seed=1):
    rng = np.random.default_rng(seed)
    c = 20 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    h = c * (1 + rng.uniform(0, 0.02, n)); l = c * (1 - rng.uniform(0, 0.02, n)); o = c * (1 + rng.normal(0, 0.005, n))
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"open": o, "high": np.maximum(h, np.maximum(o, c)), "low": np.minimum(l, np.minimum(o, c)), "close": c, "volume": rng.uniform(2e6, 5e6, n)}, index=idx)


df = synth()
f = M.stock_frame("S", df)
df2 = df.copy(); df2.iloc[320:, :4] *= 1.8
f2 = M.stock_frame("S", df2)
cols = M.RANKED
chk("yon: özellikler geleceğe bakmaz", np.allclose(f[cols].iloc[300].to_numpy(dtype=float), f2[cols].iloc[300].to_numpy(dtype=float), equal_nan=True))
chk("yon: etiket 5 gün sonrasını kullanır (fwd[t] = c[t+5]/c[t]-1)", abs(f.fwd.iloc[300] - (df.close.iloc[305] / df.close.iloc[300] - 1) * 100) < 1e-9 and np.isnan(f.fwd.iloc[-1]))

# canlı özellik = eğitim özelliği (aynı tanım iki yerde): t günü için data.json alanlarını df'ten türet
t = 380
c, h, l, v = (df[x].astype(float) for x in ("close", "high", "low", "volume"))
pc = c.shift(); tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
d = c.diff()
rsi = 100 - 100 / (1 + M.wilder(d.clip(lower=0)) / M.wilder(-d.clip(upper=0)))
live = {"name": "S", "close": c.iloc[t], "av30": v.iloc[t - 29:t + 1].mean(), "volume": v.iloc[t], "atr": M.wilder(tr).iloc[t], "h52": h.iloc[t - 249:t + 1].max(), "h1m": h.iloc[t - 20:t + 1].max(),
        "sma20": c.iloc[t - 19:t + 1].mean(), "sma50": c.iloc[t - 49:t + 1].mean(), "sma200": c.iloc[t - 199:t + 1].mean(), "rsi": rsi.iloc[t], "change": (c.iloc[t] / c.iloc[t - 1] - 1) * 100,
        "pw": (c.iloc[t] / c.iloc[t - 5] - 1) * 100, "p1m": (c.iloc[t] / c.iloc[t - 21] - 1) * 100, "p3m": (c.iloc[t] / c.iloc[t - 63] - 1) * 100, "p6m": (c.iloc[t] / c.iloc[t - 126] - 1) * 100}
lf = D.raw_features(live)
bad = [k for k in M.RANKED if abs(lf[k] - float(f[k].iloc[t])) > 1e-6 * max(1, abs(float(f[k].iloc[t])))]
chk("yon: canlı özellikler eğitim özellikleriyle birebir (" + ",".join(bad) + ")", not bad)
chk("yon: eksik alan None döner", D.raw_features({**live, "rsi": None}) is None)

# sıra eşdeğerliği (pandas rank pct average)
rng = np.random.default_rng(3); vals = np.round(rng.normal(size=200), 1)
sv = sorted(vals.tolist()); pr = pd.Series(vals).rank(pct=True).to_numpy()
chk("yon: pct_rank pandas rank(pct=True) ile aynı (bağlı değerlerde de)", all(abs(D.pct_rank(sv, x) - p) < 1e-12 for x, p in zip(vals, pr)))

# tam puanlama: eğitimdeki rank/piyasa özellikleri ile canlı puanlama aynı olasılığı vermeli (sentetik çok hisseli gün)
data = {f"S{i}": synth(420, seed=10 + i) for i in range(40)}
A = M.build(data)
day = A.date.max()
cs = A[A.date == day].dropna(subset=M.FEATS)
fe = M.FEATS
rng = np.random.default_rng(5)
model = {"minTl": 2e7, "feats": fe, "models": {tg: {"mu": [0.5] * len(fe), "sd": [0.3] * len(fe), "b": [0.0] + list(rng.normal(0, 0.3, len(fe))), "iso": [[0.0, 0.0], [1.0, 1.0]]} for tg in "ADF"}}
stocks = []
for n, df_ in data.items():
    c_, h_, l_, v_ = (df_[x].astype(float) for x in ("close", "high", "low", "volume")); tt = len(df_) - 1
    pc_ = c_.shift(); tr_ = pd.concat([h_ - l_, (h_ - pc_).abs(), (l_ - pc_).abs()], axis=1).max(axis=1); d_ = c_.diff()
    rs = 100 - 100 / (1 + M.wilder(d_.clip(lower=0)) / M.wilder(-d_.clip(upper=0)))
    stocks.append({"name": n, "close": c_.iloc[tt], "av30": v_.iloc[tt - 29:tt + 1].mean(), "volume": v_.iloc[tt], "atr": M.wilder(tr_).iloc[tt], "h52": h_.iloc[tt - 249:tt + 1].max(), "h1m": h_.iloc[tt - 20:tt + 1].max(),
                   "sma20": c_.iloc[tt - 19:tt + 1].mean(), "sma50": c_.iloc[tt - 49:tt + 1].mean(), "sma200": c_.iloc[tt - 199:tt + 1].mean(), "rsi": rs.iloc[tt], "change": (c_.iloc[tt] / c_.iloc[tt - 1] - 1) * 100,
                   "pw": (c_.iloc[tt] / c_.iloc[tt - 5] - 1) * 100, "p1m": (c_.iloc[tt] / c_.iloc[tt - 21] - 1) * 100, "p3m": (c_.iloc[tt] / c_.iloc[tt - 63] - 1) * 100, "p6m": (c_.iloc[tt] / c_.iloc[tt - 126] - 1) * 100})
rows = {r["n"]: r for r in D.score(stocks, model)}
diffs = []
for _, r in cs.iterrows():
    x = r[fe].to_numpy(dtype=float)
    for tg in "ADF":
        mm = model["models"][tg]
        z = mm["b"][0] + sum(b * (xi - mu) / sd for b, xi, mu, sd in zip(mm["b"][1:], x, mm["mu"], mm["sd"]))
        diffs.append(abs(1 / (1 + np.exp(-z)) - rows[r["name"]]["p" + tg]))
chk("yon: canlı puanlama (sıra ve piyasa özellikleri dahil) eğitim hattıyla aynı olasılığı verir (maks fark %.5f)" % max(diffs), len(rows) == len(cs) and max(diffs) < 2e-4)

# iç içe kalibrasyon (yon_model.walk_forward blk üretir; T.nested_cal 5g etiket boşluğuyla yalnız önceki bloklardan öğrenir)
rng2 = np.random.default_rng(8)
Ls = A.dropna(subset=M.FEATS + ["fwd", "ex"]).copy()
Ws = M.walk_forward(Ls, "yD", M.FEATS, block=40, min_train=60, min_rows=1000)
chk("yon: walk_forward blok numarası (blk) üretir", Ws is not None and "blk" in Ws and Ws.blk.nunique() >= 2)
if Ws is not None and Ws.blk.nunique() >= 2:
    Ns, nest = T.nested_cal(Ws, "yD", gap_days=9, min_n=200, min_pos=10)
    chk("yon: iç içe kalibre p üretilir; ilk blok düşer, her satır kendinden ÖNCEKİ bloklarla kalibre", nest and "p" in Ns and Ns.blk.min() > Ws.blk.min() and Ns.p.between(0, 1).all())
    mid = sorted(Ws.blk.unique())[1]; cur = Ws[Ws.blk == mid]; prev = Ws[(Ws.blk < mid) & (Ws.date < cur.date.min() - pd.Timedelta(days=9))]
    exp = T.apply_iso(T.pav_calibration(prev.raw.to_numpy(), prev.yD.to_numpy()), cur.raw.to_numpy())
    chk("yon: iç içe p, yalnız önceki blokların izotonik düzeltmesine eşit (gelecek bloklar kullanılmaz)", np.allclose(Ns[Ns.blk == mid].p.to_numpy(), exp))

# ATR≤6 koşullu iddia bantları + 5 günlük blok bootstrap güven aralığı
if Ws is not None and Ws.blk.nunique() >= 2:
    Nx, _ = T.nested_cal(Ws, "yD", gap_days=9, min_n=200, min_pos=10)
    Nx = Nx.assign(atr=np.where(np.arange(len(Nx)) % 2 == 0, 3.0, 9.0))           # yarısı ATR>6
    allr, atr6 = M.claim_rows(Nx, "yD", [0.5]), M.claim_rows(Nx, "yD", [0.5], M.ATR_TAVAN)
    chk("yon: ATR≤6 bandı ham banttan küçük örnekli, atrMax işaretli; ham claims korunur", allr and atr6 and atr6[0]["n"] < allr[0]["n"] and atr6[0]["atrMax"] == 6 and "atrMax" not in allr[0])
    chk("yon: iddia güven aralığı 5 günlük blok bootstrap (H=5) ile hesaplanır", allr[0]["ci"] == T.cluster_ci(Nx[Nx.p >= 0.5].date, Nx[Nx.p >= 0.5].yD, block=M.H) and M.H == 5)
chk("yon: atrTavan sabiti 6", M.ATR_TAVAN == 6)

# --atr-deney: yalnız ölçüm (yon_model.json yazılmaz), sentetik veriyle
with tempfile.TemporaryDirectory() as td:
    outp = Path(td) / "atr.json"
    mt0 = (ROOT / "yon_model.json").stat().st_mtime_ns if (ROOT / "yon_model.json").exists() else None
    rr = M.atr_deney(Ls, outp, nested_min_n=200, nested_min_pos=10, block=40, min_train=60, min_rows=1000)
    jj = json.loads(outp.read_text(encoding="utf-8"))
    chk("yon: atr-deney D/F için taban ve ATR'li model karşılaştırır, çıktı dosyaya yazılır", set(jj["hedefler"]) == {"D", "F"} and all({"taban", "atrli", "dAuc", "dBrierSkillCal"} <= set(jj["hedefler"][t]) for t in "DF") and jj["atrTavan"] == 6)
    chk("yon: atr-deney sonucu makul (AUC 0-1) ve model dosyasına dokunmaz", all(0 <= jj["hedefler"][t][k]["auc"] <= 1 for t in "DF" for k in ("taban", "atrli")) and ((ROOT / "yon_model.json").stat().st_mtime_ns if (ROOT / "yon_model.json").exists() else None) == mt0)

# çözümleme
live_o ={"days": [{"d": f"d{i}", "p": [["A", 0.6, 0.9, 0.9, 10.0], ["B", 0.4, 0.8, 0.8, 20.0]]} for i in range(7)]}
D.resolve(live_o, [{"name": "A", "close": 11.0}, {"name": "B", "close": 19.0}])
chk("yon: 5 kayıt günü dolmayan günler sonuçlanmaz, dolan sonuçlanır (d0, d1; d2.. değil)", "res" in live_o["days"][0] and "res" in live_o["days"][1] and "res" not in live_o["days"][2])
r0 = {r[0]: r[4] for r in live_o["days"][1]["res"]}
chk("yon: 5. gün getirisi ve evren ortalaması (d1 → tam 5 gün: A +10%, B −5%)", r0["A"] == 10.0 and r0["B"] == -5.0 and live_o["days"][1]["mk"] == 2.5)
chk("yon: 5'ten fazla gün geçtiyse getiri None (yanlış ufuk uydurulmaz)", all(r[4] is None for r in live_o["days"][0]["res"]))

# günlük akış: seans içi kapı + idempotentlik
with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    (root / "yon_model.json").write_text(json.dumps(model), encoding="utf-8")
    (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
    hs = {s["name"]: {"closes": [s["close"]] * 3} for s in stocks}
    (site / "history.json").write_text(json.dumps({"index": {"last": "2026-05-04", "closes": [1, 2]}, "stocks": hs}), encoding="utf-8")
    D.run(str(site), root=root)
    t1 = json.loads((root / "yon_today.json").read_text(encoding="utf-8"))
    chk("yon: günlük dosya üretilir (40 likit hisse) ve pA'ya göre sıralı", t1["asof"] == "2026-05-04" and t1["n"] == 40 and all(a["pA"] >= b["pA"] for a, b in zip(t1["rows"], t1["rows"][1:])))
    mt = (root / "yon_today.json").stat().st_mtime_ns
    D.run(str(site), root=root)
    chk("yon: aynı gün ikinci çalışma idempotent", (root / "yon_today.json").stat().st_mtime_ns == mt and len(json.loads((root / "yon_live.json").read_text(encoding="utf-8"))["days"]) == 1)
    (site / "history.json").write_text(json.dumps({"index": {"last": "2026-05-05", "closes": [1, 2]}, "stocks": {n: {"closes": [v["closes"][0] * 1.05] * 3} for n, v in hs.items()}}), encoding="utf-8")
    before = (root / "yon_today.json").read_text(encoding="utf-8")
    D.run(str(site), root=root)
    chk("yon: seans içi (history ile uyuşmaz) hiçbir şeyi değiştirmez", (root / "yon_today.json").read_text(encoding="utf-8") == before)

# canlı kayıt sırası: pA eşitliğinde pD (sonra ad) ile deterministik
with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    mt = json.loads(json.dumps(model)); mt["models"]["A"]["b"] = [0.0] * len(mt["models"]["A"]["b"]); mt["models"]["A"]["iso"] = [[0.0, 0.5], [1.0, 0.5]]     # pA herkes için 0,5 (tam eşitlik)
    (root / "yon_model.json").write_text(json.dumps(mt), encoding="utf-8")
    (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
    (site / "history.json").write_text(json.dumps({"index": {"last": "2026-06-04", "closes": [1, 2]}, "stocks": hs}), encoding="utf-8")
    D.run(str(site), root=root)
    lp = json.loads((root / "yon_live.json").read_text(encoding="utf-8"))["days"][0]["p"]
    chk("yon: pA eşitliğinde canlı kayıt pD azalan, sonra ada göre sıralı (deterministik)", len(lp) == 40 and all(a[1] == 0.5 for a in lp) and lp == sorted(lp, key=lambda r: (-r[1], -r[2], r[0])))

# depodaki gerçek model (varsa): şema + yüksek olasılıklı iddiaların örneklem dışı isabeti
mp = ROOT / "yon_model.json"
if mp.exists():
    m = json.loads(mp.read_text(encoding="utf-8"))
    chk("gerçek yön modeli: şema tutarlı (3 hedef, katsayı/özellik sayısı)", all(len(m["models"][t]["b"]) == len(m["feats"]) + 1 and len(m["models"][t]["iso"]) >= 10 for t in "ADF") and m["feats"] == M.FEATS)
    chk("gerçek yön modeli: en yüksek desteklenen D eşiği (>= 0,80) örneklem dışında >= %80, F iddiaları p>=0,80 >= %80", max(m["claims"]["D"], key=lambda c: c["thr"])["thr"] >= 0.80 and max(m["claims"]["D"], key=lambda c: c["thr"])["real"] >= 0.80 and next(c for c in m["claims"]["F"] if c["thr"] == 0.80)["real"] >= 0.80)
    # yalnız yeterli gözlemli bantlar (n >= 1000) sayılır; fark 4 puandan küçük olmalı YA DA tahmin, gün-kümeli güven aralığının içinde kalmalı
    # (aralık gün bazlı örneklemeyle bulunur: aynı gündeki hisseler bağımsız değildir, dar n ve az günlü bantlarda fark gürültüdür)
    _bant = [c for t in "DF" for c in m["claims"][t] if c["n"] >= 1000]
    chk("gerçek yön modeli: iddia bantlarında kalibrasyon makul (n>=1000 bantlarda fark < 4 puan ya da tahmin gün-kümeli güven aralığında)",
        len(_bant) >= 3 and all(abs(c["pred"] - c["real"]) < 0.04 or c["ci"][0] <= c["pred"] <= c["ci"][1] for c in _bant))
    chk("gerçek yön modeli: A (piyasayı yenme) AUC > 0,52 ve en alt desil en üst desilden kötü", m["models"]["A"]["auc"] > 0.52 and m["deciles"][0]["abs"] < m["deciles"][-1]["abs"])

sys.exit(0 if ok else 1)
