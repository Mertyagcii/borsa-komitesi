"""veri_polisi.py: sıçrama, donmuş seri, bayatlık ve karne sapması denetimleri doğru uyarı veriyor mu (sentetik)."""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import veri_polisi as V

ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


def mk(dates_n=100, jump=False, frozen=False):
    ds = [date.fromordinal(date(2026, 6, 1).toordinal() + i).isoformat() for i in range(dates_n)]
    base = [100 + 0.1 * i for i in range(dates_n)]
    s1 = list(base)
    if jump:
        s1[-10] = s1[-11] * 2   # bölünme imzası
    s2 = list(base)
    if frozen:
        s2[-8:] = [s2[-8]] * 8
    return {"dates": ds, "stocks": {"A": {"c": s1}, "B": {"c": s2}}, "index": base}


today = date.fromisoformat(mk()["dates"][-1])
byid = lambda cs: {c["id"]: c for c in cs}
c0 = byid(V.checks(mk(), None, None, None, today))
chk("temiz veri: sıçrama ve donmuş seri uyarısı yok", c0["sicrama"]["durum"] == "tamam" and c0["donmus_seri"]["durum"] == "tamam")
c1 = byid(V.checks(mk(jump=True), None, None, None, today))
chk("bölünme imzalı sıçrama yakalanır", c1["sicrama"]["durum"] == "uyarı" and "A" in c1["sicrama"]["ayrinti"])
c2 = byid(V.checks(mk(frozen=True), None, None, None, today))
chk("8 gün donmuş seri sayılır", "1 hissede" in c2["donmus_seri"]["ayrinti"])
c3 = byid(V.checks(mk(), None, None, None, date.fromordinal(today.toordinal() + 14)))
chk("bayat fiyat verisi uyarı verir", c3["fiyat_tazelik"]["durum"] == "uyarı")
chk("uzun veri yoksa uyarı, rejim çeşitliliği bilinen sınır", c0["uzun_veri"]["durum"] == "uyarı" and c0["rejim_cesitliligi"]["durum"] == "bilinen sınır")
live_bad = {"h": {"5": {"origins": 6, "c80": 0.62}, "21": {"origins": 1, "c80": 0.2}}}
c4 = byid(V.checks(mk(), None, {"to": mk()["dates"][-1]}, live_bad, today))
chk("tahmin karnesi hedeften >10 puan sapınca uyarı (yalnız ≥4 hafta ölçülen ufuk)", c4["tahmin_karne"]["durum"] == "uyarı" and "5g" in c4["tahmin_karne"]["ayrinti"] and "21g" not in c4["tahmin_karne"]["ayrinti"])
live_ok = {"h": {"5": {"origins": 6, "c80": 0.78}}}
c5 = byid(V.checks(mk(), None, {"to": mk()["dates"][-1]}, live_ok, today))
chk("hedefe yakın karne tamam", c5["tahmin_karne"]["durum"] == "tamam" and c5["tahmin_tazelik"]["durum"] == "tamam")
live_long = {"h": {"5": {"origins": 6, "c80": 0.78}, "126": {"origins": 40, "c80": 0.2}, "252": {"origins": 30, "c80": 0.1}}}
c5b = byid(V.checks(mk(), None, {"to": mk()["dates"][-1]}, live_long, today))
chk("126g/252g kapsama: bağımsız pencere (başlangıç×5/ufuk) < 30 ise hüküm yok, 'ölçülemedi' yazılır (uyarı üretmez)", c5b["tahmin_karne"]["durum"] == "tamam" and "ölçülemedi" in c5b["tahmin_karne"]["ayrinti"] and "126g" in c5b["tahmin_karne"]["ayrinti"])
chk("hayatta kalma yanlılığı her zaman duyurulur", c0["hayatta_kalma"]["durum"] == "bilinen sınır")
# hayatta kalma göstergesi: evren endeksten hızlı büyüyorsa pozitif fark
n = 1000
idx = [1000 * (1.0004 ** i) for i in range(n)]
stk = {f"S{i}": {"c": [100 * (1.0010 ** t) for t in range(n)]} for i in range(30)}
sg = V.survivorship_gap({"stocks": stk, "index": idx})
chk(f"hayatta kalma göstergesi pozitif farkı bulur (evren %{sg[0]}, endeks %{sg[1]}, fark {sg[2]})" if sg else "hayatta kalma göstergesi hesaplandı", sg is not None and sg[2] > 10 and 3.5 < sg[3] < 4.5)
chk("kısa veride (<3 yıl) gösterge üretilmez", V.survivorship_gap({"stocks": {"A": {"c": [1.0] * 300}}, "index": [1.0] * 300}) is None)
long_ok = {"dates": [f"d{i}" for i in range(n)], "generated": "2026-11-03 07:00", "stocks": stk, "index": idx, "audit": {"jumps": []}}
c6 = byid(V.checks(mk(), long_ok, None, None, today))
chk("uzun veri varken hayatta kalma ayrıntısı sayısal üst sınırı içerir", "Üst sınır göstergesi" in c6["hayatta_kalma"]["ayrinti"] and "puan/yıl" in c6["hayatta_kalma"]["ayrinti"])
# koruma katmanı denetimleri
def dec(res, d, x5, shadow=None):
    return {"res": res, "d": d, "x5": x5, "shadow": shadow, "n": "A", "port": "p"}
