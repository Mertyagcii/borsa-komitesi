"""ders.py: ters giden tahminlerin otomatik neden analizi (sentetik canlı kayıtlar): kalibrasyon z, dilim bulguları (n>=20, |z|>=2), en güvenle yanılanlar, komite dilimleri, tekrar sayısı. run_tests.py çağırır."""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ders as D

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


# --- kalibrasyon dilimi: iddia %50, gerçek %10, n=40 -> güçlü negatif z
items = [{"p": 0.5, "y": 1 if i < 4 else 0, "atr": 20.0, "streak": 1, "tl": 5.0, "mt": 12} for i in range(40)]
an = D.analyze_calibration(items, ["streak", "atr", "tl", "mt"])
g = an["genel"]
chk("genel kalibrasyon: iddia %50, gerçek %10, z çok negatif", g["n"] == 40 and abs(g["pred"] - 0.5) < 1e-9 and abs(g["real"] - 0.1) < 1e-9 and g["z"] < -5)
chk("dilimler: ATR>%15, <10 mn TL, tavan 11-20 dilimleri bulgu olarak işaretlenir", {s["s"] for s in an["bulgular"]} >= {"ATR>%15", "<10 mn TL", "tavan 11-20", "1. gün"})
chk("bulgular |z| azalan sırada", all(abs(a["z"]) >= abs(b["z"]) for a, b in zip(an["bulgular"], an["bulgular"][1:])))
small = D.analyze_calibration(items[:10], ["atr"])
chk("n < 20 dilimler bulgu üretmez (az örnekle hüküm yok)", small["bulgular"] == [])
ok_items = [{"p": 0.3, "y": 1 if i % 10 < 3 else 0, "atr": 5.0} for i in range(200)]
chk("kalibre iddiada bulgu yok (iddia %30 ≈ gerçek %30)", D.analyze_calibration(ok_items, ["atr"])["bulgular"] == [])

# --- tam akış: sentetik canlı kayıtlar
def tavan_day(d, nxt, rows):
    return {"d": d, "next": nxt, "ctx": {"mt": 15}, "ctx2": {"mt": 12}, "p": [[r[0], r[1], 1, r[3], r[4], 10.0] for r in rows], "res": [[r[0], r[1], r[2], r[5], 1, r[3], r[4]] for r in rows]}
rows = [(f"S{i}", 0.6, 1 if i < 2 else 0, 30.0, 4.0, -3.0) for i in range(25)] + [(f"T{i}", 0.2, 1 if i < 4 else 0, 3.0, 80.0, 0.5) for i in range(25)]
tl = {"days": [tavan_day("2026-12-03", "2026-12-04", rows)]}
picks = {"picks": [{"d": "2026-11-01", "src": "komite", "n": f"K{i}", "sc": 1, "v": [1, 0, 0, 0, 0], "r": {"5": -4.0 if i < 30 else 1.0}, "b": {"5": -1.0}} for i in range(40)]}
mtf = {"days": [{"d": "2026-11-01", "r": [[f"K{i}", 50, 95 if i < 30 else 50, 0, 10, "x", 10, 2.0 if i < 30 else 6.0] for i in range(40)]}]}
with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    for n, o in (("tavan_live.json", tl), ("picks.json", picks), ("mtf_log.json", mtf)):
        (root / n).write_text(json.dumps(o), encoding="utf-8")
    fixed = datetime(2026, 12, 8, 20, 0, tzinfo=D.TR)
    D.run(str(site), root=root, now=fixed)
    out = json.loads((root / "ders_defteri.json").read_text(encoding="utf-8"))
    f = out["families"]["tavan_devam"]
    chk("tavan_devam ailesi: 50 gözlem, bulgular var", f["genel"]["n"] == 50 and f["bulgular"])
    chk("bulgu: yüksek oynaklık (ATR>%15) ve yüksek olasılık bandı fazla iddialı", any(b["s"] == "ATR>%15" and b["z"] < 0 for b in f["bulgular"]))
    ters = out["tersler"][0]
    chk("en güvenle yanılanlar: p>=%40 ve tavan olmayanlar, ertesi gün getirisiyle", ters["fam"] == "tavan_devam" and ters["yanilanSayi"] == 23 and ters["yanilan"][0]["p"] == 0.6 and ters["yanilan"][0]["ret"] == -3.0)
    k = out["families"]["komite5"]
    chk("komite: oynaklık ve haftalık skor dilimleri ve genel negatif fazla getiri", k["genel"]["n"] == 40 and k["genel"]["ex"] < 0 and any(s["s"] == "ATR<%3" for s in k["dilimler"]) and any(s["s"] == "haftalık ≥90" for s in k["dilimler"]))
    chk("özet: en fazla 8 madde, her biri metin + tekrar sayısı 1 + ilk görüldüğü gün", 0 < len(out["ozet"]) <= 8 and all(o["gun"] == 1 and o["ilk"] == "2026-12-08" and o["text"] for o in out["ozet"]))
    D.run(str(site), root=root, now=fixed)
    out2 = json.loads((root / "ders_defteri.json").read_text(encoding="utf-8"))
    chk("aynı gün ikinci çalışma tekrar sayısını artırmaz ve geçmiş tek kayıt", all(o["gun"] == 1 for o in out2["ozet"]) and len(out2["gecmis"]) == 1)
    D.run(str(site), root=root, now=datetime(2026, 12, 9, 20, 0, tzinfo=D.TR))
    out3 = json.loads((root / "ders_defteri.json").read_text(encoding="utf-8"))
    chk("ertesi gün aynı bulgu 2 gündür görülür, ilk gün korunur, geçmiş 2 kayıt", any(o["gun"] == 2 and o["ilk"] == "2026-12-08" for o in out3["ozet"]) and len(out3["gecmis"]) == 2)
    chk("site klasörüne kopyalanır", (site / "ders_defteri.json").exists())
with tempfile.TemporaryDirectory() as td:
    root = Path(td); site = root / "site"; site.mkdir()
    D.run(str(site), root=root)
    e = json.loads((root / "ders_defteri.json").read_text(encoding="utf-8"))
    chk("kayıt yokken boş ama geçerli çıktı (çökmez)", e["families"] == {} and e["tersler"] == [] and e["ozet"] == [])

sys.exit(0 if ok else 1)
