"""Gün içi eğilim modeli testleri: sızıntı yok, eğitim-canlı özellik eşdeğerliği, puanlama, çözümleme (tavan/taban açılışı hariç), idempotentlik, gerçek model sağlığı."""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import gunici_daily as GD
import gunici_model as G

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


def synth(n=130, seed=1, drift=0.0):
    rng = np.random.default_rng(seed)
    c = 50 * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))
    o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, 0.006, n))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.006, n))); l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.006, n)))
    return o, h, l, c


# --- 1) ileriye bakma yok: gelecek çubuklar değişince t gününün özellikleri değişmez ---
o, h, l, c = synth()
df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c})
f1 = G.price_features(df)
df2 = df.copy(); df2.loc[100:, ["open", "high", "low", "close"]] *= 3.0
f2 = G.price_features(df2)
chk("sızıntı yok: 100. çubuktan sonrası değişse bile ilk 100 çubuğun özellikleri aynı", np.allclose(f1.iloc[:100].fillna(-9).to_numpy(), f2.iloc[:100].fillna(-9).to_numpy()))

# --- 2) eğitim ↔ canlı eşdeğerliği: aynı fonksiyon, mum sözlüğünden gelen son çubuk = eğitim çerçevesi satırı ---
vol = pd.Series(np.random.default_rng(3).uniform(1e5, 2e5, len(c)))
train = G.frame("AAA", pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": vol}))
cd = {"o": list(o), "h": list(h), "l": list(l), "c": list(c), "v": [float(x) for x in vol]}
s = {"close": c[-1], "av30": float(vol.rolling(30).mean().iloc[-1]), "volume": float(vol.iloc[-1])}
live = GD.raw_row(cd, s)
chk("eğitim-canlı eşdeğerliği: fiyat + hacim özellikleri ve göreli hacim/likidite aynı (candles.json v dahil)", live is not None and all(abs(live[k] - float(train[k].iloc[-1])) < 1e-9 for k in G.RAW))
chk("canlı: 70 çubuktan kısa geçmişte özellik üretilmez (None)", GD.raw_row({k: v[:60] for k, v in cd.items()}, s) is None)
chk("canlı: hacim (v) yoksa hisse puanlanmaz (eksik veriyle sessizce tahmin yok)", GD.raw_row({k: v for k, v in cd.items() if k != "v"}, s) is None)

# --- 3) puanlama ---
def model(min_tl=0.0):
    k = len(G.FEATS)
    return {"feats": G.FEATS, "mu": [0.5] * k, "sd": [0.3] * k, "b": [0.0] + [-0.05] * 4 + [0.0] * (k - 4), "iso": [[0.0, 0.30], [1.0, 0.55]], "lo": [-1e9] * k, "hi": [1e9] * k, "minTl": min_tl, "labels": G.LABEL}


def world(nst=40, nbars=130):
    cds, stocks = {}, []
    for i in range(nst):
        o_, h_, l_, c_ = synth(nbars, seed=10 + i, drift=0.001 * (i % 5))
        n = f"S{i:02d}"
        cds[n] = {"o": [round(float(x), 4) for x in o_], "h": [round(float(x), 4) for x in h_], "l": [round(float(x), 4) for x in l_], "c": [round(float(x), 4) for x in c_], "v": [float(1e6 + 1e4 * (j % 7)) for j in range(nbars)]}
        stocks.append({"name": n, "description": n, "close": cds[n]["c"][-1], "av30": 1e6 + i, "volume": 1.2e6, "change": 1.0})
    dates = [str(d.date()) for d in pd.bdate_range("2026-06-08", periods=nbars)]
    return cds, stocks, dates


cds, stocks, dates = world()
rows = GD.score(stocks, {"dates": dates, "stocks": cds}, model())
chk("puanlama: tüm likit hisseler puanlanır, p ∈ (0,1), sıra 1..n (1 = en düşük olasılık)", len(rows) == 40 and all(0 < r["p"] < 1 for r in rows) and [r["rk"] for r in rows] == list(range(1, 41)) and rows[0]["p"] <= rows[-1]["p"])
chk("puanlama: eğitim evreni altındaki (düşük likidite) hisse puanlanmaz", len(GD.score(stocks, {"dates": dates, "stocks": cds}, model(min_tl=1e9))) == 0)
chk("puanlama: 30'dan az hisse varsa boş döner (sıra anlamsız olur)", GD.score(stocks[:10], {"dates": dates, "stocks": cds}, model()) == [])

# --- 4) çözümleme: açılış->kapanış; tavan açılışı hariç; ertesi gün yoksa beklemede; idempotent ---
cd2 = {"dates": dates[:3], "stocks": {"A": {"o": [10, 10, 10.5], "h": [0] * 3, "l": [0] * 3, "c": [10, 10, 11]}, "B": {"o": [10, 10, 11.5], "h": [0] * 3, "l": [0] * 3, "c": [10, 10, 12]}}}
lv = {"days": [{"d": dates[1], "p": [["A", 0.4, 10], ["B", 0.4, 10]]}, {"d": dates[2], "p": [["A", 0.4, 11]]}]}
GD.resolve(lv, cd2)
r0 = {t[0]: t[2] for t in lv["days"][0]["res"]}
chk("çözümleme: ertesi gün açılış->kapanış getirisi (A: 10,5 -> 11 = +%4,76)", abs(r0["A"] - 4.762) < 0.01)
chk("çözümleme: tavan açılışlı (boşluk +%15) hisse skorlamadan çıkar (emir dolmaz)", r0["B"] is None)
chk("çözümleme: ertesi çubuğu olmayan son gün beklemede kalır", "res" not in lv["days"][1])
before = json.dumps(lv["days"][0]["res"]); GD.resolve(lv, cd2)
chk("çözümleme: ikinci çağrıda sonuç değişmez (idempotent)", json.dumps(lv["days"][0]["res"]) == before)

# --- 5) günlük akış: ilk çalışmada yazar, ikinci çalışmada dokunmaz, yeni gün gelince önceki günü çözer ---
with tempfile.TemporaryDirectory() as td:
    td = Path(td); site = td / "site"; site.mkdir()
    (td / "gunici_model.json").write_text(json.dumps(model()), encoding="utf-8")
    last = dates[-1]
    (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
    (site / "history.json").write_text(json.dumps({"index": {"last": last}, "stocks": {}}), encoding="utf-8")
    (site / "candles.json").write_text(json.dumps({"dates": dates, "stocks": cds}), encoding="utf-8")
    GD.run(str(site), root=td, force=True)
    t1 = (td / "gunici_live.json").read_text(encoding="utf-8")
    chk("günlük akış: canlı kayıt ve bugünkü dosya yazılır, kopya siteye gider", (td / "gunici_today.json").exists() and (site / "gunici_today.json").exists() and json.loads(t1)["days"][0]["d"] == last)
    GD.run(str(site), root=td, force=True)
    chk("günlük akış: aynı gün ikinci çalıştırma kaydı çoğaltmaz (idempotent)", len(json.loads((td / "gunici_live.json").read_text(encoding="utf-8"))["days"]) == 1)
    nd = str(pd.bdate_range(last, periods=2)[1].date())
    for st in stocks:
        cc = cds[st["name"]]; cc["o"].append(cc["c"][-1]); cc["h"].append(cc["c"][-1] * 1.01); cc["l"].append(cc["c"][-1] * 0.99); cc["c"].append(round(cc["c"][-1] * 1.02, 4)); cc["v"].append(1.1e6); st["close"] = cc["c"][-1]
    (site / "candles.json").write_text(json.dumps({"dates": dates + [nd], "stocks": cds}), encoding="utf-8")
    (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
    (site / "history.json").write_text(json.dumps({"index": {"last": nd}, "stocks": {}}), encoding="utf-8")
    GD.run(str(site), root=td, force=True)
    L = json.loads((td / "gunici_live.json").read_text(encoding="utf-8"))
    chk("günlük akış: yeni günde önceki günün tahminleri gerçek açılış->kapanışla çözülür", len(L["days"]) == 2 and L["days"][0].get("res") and L["days"][0]["to"] == nd)
    (site / "history.json").write_text(json.dumps({"index": {"last": dates[-1]}, "stocks": {}}), encoding="utf-8")
    chk("günlük akış: mum verisi güncel değilse (tarih uyuşmazlığı) puanlama atlanır, dosya bozulmaz", GD.run(str(site), root=td, force=True) == 0 and len(json.loads((td / "gunici_live.json").read_text(encoding="utf-8"))["days"]) == 2)

# --- 5b) hacimsiz mum verisi (history.py henüz yenilemedi): puanlama atlanır, dosya yazılmaz ---
with tempfile.TemporaryDirectory() as td:
    td = Path(td); site = td / "site"; site.mkdir()
    (td / "gunici_model.json").write_text(json.dumps(model()), encoding="utf-8")
    (site / "data.json").write_text(json.dumps({"stocks": stocks}), encoding="utf-8")
    (site / "history.json").write_text(json.dumps({"index": {"last": dates[-1]}, "stocks": {}}), encoding="utf-8")
    (site / "candles.json").write_text(json.dumps({"dates": dates, "stocks": {n: {k: v for k, v in c.items() if k != "v"} for n, c in cds.items()}}), encoding="utf-8")
    GD.run(str(site), root=td, force=True)
    chk("hacimsiz mum verisi: puanlama atlanır, canlı kayıt/bugünkü dosya yazılmaz", not (td / "gunici_live.json").exists() and not (td / "gunici_today.json").exists())

# --- 5c) history.make_candles hacmi (v) üretir: yuvarlanmış lot, eksik gün None ---
import history as H
_ix = pd.bdate_range("2026-01-01", periods=140)
_df = pd.DataFrame({"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": np.arange(140, dtype=float) + 1000.4}, index=_ix); _df.loc[_ix[-3], "volume"] = np.nan
_c = H.make_candles({"AAA": _df.tail(135)}, _ix)["stocks"]["AAA"]
chk("mum verisi: v (hacim) yazılır, lot yuvarlanır, eksik hacim None, uzunluk 130 (o/h/l/c ile aynı)", len(_c["v"]) == len(_c["c"]) == 130 and _c["v"][-1] == 1139 and _c["v"][-3] is None and _c["v"][-2] == 1138)

# --- 6) gerçek model sağlığı ---
mp = ROOT / "gunici_model.json"
if mp.exists():
    m = json.loads(mp.read_text(encoding="utf-8"))
    chk("gerçek model: şema tutarlı (özellik/mu/sd/b/lo/hi/iso)", m["feats"] == G.FEATS and len(m["b"]) == len(G.FEATS) + 1 and len(m["mu"]) == len(m["sd"]) == len(m["lo"]) == len(m["hi"]) == len(G.FEATS) and len(m["iso"]) >= 10)
    chk("gerçek model: örneklem dışı AUC > 0,52 ve tabandan iyi Brier", m["wf"]["auc"] > 0.52 and m["wf"]["brier"] < m["wf"]["brierBase"])
    chk("gerçek model: en düşük puanlı 5 hisse temelden belirgin düşük (yükseliş < temel − 4 puan)", m["bottom5"]["up"] < m["wf"]["base"] - 0.04)
    chk("gerçek model: kalibrasyon (düşük taraf iddialarında tahmin-gerçek farkı < 3 puan)", all(abs(c["pred"] - c["up"]) < 0.03 for c in m["claims"] if c["side"] == "low"))
    d = m["deciles"]
    chk("gerçek model: dilimler tek yönlü artar (en üst dilim en alttan ≥ 6 puan yüksek, ikinci yarıda da)", d[-1]["up"] - d[0]["up"] >= 0.06 and m["halves"]["second"][-1]["up"] - m["halves"]["second"][0]["up"] >= 0.06)

sys.exit(0 if ok else 1)
