import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import model_kapisi as K

bad = []
def chk(ad, ok):
    print(("OK   " if ok else "HATA ") + ad)
    if not ok: bad.append(ad)

old = {"generated": "a", "wf": {"auc": 0.83, "brier": 0.021, "brierBase": 0.0236, "n": 100000}}
chk("kapı: ilk model terfi", K.decide(None, old)[0] == "ilk")
chk("kapı: yeniden eğitilmediyse değişmedi", K.decide(old, dict(old))[0] == "degismedi")
chk("kapı: üretilmediyse değişmedi", K.decide(old, None)[0] == "degismedi")
good = {"generated": "b", "wf": {"auc": 0.81, "brier": 0.0212, "brierBase": 0.0236, "n": 95000}}
chk("kapı: küçük düşüş terfi (veri penceresi kayar)", K.decide(old, good)[0] == "terfi")
worse = {"generated": "b", "wf": {"auc": 0.70, "brier": 0.0236, "brierBase": 0.0236, "n": 100000}}
chk("kapı: AUC 0,05'ten fazla düşerse önceki korunur", K.decide(old, worse)[0] == "korundu")
small = {"generated": "b", "wf": {"auc": 0.83, "brier": 0.021, "brierBase": 0.0236, "n": 30000}}
chk("kapı: örnek %40'tan fazla azalırsa önceki korunur", K.decide(old, small)[0] == "korundu")

def live(pred, hit, ndays=12, per=10):
    return {"days": [{"d": str(i), "res": [["X%d" % j, pred, 1 if j < hit else 0] for j in range(per)]} for i in range(ndays)]}
chk("alarm: az örnekte ölçüm (hüküm yok)", K.drift(live(0.4, 4, ndays=3), 0.2, "t")["durum"] == "olcum")
chk("alarm: iddia/gerçek 0,25 → alarm", K.drift(live(0.4, 1), 0.2, "t")["durum"] == "alarm")
chk("alarm: kalibre → tamam", K.drift(live(0.4, 4), 0.2, "t")["durum"] == "tamam")
chk("alarm: çekingen (oran >1,6) → alarm", K.drift(live(0.2, 5), 0.2, "t")["durum"] == "alarm")
# --- oran tabanlı tek tanım: <0,75 uyarı, <0,6 / >1,6 alarm, histerezis 0,85 ---
chk("alarm: oran 0,70 → uyari", K.drift(live(0.5, 7, per=20), 0.2, "t")["durum"] == "uyari")
chk("alarm: oran 0,50 → alarm", K.drift(live(0.5, 5, per=20), 0.2, "t")["durum"] == "alarm")
chk("histerezis: oran 0,80 ve önceki normal → tamam", K.drift(live(0.5, 8, per=20), 0.2, "t", "tamam")["durum"] == "tamam")
chk("histerezis: oran 0,80 ve önceki alarm → uyari (normale dönmez)", K.drift(live(0.5, 8, per=20), 0.2, "t", "alarm")["durum"] == "uyari")
chk("histerezis: oran 0,80 ve önceki uyari → uyari", K.drift(live(0.5, 8, per=20), 0.2, "t", "uyari")["durum"] == "uyari")
chk("histerezis: oran 0,90 ve önceki alarm → tamam", K.drift(live(0.5, 9, per=20), 0.2, "t", "alarm")["durum"] == "tamam")
chk("alarm: oran çıktıda", K.drift(live(0.4, 4), 0.2, "t").get("oran") == 1.0)

# --- sabit referans (kümülatif bozulma) ---
def rows(*a):
    return [{"d": d, "model": "m", "karar": k, "auc": v} for d, k, v in a]
R = rows(("2026-12-10", "terfi", 0.83), ("2026-12-15", "terfi", 0.80), ("2026-12-16", "korundu", 0.95), ("2026-11-01", "terfi", 0.99), ("2026-12-22", "terfi", 0.70))
chk("referans: son 14 gün kabul edilenlerin medyanı (eski/reddedilen/bugün hariç)", abs(K.referans(R, "m", "2026-12-22") - 0.815) < 1e-12)
chk("referans: kayıt yoksa None", K.referans([], "m", "2026-12-22") is None)
chk("referans: başka model karışmaz", K.referans(R, "x", "2026-12-22") is None)
a1 = {"generated": "a", "wf": {"auc": 0.80, "n": 100}}
slide = {"generated": "b", "wf": {"auc": 0.76, "n": 100}}   # öncekinden yalnız 0,04 kötü (a kuralı geçer)
chk("kapı: adım adım kayma referanssız terfi", K.decide(a1, slide)[0] == "terfi")
chk("kapı: referanstan >0,08 kötü (öncekine göre küçük düşüş) → korundu", K.decide(a1, slide, ref=0.85)[0] == "korundu")
chk("kapı: referanstan 0,08 içinde → terfi", K.decide(a1, slide, ref=0.83)[0] == "terfi")
chk("kapı: ret nedeninde referans geçer", "medyan" in K.decide(a1, slide, ref=0.85)[1])

