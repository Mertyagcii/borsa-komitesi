"""ozellik_denetimi.py (tavan + tavan öncesi özellik denetimi, ipo/ret5 tanım farkı, state kesişimi) ve tavan_onset.nested_calibration (iç içe kalibrasyon): sentetik."""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ozellik_denetimi as Z
import tavan_model as T
import tavan_onset as O
import tavan_daily as D

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


# --- sentetik piyasa: 60 hisse x 400 işlem günü, bazı günlerde tavan; 5 yeni halka arz (40 bar) ---
N_DAYS, N_ST, N_IPO = 400, 60, 5
dates = pd.bdate_range("2025-01-01", periods=N_DAYS)
rng = np.random.default_rng(7)


def make(first, seed):
    r = np.random.default_rng(seed)
    n = N_DAYS - first
    ret = r.normal(0, 0.025, n)
    ret[r.random(n) < 0.03] = 0.10                       # %3 olasılıkla tavan günü (kapanış = zirve)
    c = 20 * np.exp(np.cumsum(ret)); c = np.round(c, 4)
    ret = np.concatenate([[0], np.diff(c) / c[:-1]])
    lim = ret >= 0.095
    h = np.where(lim, c, c * (1 + np.abs(r.normal(0.01, 0.005, n)))); l = c * (1 - np.abs(r.normal(0.01, 0.005, n))); o = c * (1 + r.normal(0, 0.004, n))
    v = r.uniform(1e6, 5e6, n)
    return pd.DataFrame({"open": o, "high": np.maximum.reduce([h, o, c]), "low": np.minimum.reduce([l, o, c]), "close": c, "volume": v}, index=dates[first:])


data = {f"S{i}": make(0, i) for i in range(N_ST)}
for i in range(N_IPO):
    data[f"IPO{i}"] = make(N_DAYS - 40, 100 + i)
last = dates[-1]
now_ts = (last + pd.Timedelta(hours=18)).timestamp()


def live_rec(n, df):
    c, h, l, v = (df[k].astype(float) for k in ("close", "high", "low", "volume"))
    pc = c.shift(); tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    s = {"name": n, "close": float(c.iloc[-1]), "hi": float(h.iloc[-1]), "lo": float(l.iloc[-1]), "volume": float(v.iloc[-1]), "av30": float(v.rolling(30).mean().iloc[-1]), "atr": float(atr.iloc[-1]),
         "h52": float(h.rolling(250, min_periods=60).max().iloc[-1]), "change": float((c.iloc[-1] / c.iloc[-2] - 1) * 100), "pw": float((c.iloc[-1] / c.iloc[-6] - 1) * 100) if len(c) > 6 else 0.0,
         "p1m": float((c.iloc[-1] / c.iloc[-21] - 1) * 100) if len(c) > 21 else 0.0, "h1m": float(h.rolling(20).max().iloc[-1]), "sma20": float(c.rolling(20).mean().iloc[-1]), "sma50": float(c.rolling(50).mean().iloc[-1])}
    if n.startswith("IPO"):
        s["fbt"] = df.index[0].timestamp()
    return s


stocks = {n: live_rec(n, df) for n, df in data.items()}
for s in stocks.values():                                       # NaN alanlar (kısa geçmiş) canlıda eksik olur
    for k, v in list(s.items()):
        if isinstance(v, float) and np.isnan(v):
            s[k] = None
hist = {"stocks": {n: {"closes": [float(x) for x in df.close.iloc[-60:]]} for n, df in data.items()}}
model = {"model": {"feats": T.FEATS, "sd": [1.0] * len(T.FEATS)}}
omodel = {"model": {"feats": O.FEATS, "sd": [1.0] * len(O.FEATS), "sinceCap": O.SINCE_CAP}}
days = Z.recon_days(data, last)
chk("durum günlükleri: 60 gün, son gün = son tarih", len(days) == 60 and days[-1]["d"] == str(last)[:10])
tav_total = sum(len(x["t"]) for x in days)
chk("sentetik piyasada tavan var (denetim anlamlı)", tav_total > 30)

state = {"asof": days[-1]["d"], "days": days}
out = Z.audit(stocks, data, model, omodel, hist, state, now_ts)
chk("denetim ölçüldü (olculemedi değil)", out["durum"] in ("tamam", "uyari") and len(out["ozellikler"]) > 5)
byf = {x["f"]: x for x in out["ozellikler"]}
chk("streak/cnt20/cnt60 artık karşılaştırılıyor", all(f in byf for f in ("streak", "cnt20", "cnt60")))
chk("durum günlüğü eğitim tanımıyla yeniden üretilince streak/cnt farkı 0 (tanım uyumlu)", all(byf[f]["bias"] == 0 and byf[f]["spread"] == 0 and not byf[f]["uyari"] for f in ("streak", "cnt20", "cnt60")))
chk("tüm tavan özellikleri uyumlu (canlı alanlar eğitimle aynı üretildi)", out["durum"] == "tamam" and not any(x["uyari"] for x in out["ozellikler"]))
on = out["onset"]; onf = {x["f"]: x for x in on["ozellikler"]}
chk("tavan öncesi özellikler denetime girdi (ret20, sma20/50, dist20, big10, mkt_*)", all(f in onf for f in ("ret20", "sma20", "sma50", "dist20", "big10", "mkt_tav_l", "mkt_ret", "cnt60", "since")))
chk("tavan öncesi özellikler eğitimle uyumlu", not on["uyari"] and out["durum"] == "tamam")
chk("state bloğu: gerçek durum dosyası aynıysa kesişim tam", out["state"]["kume"]["kesinlik"] == 1.0 and out["state"]["kume"]["duyarlilik"] == 1.0 and not out["state"]["uyari"])
chk("ipo tanım ölçüsü: 5 yeni halka arz iki tanımda da bayraklı", out["tanim"]["ipo"]["n"] == N_IPO and out["tanim"]["ipo"]["ikisi"] == N_IPO and out["tanim"]["ipo"]["yalnizCanli"] == 0 and out["tanim"]["ipo"]["yalnizEgitim"] == 0)
chk("ret5 tanım ölçüsü yazıldı (korelasyon ~1: sentetikte aynı tanım)", out["tanim"]["ret5"] and out["tanim"]["ret5"]["korelasyon"] > 0.999)
chk("eski alanlar korunur (durum/ayr/ozellikler/generated)", all(k in out for k in ("durum", "ayr", "ozellikler", "generated")))

