"""Gün içi karar kapısı testleri: kural önceden mühürlü, gerçek avantaj TUTTU, gürültü TUTMADI, erken hüküm yok, arada tek uzatma, hüküm donar, eşik sonradan oynatılamaz."""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import gunici_karar as K

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


def make_days(n, edge, seed=3, per=60):
    """edge: düşük puanlı hisselerin yükseliş olasılığındaki indirim. Her gün 'per' hisse, p = 0,30..0,60."""
    rng = np.random.default_rng(seed)
    days = []
    for d in range(n):
        ps = np.linspace(0.30, 0.60, per)
        res = []
        for i, p in enumerate(ps):
            up_p = 0.45 - edge * (1 - (p - 0.30) / 0.30)
            r = float(rng.normal(0.4 if rng.random() < up_p else -0.7, 0.5))
            res.append([f"H{i}", round(float(p), 4), round(r, 3)])
        days.append({"d": f"2027-01-{d + 1:02d}" if d < 31 else f"2027-02-{d - 30:02d}", "p": [], "res": res})
    return days


def run_case(days, root):
    (root / "gunici_live.json").write_text(json.dumps({"days": days}), encoding="utf-8")
    K.run(root)
    return json.loads((root / "gunici_karar.json").read_text(encoding="utf-8"))


with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(20, 0.35), r)
    chk("60 günden önce hüküm yok (toplanıyor, kalan 40 gün)", o["durum"] == "toplaniyor" and o["karar"] is None and o["kalanGun"] == 40)
    chk("kurallar ilk çalışmada mühürlendi", o["muhur"] == K.SEAL and o["baslangic"] == "2027-01-01")

with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(60, 0.35), r)
    chk("gerçek avantaj (alt dilim belirgin düşük) 60. günde TUTTU", o["durum"] == "tuttu" and o["karar"]["sonuc"] == "tuttu" and o["ozet"]["altFark"] >= 0.04)

with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(60, 0.0, seed=9), r)
    chk("gürültü (avantaj yok) 60. günde TUTTU demez", o["durum"] in ("tutmadi", "uzat") and o["durum"] != "tuttu")

with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(60, 0.35), r)
    # hüküm verildikten sonra veri değişse de karar donar; mühür eşiği sonradan oynatılsa da okunmaz
    K.SEAL["minFark"] = 0.99
    o2 = run_case(make_days(66, 0.0, seed=5), r)
    chk("hüküm donar: sonraki kötü veri kararı değiştirmez", o2["durum"] == "tuttu" and o2["karar"]["gun"] == 60)
    chk("eşik sonradan oynatılamaz: dosyadaki mühür kullanılır", o2["muhur"]["minFark"] == 0.04)
    K.SEAL["minFark"] = 0.04

m_mid = {"gun": 60, "base": 0.43, "altN": 300, "altUp": 0.40, "altFark": 0.03, "farkOrt": 0.1, "farkSe": 0.1, "pozPay": 0.6}
chk("arada kalırsa tek seferlik uzatma, uzatma sonunda TUTMADI", K.judge(m_mid, K.SEAL) == "uzat" and K.judge({**m_mid, "gun": 75}, K.SEAL) == "tutmadi")
chk("pozitif gün payı düşükse güçlü fark bile TUTTU saymaz", K.judge({**m_mid, "altFark": 0.07, "pozPay": 0.5}, K.SEAL) != "tuttu")
chk("gün-kümeli SE: güçlü nokta tahmini ama anlamsız (t < 1,645) fark TUTTU sayılmaz", K.judge({**m_mid, "altFark": 0.07, "pozPay": 0.7, "altFarkSe": 0.08}, K.SEAL) != "tuttu" and K.judge({**m_mid, "altFark": 0.07, "pozPay": 0.7, "altFarkSe": 0.02, "farkSe": 0.01}, K.SEAL) == "tuttu")
chk("mühür 60 gün (güç artırımı)", K.SEAL["gun"] == 60)
with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(60, 0.35), r)
    chk("metrikte gün-kümeli SE alanı var ve pozitif", o["ozet"].get("altFarkSe") and o["ozet"]["altFarkSe"] > 0)
with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    (r / "gunici_karar.json").write_text(json.dumps({"baslangic": "2027-01-01", "muhur": {**K.SEAL, "gun": 30}, "karar": None}), encoding="utf-8")
    o = run_case(make_days(35, 0.35), r)
    chk("eski 30 günlük mühür, hüküm öncesi 60'a yükseltilir; başlangıç tarihi korunur, 35. günde hüküm yok", o["muhur"]["gun"] == 60 and o["baslangic"] == "2027-01-01" and o["durum"] == "toplaniyor" and o["kalanGun"] == 25 and o.get("muhurNot"))
chk("canlı kayıt yoksa sessizce atlar", K.run(Path(tempfile.mkdtemp())) == 0)

sys.exit(0 if ok else 1)