# --- yon_model: D hedefi Brier becerisi (brierSkill yok; brier/brierBase'ten türetilir) ---
yon = {"generated": "a", "rows": 121477, "models": {"D": {"auc": 0.6234, "brier": 0.1688, "brierBase": 0.175}}}
my = K.metr(yon)
chk("yon_model: beceri brier/brierBase'ten hesaplanır", my and my["skill"] is not None and abs(my["skill"] - (1 - 0.1688 / 0.175)) < 1e-9)
chk("yon_model: örnek sayısı üst düzey rows", my and my["n"] == 121477)
yon_kotu = {"generated": "b", "rows": 121477, "models": {"D": {"auc": 0.62, "brier": 0.176, "brierBase": 0.175}}}
chk("yon_model: Brier becerisi 0,05 düşerse (AUC aynı) → korundu", K.decide({"generated": "a", "rows": 100, "models": {"D": {"auc": 0.62, "brier": 0.1, "brierBase": 0.175}}}, yon_kotu)[0] == "korundu")

# --- referans: MEDYAN (en iyi değil); gunici_model muaf ---
R2 = rows(("2026-12-08", "terfi", 0.90), ("2026-12-10", "terfi", 0.80), ("2026-12-12", "ilk", 0.78), ("2026-12-14", "degismedi", 0.79), ("2026-12-15", "terfi", 0.81))
chk("referans: son 14 gün kabul edilenlerin MEDYANI (tek şanslı 0,90 çıtayı şişirmez)", abs(K.referans(R2, "m", "2026-12-22") - 0.80) < 1e-12)
chk("referans: gunici_model kümülatif kapıdan muaf (None)", K.referans([dict(r, model="gunici_model") for r in R2], "gunici_model", "2026-12-22") is None)

# --- Brier becerisi: tek alan; alan değişim gününde karşılaştırma atlanır ---
eski_ham = {"generated": "a", "wf": {"auc": 0.77, "n": 1000, "brier": 0.040, "brierBase": 0.050, "brierSkill": 0.20}}                         # eski onset biçimi: yalnız brierSkill
yeni_cal = {"generated": "b", "wf": {"auc": 0.77, "n": 1000, "brier": 0.049, "brierBase": 0.050, "brierSkill": 0.02, "brierSkillCal": 0.03}}   # yeni biçim: brierSkillCal öncelikli
chk("beceri alanı: brierSkillCal > brierSkill > brier/brierBase", K.metr(yeni_cal)["alan"] == "brierSkillCal" and K.metr(eski_ham)["alan"] == "brierSkill" and K.metr(old)["alan"] == "brier")
chk("beceri alanı değişim günü: skill farkı büyük olsa da karşılaştırma atlanır → terfi", K.decide(eski_ham, yeni_cal)[0] == "terfi")
yeni_kotu = {"generated": "c", "wf": {"auc": 0.77, "n": 1000, "brierSkillCal": -0.10}}
chk("aynı alan: brierSkillCal 0,05'ten fazla düşerse → korundu", K.decide(yeni_cal, yeni_kotu)[0] == "korundu")

# --- canlı kayıtta 'pc' (gösterilen düzeltilmiş p) varsa kalibre oran bilgi olarak çıkar; durum HAM orana bağlı kalır ---
def live_pc(pm, pc, hit, ndays=12, per=10):
    return {"days": [{"d": str(i), "res": [["X%d" % j, pm, 1 if j < hit else 0] for j in range(per)], "pc": {"X%d" % j: pc for j in range(per)}} for i in range(ndays)]}
dr = K.drift(live_pc(0.4, 0.25, 1), 0.2, "t")         # ham: iddia 0,4 gerçek 0,1 -> oran 0,25 (alarm); kalibre: iddia 0,25 gerçek 0,1 -> 0,4
chk("kalibre oran: ham oran alarm verir, kalibre oran yalnız bilgi (0,40)", dr["durum"] == "alarm" and dr["oran"] == 0.25 and dr["kalibre_oran"] == 0.4 and "kalibre oran 0.40" in dr["ayr"])
dr2 = K.drift(live_pc(0.4, 0.1, 4), 0.2, "t")         # ham oran 1,0 (tamam); kalibre: iddia 0,1 (< 0,2 eşiği) -> kalibre örnek yok
chk("kalibre oran: eşik altı kalibre p örnek vermezse None; durum ham orana göre tamam", dr2["durum"] == "tamam" and dr2["kalibre_oran"] is None)
chk("kalibre oran: eski kayıtlarda (pc yok) atlanır, çökmez", K.drift(live(0.4, 4), 0.2, "t")["kalibre_oran"] is None)
# --- olcum: önceki durum taşınır ve ayrı gösterilir ---
ol = K.drift(live(0.4, 4, ndays=3), 0.2, "t", "alarm")
chk("olcum: önceki durum taşınır ('onceki'), metin 'ölçülemedi (önceki: alarm)'", ol["durum"] == "olcum" and ol["onceki"] == "alarm" and "ölçülemedi (önceki: alarm)" in ol["ayr"])
chk("olcum: önceki uyari -> ekranda 'uyarı'; önceki yok -> 'yok'", "önceki: uyarı" in K.drift(live(0.4, 4, ndays=3), 0.2, "t", "uyari")["ayr"] and "önceki: yok" in K.drift(live(0.4, 4, ndays=3), 0.2, "t")["ayr"])
sys.exit(1 if bad else 0)
