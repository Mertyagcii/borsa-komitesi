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
    lv = json.loads((root / "tavan_live.json").read_text(encoding="utf-8"))
    d0 = lv["days"][0]
    res = {n: h for n, p, h in d0["res"]}
    chk("canlı karne: dünkü tahmin bugünkü gerçekle skorlandı (S3 tavan=1, diğerleri 0)", d0["next"] == "2026-03-03" and res["S3"] == 1 and res["S4"] == 0 and len(lv["days"]) == 2)
    t2 = json.loads((root / "tavan_today.json").read_text(encoding="utf-8"))
    chk("ikinci gün seri 2 ve dünkü olasılık raporlanır", t2["rows"][0]["n"] == "S3" and t2["rows"][0]["streak"] == 2 and t2["tavanToday"][0]["pPrev"] is not None)
    # seans içi: fiyatlar history ile uyuşmuyor -> atlanır
    live_prices = {n: v * 1.05 for n, v in names.items()}
    (site / "data.json").write_text(json.dumps({"stocks": [stock(n, live_prices[n], 5.0) for n in names]}), encoding="utf-8")
    t_before = (root / "tavan_today.json").read_text(encoding="utf-8")
    D.run(str(site), root=root)
    chk("seans içi veri (history ile uyuşmaz) hiçbir şeyi değiştirmez", (root / "tavan_today.json").read_text(encoding="utf-8") == t_before)

# --- depodaki gerçek model dosyası (varsa) şema ve makullük ---
mp = ROOT / "tavan_model.json"
if mp.exists():
    m = json.loads(mp.read_text(encoding="utf-8"))
    chk("gerçek model: şema (feats/mu/sd/b/iso) tutarlı", len(m["model"]["b"]) == len(m["model"]["feats"]) + 1 and len(m["model"]["mu"]) == len(m["model"]["feats"]) and len(m["model"]["iso"]) >= 10)
    chk("gerçek model: örneklem dışı AUC > 0,7 ve tabandan iyi Brier", m["wf"]["auc"] > 0.7 and m["wf"]["brierSkillCal"] > 0)
    chk("gerçek model: bantlarda kalibrasyon makul (tahmin-gerçek farkı < 8 puan)", all(abs(b["pred"] - b["real"]) < 0.08 for b in m["bands"]))

sys.exit(0 if ok else 1)