days = [f"d{i}" for i in range(10)]
strict = {"ai": {"dec": [dec("ret", d, 3.0 + 0.1 * i) for i, d in enumerate(days)] + [dec("onay", d, -1.0 - 0.1 * i) for i, d in enumerate(days)]}}
c7 = byid(V.checks(mk(), None, None, None, today, ports=strict))
chk("reddedilenler onaylananlardan anlamlı iyiyse 'fazla katı' uyarısı", c7["supheci_karne"]["durum"] == "uyarı" and "fazla katı" in c7["supheci_karne"]["ayrinti"])
good = {"ai": {"dec": [dec("ret", d, -2.0 - 0.1 * i) for i, d in enumerate(days)] + [dec("onay", d, 1.0 + 0.1 * i) for i, d in enumerate(days)]}}
c8 = byid(V.checks(mk(), None, None, None, today, ports=good))
chk("denetçi isabetliyse (reddedilen daha kötü) tamam", c8["supheci_karne"]["durum"] == "tamam" and "reddedilen" in c8["supheci_karne"]["ayrinti"])
few = {"ai": {"dec": [dec("ret", "d1", 5.0), dec("onay", "d1", -5.0)]}}
c9 = byid(V.checks(mk(), None, None, None, today, ports=few))
chk("az örnekte hüküm verilmez (en az 8 gün)", c9["supheci_karne"]["durum"] == "tamam" and "henüz ölçülmedi" in c9["supheci_karne"]["ayrinti"])
chk("ai yoksa denetim eklenmez (eski kayıtla uyumlu)", "supheci_karne" not in byid(V.checks(mk(), None, None, None, today, ports={})))
cm = byid(V.checks(mk(), None, None, None, today, macro={"risk": {"vol_t": -0.66, "vol_fark": -1.7, "2+": {"vol20": 22.0}, "0-1": {"vol20": 23.7}}}))
chk("makro kalkan: oynaklık artışı kanıtsızsa 'bilinen sınır' (izleme modu)", cm["makro_kalkan"]["durum"] == "bilinen sınır" and "izleme" in cm["makro_kalkan"]["ayrinti"])
cm2 = byid(V.checks(mk(), None, None, None, today, macro={"risk": {"vol_t": 2.5, "vol_fark": 6.0, "2+": {"vol20": 30.0}, "0-1": {"vol20": 24.0}}}))
chk("makro kalkan: kanıt varsa tamam (etkin)", cm2["makro_kalkan"]["durum"] == "tamam" and "etkin" in cm2["makro_kalkan"]["ayrinti"])

# --- model kapısı: bayatlık, 'olcum' (ölçülemedi) durumu, ASCII/Türkçe yazım ---
kap = {"generated": "2026-12-22 02:50", "kapi": [], "alarm": [], "basarisiz": [], "kartlar": []}
ck = byid(V.checks(mk(), None, None, None, today, kapi=dict(kap, generated=today.isoformat() + " 02:50")))
chk("model_kapisi.json taze (≤ 2 gün) → tamam", ck["model_kapisi_tazelik"]["durum"] == "tamam")
cb = byid(V.checks(mk(), None, None, None, today, kapi=dict(kap, generated=date.fromordinal(today.toordinal() - 3).isoformat() + " 02:50")))
chk("model_kapisi.json 2 günden eskiyse uyarı", cb["model_kapisi_tazelik"]["durum"] == "uyarı" and "bayat" in cb["model_kapisi_tazelik"]["ayrinti"])
chk("model_kapisi.json 'generated' yoksa uyarı (sessiz geçmez)", byid(V.checks(mk(), None, None, None, today, kapi={"kapi": [], "alarm": []}))["model_kapisi_tazelik"]["durum"] == "uyarı")
def al(durum, onceki=None, ayr="x"):
    return dict(kap, generated=today.isoformat() + " 02:50", alarm=[{"id": "tavan_bozulma", "durum": durum, "onceki": onceki, "ayr": ayr}])
co = byid(V.checks(mk(), None, None, None, today, kapi=al("olcum", None, "ölçülemedi (önceki: yok); örnek yetersiz")))
chk("olcum + önceki yok: yeşil 'tamam' değil, 'bilinen sınır'", co["tavan_bozulma"]["durum"] == "bilinen sınır")
co2 = byid(V.checks(mk(), None, None, None, today, kapi=al("olcum", "alarm", "ölçülemedi (önceki: alarm); örnek yetersiz")))
chk("olcum + önceki alarm: eski alarm unutulmaz → uyarı", co2["tavan_bozulma"]["durum"] == "uyarı")
co3 = byid(V.checks(mk(), None, None, None, today, kapi=al("uyari", None, "oran 0,70")))
co4 = byid(V.checks(mk(), None, None, None, today, kapi=al("uyarı", None, "oran 0,70")))
chk("uyari (ASCII) ve uyarı (Türkçe) aynı okunur", co3["tavan_bozulma"]["durum"] == "uyarı" and co4["tavan_bozulma"]["durum"] == "uyarı" and V.durum_kodu("uyarı") == "uyari")
chk("durum tamam → tamam", byid(V.checks(mk(), None, None, None, today, kapi=al("tamam", None, "oran 1,0")))["tavan_bozulma"]["durum"] == "tamam")
sys.exit(0 if ok else 1)
