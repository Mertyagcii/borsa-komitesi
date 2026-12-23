"""Model kapısı + bozulma alarmı (eğitim hattının güvenlik ağı; kendi kendini DEĞİŞTİRMEZ, yalnız kötüleşen yeni modeli yayına almaz ve kaydı tutar).
Kullanım (research.yml): eğitimden ÖNCE `python model_kapisi.py snapshot`, eğitimden SONRA `python model_kapisi.py compare`.
1) Kapı: yeni model, önceki (şampiyon) modele göre AUC'de > 0,05 ya da Brier becerisinde > 0,05 puan kötüleşirse ya da örnek sayısı %40'tan fazla azalırsa önceki model korunur.
   Gün-gün aynı örnek üzerinde karşılaştırma mümkün değil (veri penceresi kayar): bu bir ANLAMLI KÖTÜLEŞME kapısıdır, "daha iyi" kanıtı değildir; terfi/ret kararları model_gecmis.json'a yazılır.
   Kümülatif bozulma: ayrıca sabit referans = son 14 günde KABUL edilmiş (terfi/ilk/değişmedi) modellerin AUC MEDYANI (model_gecmis.json; en iyisi değil, tek şanslı gün çıtayı şişirmesin); yeni AUC referanstan > 0,08 kötüyse de reddedilir. gunici_model (AUC ~0,53, anlamsız) bu kümülatif kapıdan muaftır.
   Brier becerisi TEK alandan okunur (brierSkillCal > brierSkill > brier/brierBase); eski ve yeni model farklı alana dayanıyorsa (alan değişim günü) beceri karşılaştırması atlanır.
   yon_model çoklu hedefli: kapı D hedefinin AUC'sine ve Brier becerisine (1 − brier/brierBase; JSON'da brierSkill yok, brier/brierBase var) bakar; örnek sayısı üst düzey "rows" alanından.
2) Bozulma alarmı (TEK TANIM; yarin_plani.js ve veri_polisi.py aynı durumu okur): canlı kayıtlarda (tavan, tavan öncesi) son 30 gün, yüksek bantta oran = gerçek/iddia. Yeterli örnek (>=60 gözlem, >=10 gün) varsa
   oran <0,75 → 'uyari'; <0,6 ya da >1,6 → 'alarm'; yoksa 'tamam'. Histerezis: önceki durum uyari/alarm ise oran 0,85'in ÜSTÜNE çıkana kadar normale dönülmez (en az 'uyari' kalır). Önceki durum model_gecmis.json["alarm"]'da tutulur.
   Durum HAM orana (kayıtlı model olasılığı) bağlıdır; kullanıcıya gösterilen düzeltilmiş p için 'kalibre_oran' (kayıtlarda gün başına "pc") yalnız BİLGİ olarak yazılır.
   Evren: günde 'dis' listesi (tavan_daily.py; eğitim evreni dışı adaylar) varsa durum yalnız evren İÇİ gözlemlere bağlıdır; evren dışı oran 'oran_dis' (bilgi). Gölge p2 (tavan durumuna göre ayrı kalibre) 'oran_p2' (bilgi);
   terfi izi model_gecmis.json["p2"] ve 'p2_seri'/'p2_terfi_uygun' (>=10 gün üst üste p2 oranı >= 0,85 ve ham orandan iyi; geçiş kararı kullanıcıda).
   Örnek yetersizse durum 'olcum': önceki durum 'onceki' alanında taşınır, metin "ölçülemedi (önceki: X)"; tüketiciler eski alarmı unutmaz, yeşil 'tamam' yazmaz.
Çıktı: model_kapisi.json (veri_polisi.py okur), model_gecmis.json (günlük eğitim izi: AUC/beceri/örnek)."""
import json
import shutil
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
CH = HERE / "cache" / "champ"
MODELS = ["tavan_model", "tavan_onset", "yon_model", "gunici_model"]
TR = timezone(timedelta(hours=3))
AUC_TOL, SKILL_TOL, N_FLOOR = 0.05, 0.05, 0.60
REF_TOL, REF_GUN = 0.08, 14          # sabit referans: son 14 günde kabul edilmiş modellerin AUC MEDYANI; bundan >0,08 kötü yeni model reddedilir
REF_MUAF = {"gunici_model"}          # AUC ~0,53 (şansa yakın): kümülatif referans anlamsız, yalnız günlük kapı uygulanır
ORAN_UYARI, ORAN_ALARM_LO, ORAN_ALARM_HI, ORAN_NORMAL = 0.75, 0.60, 1.60, 0.85
DURUM_TR = {"tamam": "tamam", "uyari": "uyarı", "alarm": "alarm"}      # kod ASCII ('uyari'), ekran metni Türkçe


