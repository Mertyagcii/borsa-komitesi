"""flow_data (kayıt/özellik hattı) ve flow_eval (kanıt eşiği) testleri. Sentetik veri; gerçek veri/lisanslı veri kullanılmaz."""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import flow_data as F
import flow_eval as E

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


# --- 1) kanıt eşiği: bilinen sinyal bulunur, saf gürültü kanıt sayılmaz ---
rng = np.random.default_rng(7)
dates = pd.bdate_range("2026-01-01", periods=120); names = [f"S{i:03d}" for i in range(150)]
L = pd.DataFrame([(d, n) for d in dates for n in names], columns=["date", "name"])
L["raw"] = rng.normal(size=len(L)); L["sig"] = rng.normal(size=len(L))
for k in range(6):
    L[f"noise{k}"] = rng.normal(size=len(L))
zs = L.groupby("date").sig.rank(pct=True) - 0.5
L["ex"] = rng.normal(0, 3, len(L)) + 2.0 * zs                  # sinyal: sıralı özellik başına ~0,58 puan/sd
rows = E.evaluate(L, ["sig"] + [f"noise{k}" for k in range(6)])
v = {r["f"]: r["verdict"] for r in rows}
chk("kanıt eşiği: gerçek ek bilgi taşıyan özellik KANITLI çıkar", v["sig"] == "KANITLI")
chk("kanıt eşiği: saf gürültü özelliklerinin hiçbiri KANITLI olmaz (FDR + iki yarı + |t|)", not any(v[f"noise{k}"] == "KANITLI" for k in range(6)))
short = E.evaluate(L[L.date < dates[30]], ["sig"])
chk("kanıt eşiği: tarih azsa (30 < 60 gün) 'yetersiz tarih', kanıt yok", short[0]["verdict"].startswith("yetersiz tarih"))
L2 = L.copy(); L2["ex"] = rng.normal(0, 3, len(L2)) + np.where(L2.date < dates[60], 2.0, -2.0) * zs
v2 = {r["f"]: r["verdict"] for r in E.evaluate(L2, ["sig"])}
chk("kanıt eşiği: yarılarda işaret değişen etki KANITLI sayılmaz (rejime bağlı/aşırı uyum)", v2["sig"] != "KANITLI")

# --- 2) kayıt hattı: Türkçe başlıklar, ileriye bakmama, hata mesajı ---
with tempfile.TemporaryDirectory() as td:
    raw = Path(td)
    for k in ("takas", "akd", "derinlik"):
        (raw / k).mkdir()
    days = pd.bdate_range("2026-03-02", periods=7)
    for i, d in enumerate(days):
        pd.DataFrame({"Hisse": ["aaa"] * 6 + ["bbb"] * 2, "Kurum": list("ABCDEF") + ["A", "B"], "Pay": [10, 8, 6, 5, 4, 3 + i, 20, 5]}).to_csv(raw / "takas" / f"{d.date()}.csv", index=False)
        pd.DataFrame({"kod": ["AAA"] * 3, "araci": ["X", "Y", "Z"], "alis": [60, 30, 10], "satis": [10, 30, 60]}).to_csv(raw / "akd" / f"{d.date()}.csv", index=False)
        pd.DataFrame({"sembol": ["AAA", "BBB"], "alis_hacmi": [300, 100], "satis_hacmi": [100, 100], "makas": [0.2, 0.5]}).to_csv(raw / "derinlik" / f"{d.date()}.csv", index=False)
    feats = F.build_features({k: F.load_kind(k, raw) for k in F.REQ})
    a = feats[feats.name == "AAA"].sort_values("date").reset_index(drop=True)
    chk("kayıt hattı: Türkçe başlıklar kabul edilir, hisse adı büyük harfe çevrilir", set(feats.name) == {"AAA", "BBB"} and len(a) == 7)
    chk("kayıt hattı: takas yoğunlaşması = ilk 5 kurum payı toplamı", abs(a.tk_top5.iloc[0] - (10 + 8 + 6 + 5 + 4)) < 1e-9)
    chk("kayıt hattı: 5 günlük değişim yalnızca geçmişle (gün 6'da = gün6 − gün1), ilk 5 gün boş", a.tk_top5_d5.iloc[:5].isna().all() and abs(a.tk_top5_d5.iloc[5] - (a.tk_top5.iloc[5] - a.tk_top5.iloc[0])) < 1e-9)
    chk("kayıt hattı: AKD net 5 = en çok net alanların net alımı / toplam alış (60-10)/100", abs(a.akd_net5.iloc[0] - 0.5) < 1e-9 and a.akd_conc.iloc[0] > 0.3)
    chk("kayıt hattı: derinlik dengesizliği (alış−satış)/(alış+satış)", abs(a.dp_imb.iloc[0] - 0.5) < 1e-9 and abs(a.dp_spread.iloc[0] - 0.2) < 1e-9)
    bad = pd.DataFrame({"hisse": ["AAA"], "kurum": ["A"]})
    try:
        F.normalize(bad, "takas"); err = False
    except ValueError as e:
        err = "pct" in str(e)
    chk("kayıt hattı: eksik sütunda açık hata (sessizce yanlış yorumlanmaz)", err)

# --- 3) gizlilik: ham veri GitHub'a gitmez ---
gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
chk("gizlilik: private_data/ .gitignore'da (lisanslı veri herkese açık repoya girmez)", "private_data/" in gi)
chk("gizlilik: flow_eval çıktısına hisse düzeyi veri yazılmaz (yalnızca özellik adı/t değerleri)", all(set(r) <= {"f", "days", "coef", "t", "t1", "t2", "fdr", "verdict"} for r in rows))

sys.exit(0 if ok else 1)
