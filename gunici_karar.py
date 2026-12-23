"""Gün içi model KARAR KAPISI: kurallar canlı kayıt başlamadan MÜHÜRLENİR, 60 çözülmüş işlem gününde (gün-kümeli SE ile) kendiliğinden hüküm verir.
Sonuç sonradan eşik oynatılarak değiştirilemez: ilk çalışmada eşikler gunici_karar.json'a yazılır, sonraki çalışmalar bunları okur.
Metrik (gunici_live.json çözülmüş günlerinden, mühürlü başlangıç gününden itibaren):
  alt dilim = P(yükseliş) <= ALT_P olan satırların açılış->kapanış yükseliş oranı, tüm satırların oranına karşı;
  günlük fark = o günün en yüksek 5 − en düşük 5 puanlı hissenin ortalama getirisi farkı (%), pozitif gün payı.
Hüküm: 60. günde TUTTU / TUTMADI / UZAT (tek seferlik +15 gün); uzatma sonunda ara sonuç = TUTMADI. Hüküm verildikten sonra değişmez.
Kullanım: python gunici_karar.py [--root K]"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).parent
SEAL = {"gun": 60, "uzat": 15, "altP": 0.40, "minFark": 0.04, "redFark": 0.02, "pozPay": 0.55, "ucN": 5}


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return None


def metrics(days, seal):
    """days: gunici_live günleri (res'i olanlar). Dönüş: özet ölçüler."""
    allr, alt, spread, day_rows = [], [], [], []
    for e in days:
        rows = [(t[1], t[2]) for t in e.get("res", []) if t[2] is not None]
        if len(rows) < 2 * seal["ucN"]:
            continue
        allr += [1 if r > 0 else 0 for _, r in rows]
        a_ = [1 if r > 0 else 0 for p, r in rows if p <= seal["altP"]]
        alt += a_
        day_rows.append((sum(1 if r > 0 else 0 for _, r in rows), len(rows), sum(a_), len(a_)))
        rows.sort(key=lambda x: x[0])
        lo = [r for _, r in rows[:seal["ucN"]]]; hi = [r for _, r in rows[-seal["ucN"]:]]
        spread.append(sum(hi) / len(hi) - sum(lo) / len(lo))
    n = len(spread)
    base = sum(allr) / len(allr) if allr else None
    up = sum(alt) / len(alt) if alt else None
    m = sum(spread) / n if n else None
    sd = math.sqrt(sum((x - m) ** 2 for x in spread) / (n - 1)) if n > 1 else None
    # alt dilim farkının GÜN-KÜMELİ standart hatası (oran tahmincisi, doğrusallaştırma): aynı günün satırları bağımsız değildir, etkin örnek = gün sayısı
    fse = None
    if n > 1 and base is not None and up is not None and day_rows:
        Na, Nl = sum(d[1] for d in day_rows), sum(d[3] for d in day_rows)
        if Na and Nl:
            u = [(d[0] - base * d[1]) / Na - (d[2] - up * d[3]) / Nl for d in day_rows]
            fse = math.sqrt(len(u) / (len(u) - 1) * sum(x * x for x in u))
    return {"gun": n, "base": base, "altN": len(alt), "altUp": up,
            "altFark": (base - up) if base is not None and up is not None else None, "altFarkSe": fse,
            "farkOrt": m, "farkSe": (sd / math.sqrt(n)) if sd is not None else None,
            "pozPay": (sum(1 for x in spread if x > 0) / n) if n else None}


def judge(m, seal):
    """Saf karar kuralı. Dönüş: 'toplaniyor' | 'tuttu' | 'tutmadi' | 'uzat'; ikinci değer son kararın verilip verilmediği."""
    if m["gun"] < seal["gun"]:
        return "toplaniyor"
    if m["altFark"] is None or m["farkOrt"] is None:
        return "tutmadi"
    strong = m["altFark"] >= seal["minFark"] and m["farkOrt"] > 0 and m["pozPay"] > seal["pozPay"]
    # gün-kümeli SE ile güç: fark yalnız puan olarak değil, tek yanlı ~%95 (t ≥ 1,645) gün-kümeli anlamlılıkla da desteklenmeli (SE yoksa — eski kayıt — bu koşul atlanır)
    if strong and m.get("altFarkSe"):
        strong = m["altFark"] / m["altFarkSe"] >= 1.645
    if strong and m.get("farkSe"):
        strong = m["farkOrt"] / m["farkSe"] >= 1.645
    weak = m["altFark"] < seal["redFark"] or m["farkOrt"] <= 0
    if strong:
        return "tuttu"
    if weak:
        return "tutmadi"
    return "uzat" if m["gun"] < seal["gun"] + seal["uzat"] else "tutmadi"


def run(root=HERE):
    live = load(root / "gunici_live.json")
    if not live or not live.get("days"):
        print("gunici_karar: canlı kayıt yok, atlandı"); return 0
    st = load(root / "gunici_karar.json") or {}
    seal = st.get("muhur") or dict(SEAL)
    muhur_not = st.get("muhurNot")
    if seal.get("gun", 0) < SEAL["gun"] and not st.get("karar"):
        # güç yetersizdi (30 günde alt dilim eşiği 0,04 etkiden 0,05 ile aynı büyüklükte): hüküm verilmeden ÖNCE gün eşiği 60'a çıkarılır; başlangıç tarihi ve diğer eşikler aynı kalır
        muhur_not = f"gün eşiği {seal.get('gun')} -> {SEAL['gun']} (güç artırımı, hüküm öncesi); karar gün-kümeli SE ile"
        seal = {**seal, "gun": SEAL["gun"]}
    start = st.get("baslangic") or live["days"][0]["d"]
    days = [e for e in live["days"] if "res" in e and e["d"] >= start]
    m = metrics(days, seal)
    karar = st.get("karar")
    durum = karar["sonuc"] if karar else judge(m, seal)
    if not karar and durum in ("tuttu", "tutmadi"):
        karar = {"sonuc": durum, "gun": m["gun"], "tarih": days[-1]["d"] if days else None}
    kalan = max(0, seal["gun"] - m["gun"]) if durum == "toplaniyor" else (max(0, seal["gun"] + seal["uzat"] - m["gun"]) if durum == "uzat" else 0)
    out = {"baslangic": start, "muhur": seal, "ozet": m, "durum": durum, "karar": karar, "kalanGun": kalan}
    if muhur_not:
        out["muhurNot"] = muhur_not
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    (root / "gunici_karar.json").write_text(text, encoding="utf-8")
    print("gunici_karar:", durum, f"| gün {m['gun']}/{seal['gun']}", "| alt dilim fark", None if m["altFark"] is None else round(m["altFark"], 3))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(run(Path(a[a.index("--root") + 1]) if "--root" in a else HERE))