# --- sapma yakalanır: bozuk durum dosyası (mtf_log tohumu gibi tavanları kaçırıyor) ---
bad_days = [{"d": x["d"], "t": x["t"][::2]} for x in days]
out2 = Z.audit(stocks, data, model, omodel, hist, {"asof": days[-1]["d"], "days": bad_days}, now_ts)
chk("eksik tavan içeren durum dosyası: duyarlılık < 1 ve cnt60 sapması uyarı", out2["state"]["kume"]["duyarlilik"] < 0.7 and "cnt60" in out2["state"]["uyari"] and out2["durum"] == "uyari")
# canlı tanım bozulursa (ör. ret5 haftalık perf farklı) yakalanır
st3 = {n: dict(s, pw=(s["pw"] or 0) + 15.0) for n, s in stocks.items()}
out3 = Z.audit(st3, data, {"model": {"feats": T.FEATS, "sd": [5.0] * len(T.FEATS)}}, omodel, hist, state, now_ts)
chk("ret5 karşılaştırma uyarısından çıkarıldı (SKIP); +15 puan kayma yalnız 'tanim' bloğunda görünür", not any(x["f"] == "ret5" for x in out3["ozellikler"]) and "ret5" not in {x["f"] for x in out3["onset"]["ozellikler"]} and out3["tanim"]["ret5"]["medFarkPuan"] > 10 and out3["durum"] == "tamam")
# canlı tanım gerçekten bozulursa (ör. rvol ölçeği) hâlâ yakalanır
st3b = {n: dict(s, volume=s["volume"] * 3) for n, s in stocks.items()}
out3b = Z.audit(st3b, data, {"model": {"feats": T.FEATS, "sd": [1.0] * len(T.FEATS)}}, omodel, hist, state, now_ts)
chk("canlı hacim 3 kat kayarsa (rvol) hâlâ uyarı", out3b["durum"] == "uyari" and any(x["f"] == "rvol" and x["uyari"] for x in out3b["ozellikler"]))
# başka gün durum dosyası: state ölçülmez, çökmez
out4 = Z.audit(stocks, data, model, omodel, hist, {"asof": "2000-01-01", "days": days}, now_ts)
chk("durum dosyası başka güne aitse state ölçülmez (n=0), diğer denetim sürer", out4["state"]["n"] == 0 and out4["durum"] in ("tamam", "uyari"))
# seans içi: kapanışla uyuşmayan fiyat -> olculemedi
mid = {n: dict(s, close=s["close"] * 1.05) for n, s in stocks.items()}
chk("seans içi fiyat farkı: olculemedi", Z.audit(mid, data, model, omodel, hist, state, now_ts)["durum"] == "olculemedi")

# --- iç içe kalibrasyon (tavan_onset.nested_calibration) ---
rg = np.random.default_rng(3)
nb, per = 8, 3000
rows = []
dts = pd.bdate_range("2020-01-01", periods=nb * 40)
for b in range(nb):
    raw = rg.uniform(0.01, 0.5, per)
    y = (rg.random(per) < raw * 0.5).astype(float)           # model sürekli 2 kat iddialı
    rows.append(pd.DataFrame({"raw": raw, "y": y, "blk": b, "date": rg.choice(dts[b * 40:(b + 1) * 40], per)}))
Ox = pd.concat(rows, ignore_index=True)
On, nested = O.nested_calibration(Ox)
chk("iç içe kalibrasyon: ilk bloklar (önceki veri yetersiz) düşer, p sütunu var", nested and "p" in On and On.blk.min() > 0 and len(On) < len(Ox))
chk("iç içe kalibrasyon: düzeltme yalnız önceki bloklardan (blok 0 hiç yok; her blok için p, o blok verisine bakmadan)", 0 not in set(On.blk))
# sızıntı sınaması: bir bloğun etiketlerini tersine çevir -> o bloğun p'si değişmemeli
k = int(On.blk.iloc[len(On) // 2]); Oy = Ox.copy(); Oy.loc[Oy.blk == k, "y"] = 1 - Oy.loc[Oy.blk == k, "y"]
On2, _ = O.nested_calibration(Oy)
a, b2 = On[On.blk == k].sort_index().p.to_numpy(), On2[On2.blk == k].sort_index().p.to_numpy()
chk("iç içe kalibrasyon: bloğun kendi etiketleri p'sini etkilemez (sızıntı yok)", np.allclose(a, b2))
brier_raw = float(np.mean((On.raw - On.y) ** 2)); brier_nest = float(np.mean((On.p - On.y) ** 2))
chk("iç içe kalibrasyon: 2 kat iddialı modeli düzeltir (Brier ham > kalibre)", brier_nest < brier_raw)
Oe, n2 = O.nested_calibration(Ox[Ox.blk < 1])
chk("iç içe kalibrasyon: tek blokta yetersizse (False, değişmeden)", n2 is False and len(Oe) == per)
sys.exit(0 if ok else 1)