def rd(p):
    p = Path(p)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else None
    except Exception:
        return None


def beceri(w):
    """Kapının baktığı TEK Brier becerisi alanı: (değer, alan). Öncelik: brierSkillCal (kullanıcıya gösterilen kalibre olasılık) > brierSkill > brier/brierBase'ten türetilmiş.
    Alan adı da döner: eski ve yeni model farklı alana dayanıyorsa (alan değişim günü) beceri karşılaştırması atlanır (elma-armut karşılaştırılmaz)."""
    for k in ("brierSkillCal", "brierSkill"):
        if w.get(k) is not None:
            return w[k], k
    if w.get("brier") and w.get("brierBase"):
        return 1 - w["brier"] / w["brierBase"], "brier"
    return None, None


def metr(j):
    """Model JSON'larından ortak ölçüler: (auc, beceri, n). yon_model farklı yapıda (çoklu hedef): oradan D hedefinin AUC'si alınır."""
    if not j:
        return None
    w = j.get("wf")
    if w and w.get("auc") is not None:
        skill, alan = beceri(w)
        return {"auc": w["auc"], "skill": skill, "alan": alan, "n": w.get("n")}
    m = j.get("models")
    if isinstance(m, dict):
        d = m.get("D") or m.get("d")
        if isinstance(d, dict) and d.get("auc") is not None:
            skill, alan = beceri(d)
            return {"auc": d["auc"], "skill": skill, "alan": alan, "n": d.get("n") or j.get("rows")}
    return None


def snapshot():
    CH.mkdir(parents=True, exist_ok=True)
    (HERE / "cache").mkdir(exist_ok=True); (HERE / "cache" / "basarisiz.txt").write_text("", encoding="utf-8")   # bu çalışmanın başarısız adımları sıfırlanır
    for n in MODELS:
        p = HERE / (n + ".json")
        if p.exists():
            shutil.copy2(p, CH / (n + ".json"))
    print("şampiyon modeller kaydedildi")


def referans(rows, model, today, gun=REF_GUN):
    """Son `gun` günde (bugün hariç) KABUL edilmiş (terfi/ilk/degismedi) kayıtların AUC MEDYANI (en iyisi değil: tek şanslı gün çıtayı şişirmez); yoksa None.
    REF_MUAF modelleri (gunici_model: AUC ~0,53, anlamsız) kümülatif kapıdan muaftır."""
    if model in REF_MUAF:
        return None
    try:
        lim = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=gun)).strftime("%Y-%m-%d")
    except Exception:
        return None
    a = [r["auc"] for r in rows if r.get("model") == model and r.get("d") != today and r.get("d", "") >= lim and r.get("karar") in ("terfi", "ilk", "degismedi") and r.get("auc") is not None]
    return statistics.median(a) if a else None


def decide(old, new, ref=None):
    """(karar, neden). karar: 'terfi' | 'korundu' (yeni reddedildi) | 'degismedi' | 'ilk'."""
    if not new:
        return "degismedi", "yeni model üretilmedi (veri/önbellek yok); mevcut korunur"
    if not old:
        return "ilk", "önceki model yok"
    if old.get("generated") == new.get("generated"):
        return "degismedi", "bu çalışmada yeniden eğitilmedi"
    mo, mn = metr(old), metr(new)
    if not mo or not mn:
        return "terfi", "ölçüler karşılaştırılamadı (biçim farkı)"
    why = []
    if mo["auc"] is not None and mn["auc"] is not None and mn["auc"] < mo["auc"] - AUC_TOL:
        why.append(f"AUC {mo['auc']:.3f} → {mn['auc']:.3f}")
    if mo.get("skill") is not None and mn.get("skill") is not None and mo.get("alan") == mn.get("alan") and mn["skill"] < mo["skill"] - SKILL_TOL:   # alan değişim gününde beceri karşılaştırması atlanır
        why.append(f"Brier becerisi {mo['skill']:.3f} → {mn['skill']:.3f}")
    if mo.get("n") and mn.get("n") and mn["n"] < N_FLOOR * mo["n"]:
        why.append(f"örnek {mo['n']} → {mn['n']}")
    if ref is not None and mn["auc"] is not None and mn["auc"] < ref - REF_TOL and not any(w.startswith("AUC") for w in why):
        why.append(f"AUC {mn['auc']:.3f}, son {REF_GUN} gün medyanı {ref:.3f} (kümülatif düşüş > {REF_TOL})")
    if why:
        return "korundu", "anlamlı kötüleşme: " + "; ".join(why)
    return "terfi", "kötüleşme yok"


