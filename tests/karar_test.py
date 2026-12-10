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
    chk("30 günden önce hüküm yok (toplanıyor, kalan 10 gün)", o["durum"] == "toplaniyor" and o["karar"] is None and o["kalanGun"] == 10)
    chk("kurallar ilk çalışmada mühürlendi", o["muhur"] == K.SEAL and o["baslangic"] == "2027-01-01")

with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(30, 0.35), r)
    chk("gerçek avantaj (alt dilim belirgin düşük) 30. günde TUTTU", o["durum"] == "tuttu" and o["karar"]["sonuc"] == "tuttu" and o["ozet"]["altFark"] >= 0.04)

with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(30, 0.0, seed=9), r)
    chk("gürültü (avantaj yok) 30. günde TUTTU demez", o["durum"] in ("tutmadi", "uzat") and o["durum"] != "tuttu")

with tempfile.TemporaryDirectory() as td:
    r = Path(td)
    o = run_case(make_days(30, 0.35), r)
    # hüküm verildikten sonra veri değişse de karar donar; mühür eşiği sonradan oynatılsa da okunmaz
    K.SEAL["minFark"] = 0.99
    o2 = run_case(make_days(36, 0.0, seed=5), r)
    chk("hüküm donar: sonraki kötü veri kararı değiştirmez", o2["durum"] == "tuttu" and o2["karar"]["gun"] == 30)
    chk("eşik sonradan oynatılamaz: dosyadaki mühür kullanılır", o2["muhur"]["minFark"] == 0.04)
    K.SEAL["minFark"] = 0.04

m_mid = {"gun": 30, "base": 0.43, "altN": 300, "altUp": 0.40, "altFark": 0.03, "farkOrt": 0.1, "farkSe": 0.1, "pozPay": 0.6}
chk("arada kalırsa tek seferlik uzatma, uzatma sonunda TUTMADI", K.judge(m_mid, K.SEAL) == "uzat" and K.judge({**m_mid, "gun": 45}, K.SEAL) == "tutmadi")
chk("pozitif gün payı düşükse güçlü fark bile TUTTU saymaz", K.judge({**m_mid, "altFark": 0.07, "pozPay": 0.5}, K.SEAL) != "tuttu")
chk("canlı kayıt yoksa sessizce atlar", K.run(Path(tempfile.mkdtemp())) == 0)

sys.exit(0 if ok else 1)
