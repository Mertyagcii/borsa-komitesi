"""Model kapısı + bozulma alarmı (eğitim hattının güvenlik ağı; kendi kendini DEĞİŞTİRMEZ, yalnız kötüleşen yeni modeli yayına almaz ve kaydı tutar).
Kullanım (research.yml): eğitimden ÖNCE `python model_kapisi.py snapshot`, eğitimden SONRA `python model_kapisi.py compare`.
1) Kapı: yeni model, önceki (şampiyon) modele göre AUC'de > 0,05 ya da Brier becerisinde > 0,05 puan kötüleşirse ya da örnek sayısı %40'tan fazla azalırsa önceki model korunur.
   Gün-gün aynı örnek üzerinde karşılaştırma mümkün değil (veri penceresi kayar): bu bir ANLAMLI KÖTÜLEŞME kapısıdır, "daha iyi" kanıtı değildir; terfi/ret kararları model_gecmis.json'a yazılır.
2) Bozulma alarmı: canlı kayıtlarda (tavan, tavan öncesi) son 30 gün, yüksek bantta iddia/gerçek oranı. Yeterli örnek (>=60 gözlem, >=10 gün) varsa oran <0,6 ya da >1,6 ise alarm.
Çıktı: model_kapisi.json (veri_polisi.py okur), model_gecmis.json (günlük eğitim izi: AUC/beceri/örnek)."""
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
CH = HERE / "cache" / "champ"
MODELS = ["tavan_model", "tavan_onset", "yon_model", "gunici_model"]
TR = timezone(timedelta(hours=3))
AUC_TOL, SKILL_TOL, N_FLOOR = 0.05, 0.05, 0.60


def rd(p):
    p = Path(p)
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else None
    except Exception:
        return None


def metr(j):
    """Model JSON'larından ortak ölçüler: (auc, beceri, n). yon_model farklı yapıda (çoklu hedef): oradan D hedefinin AUC'si alınır."""
    if not j:
        return None
    w = j.get("wf")
    if w and w.get("auc") is not None:
        skill = w.get("brierSkill")
        if skill is None and w.get("brier") and w.get("brierBase"):
            skill = 1 - w["brier"] / w["brierBase"]
        return {"auc": w["auc"], "skill": skill, "n": w.get("n")}
    m = j.get("models")
    if isinstance(m, dict):
        d = m.get("D") or m.get("d")
        if isinstance(d, dict) and d.get("auc") is not None:
            return {"auc": d["auc"], "skill": None, "n": d.get("n")}
    return None


def snapshot():
    CH.mkdir(parents=True, exist_ok=True)
    (HERE / "cache").mkdir(exist_ok=True); (HERE / "cache" / "basarisiz.txt").write_text("", encoding="utf-8")   # bu çalışmanın başarısız adımları sıfırlanır
    for n in MODELS:
        p = HERE / (n + ".json")
        if p.exists():
            shutil.copy2(p, CH / (n + ".json"))
    print("şampiyon modeller kaydedildi")


def decide(old, new):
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
    if mo.get("skill") is not None and mn.get("skill") is not None and mn["skill"] < mo["skill"] - SKILL_TOL:
        why.append(f"Brier becerisi {mo['skill']:.3f} → {mn['skill']:.3f}")
    if mo.get("n") and mn.get("n") and mn["n"] < N_FLOOR * mo["n"]:
        why.append(f"örnek {mo['n']} → {mn['n']}")
    if why:
        return "korundu", "anlamlı kötüleşme: " + "; ".join(why)
    return "terfi", "kötüleşme yok"


def drift(live, lo, label):
    """Son 30 çözülmüş gün: p >= lo olan tahminlerde iddia / gerçek. res satırı: [ad, p, tavan(0/1), ...]."""
    days = [d for d in ((live or {}).get("days") or []) if d.get("res")][-30:]
    xs = [x for d in days for x in d["res"] if x[1] >= lo]
    nd = len({d.get("d") for d in days if any(x[1] >= lo for x in d["res"])})
    if len(xs) < 60 or nd < 10:
        return {"id": label, "durum": "olcum", "ayr": f"örnek yetersiz ({len(xs)} gözlem / {nd} gün; en az 60 / 10)"}
    pred = sum(x[1] for x in xs) / len(xs)
    real = sum(1 for x in xs if x[2]) / len(xs)
    r = real / pred if pred else None
    bad = r is not None and (r < 0.6 or r > 1.6)
    return {"id": label, "durum": "alarm" if bad else "tamam", "ayr": f"son {len(days)} günde iddia %{pred * 100:.0f}, gerçek %{real * 100:.0f} (oran {r:.2f}; {len(xs)} gözlem)"}


def compare():
    hist = rd(HERE / "model_gecmis.json") or {"rows": []}
    today = datetime.now(TR).strftime("%Y-%m-%d")
    out = []
    for n in MODELS:
        cur, old = rd(HERE / (n + ".json")), rd(CH / (n + ".json"))
        karar, why = decide(old, cur)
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
    al = [drift(rd(HERE / "tavan_live.json"), 0.20, "tavan_bozulma"), drift(rd(HERE / "tavan_onset_live.json"), 0.12, "onset_bozulma")]
    for a in al:
        print(a["id"], a["durum"], a["ayr"])
    (HERE / "model_kapisi.json").write_text(json.dumps({"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "kapi": out, "alarm": al, "basarisiz": failed, "kartlar": kart}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    {"snapshot": snapshot, "compare": compare}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