P2_ESIK, P2_GUN = 0.85, 10     # gölge p2 terfi kuralı: p2 oranı en az 10 gün üst üste >= 0,85 VE ham orandan iyiyse (1'e daha yakın) gösterilen p'ye geçirilmesi önerilir (karar kullanıcıda; otomatik geçiş YOK)


def gozlemler(days):
    """Çözülmüş günlerden düz gözlem listesi. Alanlar: pm (kayıtlı model p), hit, dis (evren dışı mı; günde 'dis' listesi yoksa hepsi evren İÇİ sayılır), pc (gösterilen düzeltilmiş p),
    p2 (gölge, tavan durumuna göre ayrı kalibre p). res satırı: [ad, p, tavan(0/1), ...]."""
    out = []
    for d in days:
        dis, pc, p2 = set(d.get("dis") or []), d.get("pc") or {}, d.get("p2") or {}
        for x in d["res"]:
            out.append({"d": d.get("d"), "pm": x[1], "hit": 1 if x[2] else 0, "dis": x[0] in dis, "pc": pc.get(x[0]), "p2": p2.get(x[0])})
    return out


def oran_of(obs, key, lo, min_n=60, min_d=10):
    """obs içinde obs[key] >= lo olanlarda gerçek/iddia oranı (iddia = key ortalaması); örnek yetersizse (min_n gözlem, min_d gün) ya da alan yoksa None."""
    xs = [o for o in obs if o[key] is not None and o[key] >= lo]
    if len(xs) < min_n or len({o["d"] for o in xs}) < min_d:
        return None
    pred = sum(o[key] for o in xs) / len(xs)
    return round(sum(o["hit"] for o in xs) / len(xs) / pred, 3) if pred else None


def kalibre_oran(days, lo):
    """BİLGİ amaçlı ikinci oran: kullanıcıya gösterilen (canlı düzeltilmiş) p'ye göre gerçek/iddia, evren İÇİ gözlemlerde. Kayıtlarda gün başına "pc" = {ad: kalibre p} varsa (tavan_daily.py yazar; eski kayıtlarda yok -> atlanır).
    Aynı eşikler (p >= lo, >= 60 gözlem, >= 10 gün); yetmezse None. Alarm/uyarı durumu buna BAĞLI DEĞİLDİR (ham orana bağlıdır)."""
    return oran_of([o for o in gozlemler(days) if not o["dis"]], "pc", lo)


def p2_seri(rows, esik=P2_ESIK):
    """Terfi kuralı için: en son günden geriye, art arda kaç gün p2 oranı >= esik ve ham orandan iyi (1'e daha yakın). rows: [{"d", "p2", "ham"}] artan tarih."""
    n = 0
    for r in reversed(rows):
        p2, ham = r.get("p2"), r.get("ham")
        if p2 is None or ham is None or p2 < esik or abs(p2 - 1) >= abs(ham - 1):
            break
        n += 1
    return n


def drift(live, lo, label, onceki=None):
    """Son 30 çözülmüş gün: p >= lo olan tahminlerde iddia / gerçek. res satırı: [ad, p, tavan(0/1), ...].
    Durum HAM orana (kayıtlı model olasılığı) ve EVREN İÇİ gözlemlere bağlıdır (günde 'dis' listesi varsa evren dışı adaylar durum hesabına girmez); 'oran_dis' (evren dışı), 'kalibre_oran' ve 'oran_p2' (gölge) yalnız bilgi.
    Örnek yetersizse durum 'olcum': önceki durum 'onceki' alanında taşınır."""
    days = [d for d in ((live or {}).get("days") or []) if d.get("res")][-30:]
    obs = gozlemler(days)
    ici = [o for o in obs if not o["dis"]]
    xs = [o for o in ici if o["pm"] >= lo]
    nd = len({o["d"] for o in xs})
    kal = kalibre_oran(days, lo)
    o_p2 = oran_of(ici, "p2", lo)
    o_dis = oran_of([o for o in obs if o["dis"]], "pm", lo, 30, 5)      # evren dışı: daha az gözlem olur, gevşek eşik (bilgi)
    n_dis = sum(1 for o in obs if o["dis"] and o["pm"] >= lo)
    bilgi = {"kalibre_oran": kal, "oran_p2": o_p2, "oran_dis": o_dis, "n_ici": len(xs), "n_dis": n_dis}
    if len(xs) < 60 or nd < 10:
        return {"id": label, "durum": "olcum", "onceki": onceki, **bilgi, "ayr": f"ölçülemedi (önceki: {DURUM_TR.get(onceki, 'yok')}); örnek yetersiz ({len(xs)} gözlem / {nd} gün; en az 60 / 10)"}
    pred = sum(o["pm"] for o in xs) / len(xs)
    real = sum(o["hit"] for o in xs) / len(xs)
    r = real / pred if pred else None
    if r is not None and (r < ORAN_ALARM_LO or r > ORAN_ALARM_HI):
        durum = "alarm"
    elif r is not None and r < ORAN_UYARI:
        durum = "uyari"
    elif onceki in ("uyari", "alarm") and r is not None and r <= ORAN_NORMAL:
        durum = "uyari"      # histerezis: toparlanma oran 0,85'i aşana kadar onaylanmaz
    else:
        durum = "tamam"
    return {"id": label, "durum": durum, "oran": round(r, 3) if r is not None else None, **bilgi,
            "ayr": f"son {len(days)} günde iddia %{pred * 100:.0f}, gerçek %{real * 100:.0f} (oran {r:.2f}; {len(xs)} gözlem" + (", yalnız evren içi" if n_dis else "") + ")" + (f"; kalibre oran {kal:.2f}" if kal is not None else "")
                   + (f"; p2 oranı {o_p2:.2f}" if o_p2 is not None else "") + (f"; evren dışı oran {o_dis:.2f} ({n_dis} gözlem)" if o_dis is not None else "")}


