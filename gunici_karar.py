"""Gün içi model KARAR KAPISI: kurallar canlı kayıt başlamadan MÜHÜRLENİR, 30 çözülmüş işlem gününde kendiliğinden hüküm verir.
Sonuç sonradan eşik oynatılarak değiştirilemez: ilk çalışmada eşikler gunici_karar.json'a yazılır, sonraki çalışmalar bunları okur.
Metrik (gunici_live.json çözülmüş günlerinden, mühürlü başlangıç gününden itibaren):
  alt dilim = P(yükseliş) <= ALT_P olan satırların açılış->kapanış yükseliş oranı, tüm satırların oranına karşı;
  günlük fark = o günün en yüksek 5 − en düşük 5 puanlı hissenin ortalama getirisi farkı (%), pozitif gün payı.
Hüküm: 30. günde TUTTU / TUTMADI / UZAT (tek seferlik +15 gün); uzatma sonunda ara sonuç = TUTMADI. Hüküm verildikten sonra değişmez.
Kullanım: python gunici_karar.py [--root K]"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).parent
SEAL = {"gun": 30, "uzat": 15, "altP": 0.40, "minFark": 0.04, "redFark": 0.02, "pozPay": 0.55, "ucN": 5}


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return None


def metrics(days, seal):
    """days: gunici_live günleri (res'i olanlar). Dönüş: özet ölçüler."""
    allr, alt, spread = [], [], []
    for e in days:
        rows = [(t[1], t[2]) for t in e.get("res", []) if t[2] is not None]
        if len(rows) < 2 * seal["ucN"]:
            continue
        allr += [1 if r > 0 else 0 for _, r in rows]
        alt += [1 if r > 0 else 0 for p, r in rows if p <= seal["altP"]]
        rows.sort(key=lambda x: x[0])
        lo = [r for _, r in rows[:seal["ucN"]]]; hi = [r for _, r in rows[-seal["ucN"]:]]
        spread.append(sum(hi) / len(hi) - sum(lo) / len(lo))
    n = len(spread)
    base = sum(allr) / len(allr) if allr else None
    up = sum(alt) / len(alt) if alt else None
    m = sum(spread) / n if n else None
    sd = math.sqrt(sum((x - m) ** 2 for x in spread) / (n - 1)) if n > 1 else None
    return {"gun": n, "base": base, "altN": len(alt), "altUp": up,
            "altFark": (base - up) if base is not None and up is not None else None,
            "farkOrt": m, "farkSe": (sd / math.sqrt(n)) if sd is not None else None,
            "pozPay": (sum(1 for x in spread if x > 0) / n) if n else None}


def judge(m, seal):
    """Saf karar kuralı. Dönüş: 'toplaniyor' | 'tuttu' | 'tutmadi' | 'uzat'; ikinci değer son kararın verilip verilmediği."""
    if m["gun"] < seal["gun"]:
        return "toplaniyor"
    if m["altFark"] is None or m["farkOrt"] is None:
        return "tutmadi"
    strong = m["altFark"] >= seal["minFark"] and m["farkOrt"] > 0 and m["pozPay"] > seal["pozPay"]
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
    start = st.get("baslangic") or live["days"][0]["d"]
    days = [e for e in live["days"] if "res" in e and e["d"] >= start]
    m = metrics(days, seal)
    karar = st.get("karar")
    durum = karar["sonuc"] if karar else judge(m, seal)
    if not karar and durum in ("tuttu", "tutmadi"):
        karar = {"sonuc": durum, "gun": m["gun"], "tarih": days[-1]["d"] if days else None}
    kalan = max(0, seal["gun"] - m["gun"]) if durum == "toplaniyor" else (max(0, seal["gun"] + seal["uzat"] - m["gun"]) if durum == "uzat" else 0)
    out = {"baslangic": start, "muhur": seal, "ozet": m, "durum": durum, "karar": karar, "kalanGun": kalan}
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    (root / "gunici_karar.json").write_text(text, encoding="utf-8")
    print("gunici_karar:", durum, f"| gün {m['gun']}/{seal['gun']}", "| alt dilim fark", None if m["altFark"] is None else round(m["altFark"], 3))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(run(Path(a[a.index("--root") + 1]) if "--root" in a else HERE))
