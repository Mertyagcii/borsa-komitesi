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


def kalibre_oran(days, lo):
    """BİLGİ amaçlı ikinci oran: kullanıcıya gösterilen (canlı düzeltilmiş) p'ye göre gerçek/iddia. Kayıtlarda gün başına "pc" = {ad: kalibre p} varsa (tavan_daily.py yazar; eski kayıtlarda yok -> atlanır).
    Aynı eşikler (p >= lo, >= 60 gözlem, >= 10 gün); yetmezse None. Alarm/uyarı durumu buna BAĞLI DEĞİLDİR (ham orana bağlıdır)."""
    xs, nd = [], set()
    for d in days:
        pc = d.get("pc") or {}
        hit = [(pc[x[0]], 1 if x[2] else 0) for x in d["res"] if x[0] in pc and pc[x[0]] >= lo]
        if hit:
            xs += hit; nd.add(d.get("d"))
    if len(xs) < 60 or len(nd) < 10:
        return None
    pred = sum(p for p, _ in xs) / len(xs)
    return round(sum(h for _, h in xs) / len(xs) / pred, 3) if pred else None


def drift(live, lo, label, onceki=None):
    """Son 30 çözülmüş gün: p >= lo olan tahminlerde iddia / gerçek. res satırı: [ad, p, tavan(0/1), ...].
    Durum HAM orana (kayıtlı model olasılığı) bağlıdır; 'kalibre_oran' yalnız bilgi. Örnek yetersizse durum 'olcum': önceki durum 'onceki' alanında taşınır."""
    days = [d for d in ((live or {}).get("days") or []) if d.get("res")][-30:]
    xs = [x for d in days for x in d["res"] if x[1] >= lo]
    nd = len({d.get("d") for d in days if any(x[1] >= lo for x in d["res"])})
    kal = kalibre_oran(days, lo)
    if len(xs) < 60 or nd < 10:
        return {"id": label, "durum": "olcum", "onceki": onceki, "kalibre_oran": kal, "ayr": f"ölçülemedi (önceki: {DURUM_TR.get(onceki, 'yok')}); örnek yetersiz ({len(xs)} gözlem / {nd} gün; en az 60 / 10)"}
    pred = sum(x[1] for x in xs) / len(xs)
    real = sum(1 for x in xs if x[2]) / len(xs)
    r = real / pred if pred else None
    if r is not None and (r < ORAN_ALARM_LO or r > ORAN_ALARM_HI):
        durum = "alarm"
    elif r is not None and r < ORAN_UYARI:
        durum = "uyari"
    elif onceki in ("uyari", "alarm") and r is not None and r <= ORAN_NORMAL:
        durum = "uyari"      # histerezis: toparlanma oran 0,85'i aşana kadar onaylanmaz
    else:
        durum = "tamam"
    return {"id": label, "durum": durum, "oran": round(r, 3) if r is not None else None, "kalibre_oran": kal,
            "ayr": f"son {len(days)} günde iddia %{pred * 100:.0f}, gerçek %{real * 100:.0f} (oran {r:.2f}; {len(xs)} gözlem)" + (f"; kalibre oran {kal:.2f}" if kal is not None else "")}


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
    for a in al:
        print(a["id"], a["durum"], a["ayr"])
        if a["durum"] != "olcum":          # ölçüm yetersizse önceki durum korunur
            hist["alarm"][a["id"]] = a["durum"]
    (HERE / "model_gecmis.json").write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (HERE / "model_kapisi.json").write_text(json.dumps({"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "kapi": out, "alarm": al, "basarisiz": failed, "kartlar": kart}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    {"snapshot": snapshot, "compare": compare}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