def compare():
    hist = rd(HERE / "model_gecmis.json") or {"rows": []}
    today = datetime.now(TR).strftime("%Y-%m-%d")
    out = []
    for n in MODELS:
        cur, old = rd(HERE / (n + ".json")), rd(CH / (n + ".json"))
        karar, why = decide(old, cur, referans(hist["rows"], n, today))
        if karar == "korundu":
            shutil.copy2(CH / (n + ".json"), HERE / (n + ".json"))
        m = metr(cur if karar != "korundu" else old) or {}
        mn = metr(cur) or {}
        out.append({"model": n, "karar": karar, "neden": why})
        hist["rows"] = [r for r in hist["rows"] if not (r["d"] == today and r["model"] == n)]
        hist["rows"].append({"d": today, "model": n, "karar": karar, "auc": mn.get("auc"), "skill": mn.get("skill"), "n": mn.get("n"), "dataTo": (cur or {}).get("dataTo")})
        print(n, karar, "-", why)
    hist["rows"] = hist["rows"][-800:]
    (HERE / "model_gecmis.json").write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    bf = HERE / "cache" / "basarisiz.txt"
    failed = sorted(set(x.strip() for x in bf.read_text(encoding="utf-8").splitlines() if x.strip())) if bf.exists() else []
    kart = []
    for n in MODELS:
        j = rd(HERE / (n + ".json")) or {}; mm = metr(j) or {}
        kart.append({"model": n, "dataTo": j.get("dataTo"), "stocks": j.get("stocks"), "days": j.get("days"), "source": j.get("source"), "auc": mm.get("auc"), "n": mm.get("n")})
    prev = hist.get("alarm") or {}
    al = [drift(rd(HERE / "tavan_live.json"), 0.20, "tavan_bozulma", prev.get("tavan_bozulma")), drift(rd(HERE / "tavan_onset_live.json"), 0.12, "onset_bozulma", prev.get("onset_bozulma"))]
    hist["alarm"] = dict(prev)
    ta = al[0]                          # gölge p2 terfi izi (yalnız tavan): günlük [p2 oranı, ham oran]; 10 gün üst üste >= 0,85 ve ham orandan iyiyse 'p2_terfi_uygun' (karar kullanıcıda)
    ph = [r for r in hist.get("p2", []) if r.get("d") != today]
    if ta.get("oran_p2") is not None and ta.get("oran") is not None:
        ph.append({"d": today, "p2": ta["oran_p2"], "ham": ta["oran"]})
    hist["p2"] = ph[-60:]
    ta["p2_seri"] = p2_seri(hist["p2"]); ta["p2_terfi_uygun"] = ta["p2_seri"] >= P2_GUN
    for a in al:
        print(a["id"], a["durum"], a["ayr"])
        if a["durum"] != "olcum":          # ölçüm yetersizse önceki durum korunur
            hist["alarm"][a["id"]] = a["durum"]
    (HERE / "model_gecmis.json").write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (HERE / "model_kapisi.json").write_text(json.dumps({"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "kapi": out, "alarm": al, "basarisiz": failed, "kartlar": kart}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    {"snapshot": snapshot, "compare": compare}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
